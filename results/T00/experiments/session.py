"""T00 后续实验的进程监督与诊断，仅用于隔离工作库。"""
from contextlib import contextmanager
from datetime import datetime
import faulthandler
import gc
import json
import multiprocessing as mp
import msvcrt
import os
from pathlib import Path
import re
import sys
import time
import traceback
import win32api
import win32file
import pywintypes

import probe as p

START_CRASH = 0xC0000409
check = p.check
emit = p.emit
_sender = None


def call(obj, method, *args):
    # 每次进入 PF 前通知控制进程；调用阻塞时由进程外超时。
    _sender.send(("call", method))
    return getattr(obj, method)(*args)


def attach(stderr):
    global _err
    _err = open(stderr, "ab", buffering=0)
    os.dup2(_err.fileno(), 2)
    win32api.SetStdHandle(-12, msvcrt.get_osfhandle(2))
    faulthandler.enable(file=_err, all_threads=True)


def worker(sender, fn, db, params, stderr, fast):
    global _sender
    _sender = p._pipe = sender
    attach(stderr)
    try:
        emit("diagnostics", file=stderr.name, faulthandler=faulthandler.is_enabled())
        pf = p.load()
        args = f'/general.workspacedirectory "{db}"'
        emit("launch", arguments=[None, None, '/general.workspacedirectory "<WORKSPACE>"'])
        with p.timing("GetApplicationExt"):
            app = pf.GetApplicationExt(None, None, args)
        check(app is not None, "未取得应用对象")
        if not fast:
            actual = Path(call(app, "GetWorkspaceDirectory")).resolve()
            home = Path(call(app, "GetInstallationDirectory")).resolve()
            initial = call(app, "GetActiveProject")
            emit("connected", workspace_matches=actual == db, installation_matches=home == p.HOME,
                 no_project=initial is None, modules=p.modules())
            check(actual == db and home == p.HOME and initial is None, "会话不符合隔离条件")
            fn(app, pf, *params)
        with p.timing("release"):
            del app
            gc.collect()
        emit("done")
    except BaseException as exc:
        emit("worker_error", **p.error(exc))
        traceback.print_exc()
        sys.exit(1)


def scrub(path):
    raw = path.read_bytes()
    if not raw:
        return 0
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("mbcs", "replace")
    for value, sub in [(str(p.ROOT), "<WORKSPACE>"), (str(p.HOME), "<PF_HOME>"),
                       (str(Path.home()), "<USER_HOME>"), (os.getenv("USERNAME"), "<USER>"),
                       (os.getenv("COMPUTERNAME"), "<REDACTED>")]:
        if value:
            text = re.sub(re.escape(value), sub, text, flags=re.I)
    text = re.sub(r"(?im)^.*(?:licen[cs]e|许可|password|token|[a-z]:[\\/]|\\\\|[\w.-]+@[\w.-]+).*$",
                  "<REDACTED>", text)
    path.write_bytes(text.encode("utf-8"))
    return len(raw)


def logs(db, pid):
    stamps, levels = [], []
    for file in db.rglob("*.log"):
        for line in file.read_bytes().splitlines():
            if not re.search(rb"(?<!\d)" + str(pid).encode() + rb":\d+\b", line):
                continue
            stamp = re.search(rb"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d[,.]\d+", line)
            stamps.append(stamp[0].decode() if stamp else None)
            if re.search(rb"\b(?:WARN(?:ING)?|ERROR|FATAL|CRITICAL)\b", line, re.I):
                levels.append(len(stamps))
    times = sorted(t for t in stamps if t)
    return dict(lines=len(stamps), first=times[0] if times else None, last=times[-1] if times else None,
                timestamps=times, warning_lines=levels)


def windows_event(pid, started):
    # 只导出任务准许的四个字段；进程号与时间仅用作过滤条件。
    os.environ["AIPF_PID"] = str(pid)
    os.environ["AIPF_START"] = started.isoformat()
    raw = p.powershell("""
        $events = Get-WinEvent -FilterHashtable @{LogName='Application';Id=1000;
            StartTime=[DateTime]::Parse($env:AIPF_START)} -ErrorAction SilentlyContinue
        foreach ($event in $events) {
            $m = @{}
            ([xml]$event.ToXml()).Event.EventData.Data | ForEach-Object { $m[$_.Name]=$_.InnerText }
            if ($m.ProcessId -and ([int64]$m.ProcessId -eq [int64]$env:AIPF_PID)) {
                @{TimeCreated=$event.TimeCreated.ToString('o');ExceptionCode=$m.ExceptionCode;
                  ModuleName=$m.ModuleName;FaultingOffset=$m.FaultingOffset} | ConvertTo-Json -Compress
                break
            }
        }
    """)
    return json.loads(raw) if raw else dict.fromkeys(
        ["TimeCreated", "ExceptionCode", "ModuleName", "FaultingOffset"])


def wait_logs(db):
    start = time.monotonic()
    files = list(db.rglob("*.log"))
    for file in files:
        while True:
            try:
                h = win32file.CreateFile(str(file), win32file.GENERIC_READ, 0, None,
                                         win32file.OPEN_EXISTING, win32file.FILE_ATTRIBUTE_NORMAL, None)
                h.Close()
                break
            except pywintypes.error as exc:
                if exc.winerror != 32 or time.monotonic() - start > p.LIMIT:
                    raise
                time.sleep(0.1)
    emit("logs_available", files=len(files), wait_s=time.monotonic() - start)


def preflight(gui=None):
    engines, workers = p.engines(), p.other_workers()
    emit("preflight", engines=engines, other_python_engines=workers)
    check(not workers and engines == ([] if gui is None else [gui]), "PF 进程与预期不符")


def supervise(db, label, fn, params=(), fast=False, interrupt=None):
    stderr = Path(p._log.name).parent / f"stderr-{label}.txt"
    stderr.touch(exist_ok=False)
    read, write = mp.Pipe(duplex=False)
    proc = mp.Process(target=worker, args=(write, fn, db, params, stderr, fast))
    start = datetime.now().astimezone()
    proc.start()
    write.close()
    emit("start", label=label, worker=proc.pid, stderr=stderr.name)
    phase, last, done = "before", "spawn", False
    killing, elapsed, timeout, pipe_error = None, None, False, None
    begin = None
    try:
        while True:
            if not read.poll(p.LIMIT):
                timeout = True
                emit("timeout", method=last, limit_s=p.LIMIT)
                proc.kill()
                break
            row = read.recv()
            if isinstance(row, tuple):
                last = row[1]
                continue
            p.save(row)
            if row["event"] == "begin" and row["method"] == "GetApplicationExt":
                phase, begin, last = "starting", time.perf_counter(), "GetApplicationExt"
            if row["event"] in ("end", "exception") and row.get("method") == "GetApplicationExt":
                phase, elapsed = "returned", row["seconds"]
            if row["event"] == "interrupt_ready" and interrupt:
                killing = interrupt(proc, row)
            if row["event"] == "done":
                done = True
                break
    except (BrokenPipeError, EOFError) as exc:
        pipe_error = p.error(exc)
        emit("pipe_closed", **pipe_error, observed_s=time.perf_counter()-killing if killing else None)
    finally:
        read.close()
        proc.join(p.LIMIT)
        if proc.is_alive():
            proc.kill()
            proc.join(10)
            timeout = True
    check(not proc.is_alive(), "工作进程未退出")
    observed = time.perf_counter() - begin if begin is not None else None
    code = proc.exitcode
    evidence = dict(label=label, worker=proc.pid, phase=phase, call_s=elapsed,
                    begin_to_exit_s=observed, exit_code=code, done=done, interrupted=killing is not None,
                    stderr_bytes=scrub(stderr), workspace_log=logs(db, proc.pid))
    if code:
        evidence["windows_event"] = windows_event(proc.pid, start)
    emit("exit", **evidence)
    check(not timeout and not evidence["workspace_log"]["warning_lines"], "调用超时或工作库告警")
    if killing:
        check(code == -15 and pipe_error and phase == "returned", "未确认计划中断")
        return evidence
    if code == START_CRASH and phase == "starting":
        check(all(evidence["windows_event"].values()), "启动崩溃诊断字段不完整")
        return evidence
    check(code == 0 and done, "未预期的工作进程退出")
    return evidence


def sample(db, label, fn, *params, gui=None, interrupt=None):
    for attempt in range(2):
        preflight(gui)
        result = supervise(db, f"{label}-{attempt+1}", fn, params, interrupt=interrupt)
        preflight(gui)
        if result["exit_code"] != START_CRASH:
            return result
        check(attempt == 0, "重试仍异常退出")
        emit("retry", reason="0xc0000409", new_process=True, same_workspace=True)


@contextmanager
def run(file, stage=""):
    folder = Path(file).resolve().parent
    base = folder.name
    suffix = "-" + stage if stage else ""
    path = folder / ("output" + suffix + ".txt")
    if path.exists():
        path = folder / "workspace" / datetime.now().strftime("%Y%m%d-%H%M%S") / path.name
        path.parent.mkdir(parents=True)
    db = p.ROOT / "workspace" / (base + suffix)
    db.mkdir(parents=True, exist_ok=False)
    with path.open("x", encoding="utf-8", newline="\n") as p._log:
        emit("run", experiment=base, command=f"python -I -B experiments/{base}/script.py " + " ".join(sys.argv[1:]),
             workspace=db.name, initially_empty=not any(db.iterdir()), timeout_s=p.LIMIT,
             python=sys.version.split()[0], pf_version="24.0.2.0")
        try:
            yield db
            wait_logs(db)
            p.cleanup(db)
        except Exception as exc:
            emit("halt", **p.error(exc), workspace_retained=db.exists())
            raise
