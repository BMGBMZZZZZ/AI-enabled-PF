"""E-12 只读快照。含账号和完整命令行的原件仅写入被忽略的 workspace。"""
from collections import Counter
import ctypes
from datetime import datetime
import faulthandler
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import winreg

import pywintypes
import win32api
import win32file
import win32security
import win32ts

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parent))
import session as s

GUI = s.p.ROOT / "workspace/E-12-gui"
ENGINE = s.p.ROOT / "workspace/E-12-engine"
EXE = s.p.HOME / "PowerFactory.exe"
MODULE = s.p.INTERFACE / "powerfactory.pyd"
PS = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$FormatEnumerationLimit=-1
$me=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$items=@(Get-CimInstance Win32_Process -Filter "Name LIKE 'PowerFactory%' OR Name='PFEngine.exe'" |
  ForEach-Object {
    $owner=$null
    $status=$null
    try {
      $o=Invoke-CimMethod -InputObject $_ -MethodName GetOwner
      $status=$o.ReturnValue
      if ($status -eq 0) { $owner=$o.Domain + '\' + $o.User }
    } catch { $status=$_.Exception.HResult }
    [pscustomobject]@{
      ProcessId=$_.ProcessId; Name=$_.Name; SessionId=$_.SessionId
      Created=$_.CreationDate.ToString('o')
      ExecutablePath=$_.ExecutablePath; CommandLine=$_.CommandLine
      Owner=$owner; GetOwnerStatus=$status
      SameOwner=if ($owner) { $owner -eq $me } else { $null }
      OriginalMatch=($_.ExecutablePath -eq (Join-Path $env:PF_HOME $_.Name))
    }
  })
$list=($items | Format-List * | Out-String -Width 32767)
[pscustomobject]@{processes=$items; formatted=$list; owner=$me} | ConvertTo-Json -Depth 4 -Compress
"""


def write(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        if isinstance(data, str):
            stream.write(data)
        else:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")


def version(exe):
    try:
        info = win32api.GetFileVersionInfo(str(exe), "\\")
        hi, lo = info["FileVersionMS"], info["FileVersionLS"]
        return f"{hi >> 16}.{hi & 65535}.{lo >> 16}.{lo & 65535}"
    except (OSError, pywintypes.error):
        return None


def process_info(pid):
    result = {}
    try:
        # PROCESS_QUERY_LIMITED_INFORMATION；不请求调试权限或写权限。
        handle = win32api.OpenProcess(0x1000, False, pid)
    except pywintypes.error as exc:
        return {"open_error": exc.winerror}
    try:
        size = ctypes.c_ulong(32768)
        path = ctypes.create_unicode_buffer(size.value)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        if kernel.QueryFullProcessImageNameW(ctypes.c_void_p(int(handle)), 0, path, ctypes.byref(size)):
            result["image"] = path.value
        else:
            result["image_error"] = ctypes.get_last_error()
        try:
            token = win32security.OpenProcessToken(handle, 8)  # TOKEN_QUERY
            try:
                result["elevated"] = bool(win32security.GetTokenInformation(token, win32security.TokenElevation))
                label = win32security.GetTokenInformation(token, win32security.TokenIntegrityLevel)
                sid = label[0] if isinstance(label, tuple) else label
                result["integrity_sid"] = win32security.ConvertSidToStringSid(sid)
            finally:
                token.Close()
        except pywintypes.error as exc:
            result["token_error"] = exc.winerror
        return result
    finally:
        handle.Close()


def same_file(path, expected):
    if not path:
        return None
    try:
        return os.path.samefile(path.strip().strip('"'), expected)
    except (ValueError, OSError):
        return None


def installs():
    found = {}
    errors = Counter()
    views = {}
    roots = []

    def candidate(exe, source):
        if exe.is_file():
            found.setdefault(exe.resolve(), set()).add(source)

    def visit(subkey, flag, view):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey, 0, winreg.KEY_READ | flag) as key:
                views[view]["keys"] += 1
                nkeys, nvalues, _ = winreg.QueryInfoKey(key)
                for index in range(nvalues):
                    _, value, kind = winreg.EnumValue(key, index)
                    if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        continue
                    path = Path(os.path.expandvars(value.strip().strip('"')))
                    if not path.is_absolute() or path.drive.upper() not in roots:
                        continue
                    if path.name.lower() == "powerfactory.exe":
                        candidate(path, view)
                    elif "powerfactory" in str(path).lower():
                        candidate(path / "PowerFactory.exe", view)
                children = [winreg.EnumKey(key, i) for i in range(nkeys)]
            for name in children:
                visit(subkey + "\\" + name, flag, view)
        except (OSError, ValueError) as exc:
            views[view]["errors"].append(getattr(exc, "winerror", None))

    for drive in win32api.GetLogicalDriveStrings().split("\0"):
        if drive and win32file.GetDriveType(drive) == win32file.DRIVE_FIXED:
            roots.append(Path(drive).drive.upper())
    for view, flag in [("HKLM64", winreg.KEY_WOW64_64KEY), ("HKLM32", winreg.KEY_WOW64_32KEY)]:
        views[view] = {"keys": 0, "errors": []}
        visit(r"SOFTWARE\DIgSILENT", flag, view)
    pending = [Path(d + "\\") for d in roots]
    scanned = skipped = 0
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as children:
                scanned += 1
                for entry in children:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                                skipped += 1
                            else:
                                pending.append(Path(entry.path))
                        elif entry.name.lower() == "powerfactory.exe":
                            candidate(Path(entry.path), "directory")
                    except OSError as exc:
                        errors[exc.winerror] += 1
        except OSError as exc:
            errors[exc.winerror] += 1
    items = [dict(exe=str(exe), file_version=version(exe), sources=sorted(sources),
                  same_file=same_file(str(exe), EXE)) for exe, sources in sorted(found.items())]
    return dict(registry=views, drives=roots, directories=scanned, skipped_reparse=skipped,
                scan_errors=dict(errors), installations=items)


def snapshot(raw, public):
    who = subprocess.check_output(["whoami", "/groups", "/fo", "csv", "/nh"], timeout=20)
    encoding = "cp" + str(ctypes.windll.kernel32.GetOEMCP())
    mandatory = [line for line in who.decode(encoding, "replace").splitlines() if "S-1-16-" in line]
    write(raw / "mandatory.txt", "\n".join(mandatory) + "\n")
    self_info = process_info(os.getpid())
    self_info.update(pid=os.getpid(), session=win32ts.ProcessIdToSessionId(os.getpid()),
                     mandatory=mandatory, python=sys.executable, base_python=sys._base_executable,
                     version=platform.python_version(), bits=ctypes.sizeof(ctypes.c_void_p)*8,
                     expected_exe=str(EXE), expected_version=version(EXE))
    write(raw / "executor.json", self_info)
    info = {k: v for k, v in self_info.items() if k not in ("image", "python", "base_python", "expected_exe")}
    info.update(python="<WORKSPACE>/experiments/.venv/Scripts/python.exe" if
                same_file(sys.executable, folder.parent / ".venv/Scripts/python.exe") else "<REDACTED>",
                base_python="<REDACTED>/python.exe", expected_exe="<PF_HOME>/PowerFactory.exe")
    write(public / "executor.json", info)
    data = json.loads(subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", PS], timeout=40, encoding="utf-8"))
    write(raw / "processes.txt", data["formatted"])
    sanitized = []
    for item in data["processes"]:
        pid = item["ProcessId"]
        details = process_info(pid)
        item["details"] = details
        path, cmd = item["ExecutablePath"], item["CommandLine"]
        identity = same_file(path, EXE)
        image = same_file(details.get("image"), EXE)
        arg = f'/general.workspacedirectory "{GUI}"'
        matches = cmd.rstrip().casefold().endswith(arg.casefold()) if cmd else None
        relative = "<PF_HOME>/PowerFactory.exe" if identity else "<REDACTED>"
        clean_cmd = None
        if cmd:
            prefix = cmd.rstrip()[:-len(arg)].strip().strip('"') if matches else ""
            clean_cmd = ('"<PF_HOME>/PowerFactory.exe" /general.workspacedirectory "<WORKSPACE>/workspace/E-12-gui"'
                         if matches and same_file(prefix, EXE) else "<REDACTED>")
        item_public = {k: item[k] for k in ("ProcessId", "Name", "SessionId", "Created", "GetOwnerStatus",
                                           "SameOwner", "OriginalMatch")}
        item_public.update(ExecutablePath=relative if path else None, CommandLine=clean_cmd,
                           Owner=("<USER>" if item["SameOwner"] else "<REDACTED>") if item["Owner"] else None,
                           path_same_file=identity, queried_image_same_file=image,
                           workspace_argument_matches=matches,
                           gui_log_lines=s.logs(GUI, pid)["lines"] if GUI.is_dir() and GUI.resolve() == GUI else None,
                           **{k: v for k, v in details.items() if k != "image"})
        sanitized.append(item_public)
    data.pop("formatted")
    write(raw / "processes.json", data)
    write(public / "processes.json", sanitized)
    write(public / "processes.txt", "\n\n".join("\n".join(f"{key:27} : {val if val is not None else ''}"
          for key, val in row.items()) for row in sanitized) + "\n")
    products = installs()
    write(raw / "installs.json", products)
    products["fixed_drive_count"] = len(products.pop("drives"))
    for i, item in enumerate(products["installations"], 1):
        item["exe"] = ("<PF_HOME>" if item["same_file"] else f"<REDACTED-{i}>") + "/PowerFactory.exe"
    write(public / "installs.json", products)
    print(json.dumps(dict(processes=sanitized, installations=products), ensure_ascii=False))
    with (public / "import.txt").open("x", encoding="utf-8", newline="\n") as s.p._log:
        s.attach(raw / "stderr.txt")
        s.emit("diagnostics", faulthandler=faulthandler.is_enabled(), application_requested=False)
        faulthandler.dump_traceback_later(s.p.LIMIT, exit=True)
        try:
            dll = os.add_dll_directory(str(s.p.HOME))
            sys.path.insert(0, str(s.p.INTERFACE))
            with s.p.timing("import powerfactory"):
                import powerfactory as pf
            write(raw / "module.json", {"__file__": pf.__file__})
            same = same_file(pf.__file__, MODULE)
            s.emit("module", __file__="<PF_HOME>/Python/" + s.p.PY + "/powerfactory.pyd" if same else "<REDACTED>",
                   same_file=same, file_version=version(Path(pf.__file__)))
        finally:
            faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    s.check(len(sys.argv) == 1, "本次只执行 D1 快照")
    stamp = datetime.now().strftime("d1-%Y%m%d-%H%M%S")
    raw = folder / "workspace" / stamp
    public = folder / stamp
    for path in (raw, public):
        s.check(path.resolve() == path and not path.parent.is_junction() and not path.parent.is_symlink(),
                "记录目录异常")
        path.mkdir(parents=True, exist_ok=False)
    print(stamp, flush=True)
    try:
        snapshot(raw, public)
    except Exception as exc:
        write(public / "failure.json", s.p.error(exc))
        raise
    finally:
        if (raw / "stderr.txt").exists():
            (public / "stderr.txt").write_bytes(s.clean_bytes((raw / "stderr.txt").read_bytes()))
