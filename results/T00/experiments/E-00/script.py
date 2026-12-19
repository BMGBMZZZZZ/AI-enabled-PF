"""环境清单与首次隔离启动。用新建的 MCP 虚拟环境运行。"""
import importlib.metadata as metadata
import json
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import winreg
import win32api

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import probe as p


def inventory():
    import mcp

    exe = p.HOME / "PowerFactory.exe"
    version = win32api.GetFileVersionInfo(str(exe), "\\")
    hi, lo = version["FileVersionMS"], version["FileVersionLS"]
    with exe.open("rb") as f:
        f.seek(60)
        f.seek(int.from_bytes(f.read(4), "little") + 4)
        machine = hex(int.from_bytes(f.read(2), "little"))
    p.check(machine == "0x8664", "PF 不是 x64")
    installed = []
    for key in re.findall(r"-V:([\d.]+)", subprocess.check_output(["py", "-0p"]).decode("ascii", "ignore")):
        v = subprocess.check_output(["py", "-" + key, "-I", "-S", "-B", "-c",
                                     "import platform,struct;print(platform.python_version(),struct.calcsize('P')*8)"])
        installed.append(v.decode().strip())
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
        os_build = {q: winreg.QueryValueEx(k, q)[0] for q in ["DisplayVersion", "CurrentBuildNumber", "UBR"]}
    packages = {d.name: [d.version, d.metadata.get("License-Expression") or d.metadata.get("License")]
                for d in metadata.distributions()}
    sdk = metadata.metadata("mcp")
    agent = p.powershell("& ((Get-Process opencode-cli | Select-Object -First 1).Path) --version")
    configs = []
    for base, label in [(Path.home() / ".config/opencode", "<USER_HOME>/.config/opencode"),
                        (p.ROOT.parents[2], "<WORKSPACE>")]:
        configs.extend(f"{label}/{f.name}" for f in base.glob("opencode.json*") if f.is_file())
    return {
        "os": {"windows": platform.release(), **os_build},
        "pf": {"exe": "<PF_HOME>/PowerFactory.exe", "machine": machine, "bits": 64,
               "file_version": f"{hi >> 16}.{hi & 65535}.{lo >> 16}.{lo & 65535}",
               "interfaces": sorted(f.parent.name for f in (p.HOME / "Python").glob("*/powerfactory.pyd"))},
        "python": {"py_launcher_versions_bits": installed, "selected": platform.python_version(),
                   "bits": struct.calcsize("P") * 8, "venv": sys.prefix != sys.base_prefix,
                   "reason": "本机已注册且有 PF 接口的最高 64 位 CPython 版本，同时符合 MCP 的最低版本要求"},
        "sdk": {"name": mcp.__name__, "version": sdk["Version"], "requires_python": sdk["Requires-Python"],
                "import_ok": True, "environment_packages": packages},
        "agent": {"version": agent, "config_found": configs, "stdio_supported": True,
                  "directory_skills_supported": True, "basis": ["https://opencode.ai/docs/mcp-servers#local",
                  "https://opencode.ai/docs/skills#discovery", "https://opencode.ai/docs/config#locations"]},
    }


def probe(db):
    data = inventory()
    p.emit("inventory", **data)
    pf = p.load()
    app = p.connect(pf, db)
    window = p.call(app, "GetOutputWindow")
    messages = p.call(window, "GetContent")
    # 仅取产品标识和版本，不输出窗口中的账号、路径或许可细节。
    markers = [m.group() for line in messages for m in
               re.finditer(r"(?i)PowerFactory\s+2024(?:\s+SP\s*\d+)?|\b24\.0\.\d+(?:\.\d+)?\b", line)]
    data["pf"]["startup_version_markers"] = sorted(set(markers))
    data["pf"]["service_pack"] = next((s for s in markers if "SP" in s.upper()), "读不到")
    data["license"] = {"script_start": True, "type": "读不到"}
    p.emit("startup", markers=data["pf"]["startup_version_markers"], license=data["license"])
    del window
    with p.timing("release"):
        del app
        p.gc.collect()
    target = p.ROOT / "env.json"
    if target.exists():
        target = db.parent / f"env-{p.os.getpid()}.json"
    with target.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    with p.run(__file__) as workspace:
        p.sample(probe, workspace)
