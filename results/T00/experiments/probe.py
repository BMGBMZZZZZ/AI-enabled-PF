"""T00 第一部分实验共用的隔离、计时和记录。仅在本机 Windows 上使用。"""
import contextlib
import gc
import importlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

import win32api
import win32process

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ["PF_HOME"]).resolve(strict=True)
PY = f"{sys.version_info.major}.{sys.version_info.minor}"
INTERFACE = HOME / "Python" / PY
LIMIT = 120
sys.stdout.reconfigure(encoding="utf-8")
_pipe = None
_log = None


def powershell(command):
    # 固定的本机盘点命令；不接受外部命令参数。
    return subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        timeout=25, text=True, encoding="utf-8").strip()


def engines():
    query = """Get-CimInstance Win32_Process -Filter "Name='PowerFactory.exe' OR Name='PFEngine.exe'" |
        Select-Object ProcessId,ParentProcessId,Name,
        @{n='visible';e={([int64](Get-Process -Id $_.ProcessId).MainWindowHandle -ne 0)}},
        @{n='installation';e={($_.ExecutablePath -eq (Join-Path $env:PF_HOME $_.Name))}} |
        ConvertTo-Json -Compress"""
    result = json.loads(powershell("$ErrorActionPreference='Stop'\n" + query) or "[]")
    return [result] if isinstance(result, dict) else result


def memory():
    return win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())["WorkingSetSize"]


def modules(handle=None):
    if handle is None:
        handle = win32api.GetCurrentProcess()
    files = (Path(win32process.GetModuleFileNameEx(handle, mod))
             for mod in win32process.EnumProcessModules(handle))
    return sorted(f.name for f in files if f.is_relative_to(HOME)
                  and (f.name.lower().startswith("dig") or f.name == "powerfactory.pyd"))


def cleanup(db):
    check(not engines() and not other_workers(), "清理前仍有 PF 进程")
    check(db.parent == ROOT / "workspace" and not db.is_junction() and not db.is_symlink(),
          "清理范围不正确")
    # 两个实验中 Windows 在进程退出后仍短暂占用日志。只等待共享冲突，不调整任何权限。
    for attempt in range(2):
        try:
            shutil.rmtree(db)
            emit("cleanup", removed=not db.exists())
            return
        except PermissionError as exc:
            if exc.winerror != 32 or attempt:
                raise
            emit("sharing_violation", winerror=exc.winerror, wait_s=15)
            time.sleep(15)
            check(not engines() and not other_workers(), "等待日志释放期间出现 PF 进程")


def other_workers():
    return json.loads(powershell("""$ErrorActionPreference='Stop'
        @((Get-Process -Name python,pythonw -ErrorAction SilentlyContinue) |
        Where-Object { $_.Modules.ModuleName -contains 'powerfactory.pyd' }).Count |
        ConvertTo-Json"""))


def emit(event, **fields):
    row = dict(at=datetime.now().astimezone().isoformat(timespec="milliseconds"),
               pid=os.getpid(), event=event, **fields)
    if _pipe is not None:
        _pipe.send(row)
    else:
        save(row)


def save(row):
    line = json.dumps(row, ensure_ascii=False, allow_nan=False)
    print(line, file=_log, flush=True)
    print(line, flush=True)


def error(exc):
    text = str(exc)
    for path, marker in [(str(HOME), "<PF_HOME>"), (str(ROOT), "<WORKSPACE>"),
                         (str(Path.home()), "<USER_HOME>"), (os.getenv("USERNAME"), "<USER>")]:
        if path:
            text = re.sub(re.escape(path), marker, text, flags=re.I)
    if re.search(r"(?i)licen[cs]e|许可|password|token|[a-z]:[\\/]|\\\\", text):
        text = "<REDACTED>"
    return dict(exception=type(exc).__name__, code=getattr(exc, "code", None), message=text)


@contextlib.contextmanager
def timing(method):
    emit("begin", method=method)
    start = time.perf_counter()
    try:
        yield
    except Exception as exc:
        duration = time.perf_counter() - start
        emit("exception", method=method, seconds=duration, **error(exc))
        raise
    else:
        emit("end", method=method, seconds=time.perf_counter() - start)


def call(obj, name, *args):
    with timing(name):
        return getattr(obj, name)(*args)


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def load():
    check(sys.maxsize > 2**32 and (INTERFACE / "powerfactory.pyd").is_file(),
          "解释器或接口不匹配")
    global _dll
    _dll = os.add_dll_directory(str(HOME))
    sys.path.insert(0, str(INTERFACE))
    with timing("import powerfactory"):
        pf = importlib.import_module("powerfactory")
    check(Path(pf.__file__).resolve() == INTERFACE / "powerfactory.pyd", "接口路径错误")
    emit("interface", path=f"<PF_HOME>/Python/{PY}/powerfactory.pyd")
    return pf


def connect(pf, db, mode="normal"):
    # 安装手册 §9.6.17、§7.1.3；Python 参考手册 GetApplicationExt。
    extra = {"normal": "", "memory": " /inMemory /instance AIPF_T00"}[mode]
    args = f'/general.workspacedirectory "{db}"{extra}'
    emit("launch", method="GetApplicationExt", args=[None, None, args.replace(str(db), "<WORKSPACE>")])
    with timing("GetApplicationExt"):
        app = pf.GetApplicationExt(None, None, args)
    check(app is not None, "PF 未返回应用对象")
    rss = memory()
    actual = Path(call(app, "GetWorkspaceDirectory")).resolve()
    installation = Path(call(app, "GetInstallationDirectory")).resolve()
    emit("location", workspace_matches=actual == db, installation_matches=installation == HOME,
         working_set_bytes=rss)
    check(actual == db and installation == HOME, "工作库或安装路径与指定位置不一致")
    check(call(app, "GetActiveProject") is None, "启动时有活动工程，立即停止")
    emit("connected", active_project=None, engines=engines(), process_modules=modules())
    return app


def _child(pipe, fn, db, params):
    global _pipe
    _pipe = pipe
    try:
        fn(db, *params)
    except Exception as exc:
        emit("stop", **error(exc))
        sys.exit(1)
    emit("done")


def sample(fn, db, *params, gui=None):
    before = engines()
    count = other_workers()
    emit("preflight", sample=fn.__name__, params=params, engines=before, python_engines=count)
    check(count == 0, "检测到其他 Python 引擎")
    check(before == ([] if gui is None else [gui]), "PF 进程与预期不符")
    read, write = mp.Pipe(duplex=False)
    proc = mp.Process(target=_child, args=(write, fn, db, params))
    proc.start()
    write.close()
    completed = False
    last = "process start"
    try:
        while True:
            # 独立进程监督；即使 PF 阻塞 Python 解释器，父进程仍能计时。
            if not read.poll(LIMIT):
                emit("timeout", blocked=last, seconds=LIMIT, target=proc.pid)
                proc.kill()
                break
            try:
                row = read.recv()
            except EOFError:
                break
            save(row)
            last = row.get("method", row["event"])
            if row["event"] == "done":
                completed = True
                break
    finally:
        read.close()
        proc.join(LIMIT)
        if proc.is_alive():
            emit("timeout", blocked="process exit", seconds=LIMIT, target=proc.pid)
            proc.kill()
            proc.join(10)
            completed = False
    after = engines()
    remaining = other_workers()
    emit("exit", worker=proc.pid, exit_code=proc.exitcode, engines=after, python_engines=remaining)
    check(after == before and remaining == 0, "引擎未释放或界面已变化")
    check(completed and proc.exitcode == 0, "样本未完成，停止")


@contextlib.contextmanager
def run(script):
    global _log
    folder = Path(script).resolve().parent
    target = folder / "output.txt"
    if target.exists():
        target = folder / "workspace" / datetime.now().strftime("%Y%m%d-%H%M%S") / "output.txt"
        target.parent.mkdir(parents=True)
    db = ROOT / "workspace" / folder.name
    db.mkdir(parents=True, exist_ok=False)
    with target.open("x", encoding="utf-8", newline="\n") as _log:
        emit("run", experiment=folder.name, command=f"python -I -B experiments/{folder.name}/script.py",
             timeout_s=LIMIT, database=f"workspace/{folder.name}", initial_empty=not any(db.iterdir()))
        try:
            yield db
        except Exception as exc:
            emit("halt", **error(exc))
            raise
        else:
            cleanup(db)
