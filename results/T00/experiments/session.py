"""T00 后续实验的进程监督与诊断，仅用于隔离工作库。"""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import faulthandler
import gc
import hashlib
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
_last_ms = -1


def now_ms():
    return time.time_ns() // 1_000_000


def _timed(obj, method, *args, trial=None):
    global _last_ms
    # 原生日志精度为毫秒。相邻调用分开到不同毫秒，计时不包含等待。
    if now_ms() == _last_ms:
        time.sleep(0.001)
    begin = now_ms()
    _sender.send(("begin", method, begin))
    try:
        result = getattr(obj, method)(*args)
    except Exception as exc:
        if trial is None:
            raise
        result = None
        trial["failure"] = p.error(exc)
    finally:
        _last_ms = now_ms()
        _sender.send(("end", method, _last_ms))
    if trial is not None:
        trial.update(start_ms=begin, end_ms=_last_ms)
    return result


def call(obj, method, *args):
    result = _timed(obj, method, *args)
    _guard()
    return result


def rejected_option(obj, key, requested, window, mode):
    """E-06 专用。清空前核实无错误；隔离写入窗口，不让求解或恢复落入它。"""
    check(call(obj, "GetClassName") == "ComShc" and (key, requested) in
          {("iopt_mde", 99), ("iopt_shc", "AIPF_T00_BAD_FAULT")}, "非法值实验范围不符")
    call(window, "Flush")
    check(not call(window, "GetContent", mode.Error), "试验开始前已有错误")
    call(window, "Clear")
    call(window, "Flush")
    time.sleep(1.01)
    write, read = {}, {}
    _timed(obj, "SetAttribute", key, requested, trial=write)
    bounds = (write["start_ms"]-1000, write["end_ms"]+1000)
    emit("invalid_write_time", key=key, requested=requested, **write)
    _guard(bounds)
    actual = _timed(obj, "GetAttribute", key, trial=read)
    emit("invalid_readback", key=key, readback=actual, **read)
    _guard(bounds)
    _timed(window, "Flush")
    warnings = _timed(window, "GetContent", mode.Warn)
    errors = _timed(window, "GetContent", mode.Error)
    observed = now_ms()
    emit("invalid_window", warning_count=len(warnings), error_count=len(errors), observed_ms=observed,
         warnings=[warning_category(x) for x in warnings], errors=[warning_category(x) for x in errors])
    check(not any(RISK.search(x) for x in warnings + errors) and (not errors or observed <= bounds[1]),
          "非法写入时发现风险或时间范围外的错误")
    _guard(bounds)
    time.sleep(max(0, (bounds[1]+2-now_ms())/1000))
    _guard(bounds)
    call(window, "Flush")
    check(call(window, "GetContent", mode.Error) == errors, "非法写入采样后新增输出错误")
    return actual


def attach(stderr):
    global _err
    _err = open(stderr, "ab", buffering=0)
    os.dup2(_err.fileno(), 2)
    win32api.SetStdHandle(-12, msvcrt.get_osfhandle(2))
    faulthandler.enable(file=_err, all_threads=True)


def worker(sender, fn, db, params, stderr, fast):
    global _sender, _guard
    _sender = p._pipe = sender
    _guard = guard(db)
    attach(stderr)
    try:
        emit("diagnostics", file=stderr.name, faulthandler=faulthandler.is_enabled())
        pf = p.load()
        args = f'/general.workspacedirectory "{db}"'
        emit("launch", arguments=[None, None, '/general.workspacedirectory "<WORKSPACE>"'])
        try:
            with p.timing("GetApplicationExt"):
                app = pf.GetApplicationExt(None, None, args)
        except pf.ExitError as exc:
            if db != p.ROOT / "workspace" / "E-12-engine" or exc.code != 4002:
                raise
            # 仅在异库界面对照中记录已明确允许的占用拒绝；保留原始异常和父进程日志检查。
            emit("connection", trial=params[0], success=False, mode="normal", workspace=db.name, **p.error(exc))
            emit("done")
            return
        check(app is not None, "未取得应用对象")
        if not fast:
            _guard()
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
    # 文件只打开一次；计数取自同一份已脱敏的内容。
    with path.open("r+b") as stream:
        raw = stream.read()
        cleaned = clean_bytes(raw)
        if raw != cleaned:
            stream.seek(0)
            stream.write(cleaned)
            stream.truncate()
    return len(raw), count_signals(cleaned)


def clean_bytes(raw):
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
    return text.encode("utf-8")


HEADER = re.compile(rb"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d[,.]\d{3})\s+(\d+):\d+\s+(\w+)\s+(.*)$")
RISK = re.compile(r"(?i)\b(?:lock\w*|unlock\w*|deadlock\w*|repair\w*|damag\w*|corrupt\w*|"
                  r"licen[cs]\w*|recover\w*)\b|锁定|锁住|加锁|解锁|修复|损坏|破损|许可|授权")


def zero_warning(message):
    # 本机 ElmLne.w_R0X0Low 的中英文分类。仅匹配本次线路和两项明确的代用关系。
    text = re.sub(r"\s+", "", message).casefold()
    return ("aipf_ab" in text and ("toolow" in text or "太低" in text)
            and "r0=r1" in text and "x0=x1" in text and not RISK.search(message))


def warning_category(message):
    if zero_warning(message):
        return "线路零序阻抗采用正序值"
    folded = message.casefold()
    if "占位符太少" in folded or "too few placeholders" in folded:
        return "输出格式占位符不足"
    if "unzlocatefile" in folded:
        return "压缩包内文件定位"
    if RISK.search(message):
        return "涉及工作库安全或许可"
    return "未分类"


def classify(line, pid):
    match = HEADER.match(line)
    if not match or int(match[2]) != pid:
        return None
    stamp = match[1].decode().replace(",", ".")
    level = match[3].decode().upper()
    if level in {"INFO", "TRACE", "DEBUG"}:
        return stamp, level, None, False, False
    body = match[4]
    site = re.search(rb"([^\\/\s]+\.(?:cpp|h|hpp|cxx)\(\d+\)):", body)
    component = body.split(maxsplit=1)[0] if body else b""
    location = component + b":" + (site[1] if site else b"")
    source = ("图层辅助模块长度断言" if b"LayerHelper.cpp" in body and b"desc.Length()" in body
              else ("内部断言" if b"DigAssert" in component else "原生模块") +
              "-" + hashlib.sha256(location).hexdigest()[:12])
    risk = any(RISK.search(body.decode(enc, "replace")) for enc in ("utf-8", "gb18030"))
    for enc in ("utf-8", "gb18030"):
        category = warning_category(body.decode(enc, "replace"))
        if category != "未分类":
            source = category
            break
    return stamp, level, source, risk or level not in {"WARN", "WARNING"}, risk


def expected_rejection(record, bounds):
    if bounds is None or record[1] != "ERROR" or record[4]:
        return False
    at = round(datetime.fromisoformat(record[0]).timestamp()*1000)
    return bounds[0] <= at <= bounds[1]


def guard(db):
    # 调用返回后只读新增行；进程退出后再由父进程独立核查全部记录。
    positions = {}
    def scan(bounds=None):
        for file in db.rglob("*.log"):
            with file.open("rb") as stream:
                size = stream.seek(0, 2)
                offset = positions.get(file, 0)
                stream.seek(offset if offset <= size else 0)
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    record = classify(line, os.getpid())
                    if record:
                        check(not record[3] or expected_rejection(record, bounds), "工作库日志达到停止条件")
                    positions[file] = stream.tell()
    return scan


def logs(db, pid, calls=(), started=None, rejection=None):
    rows, warnings = [], []
    start = started.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] if started else ""
    for file in db.rglob("*.log"):
        for line in file.read_bytes().splitlines():
            record = classify(line, pid)
            if record and record[0] >= start:
                rows.append(record)
    rows.sort()
    for record in rows:
        stamp, level, source, stop, risk = record
        if source is None:
            continue
        at = round(datetime.fromisoformat(stamp).timestamp() * 1000)
        matching = [(i, method) for i, (method, begin, end) in enumerate(calls, 1)
                    if begin <= at <= end]
        item = dict(at=stamp, level=level, category=source, calls=matching, stop=stop)
        if rejection and expected_rejection(record, rejection["bounds"]):
            item.update(stop=False, expected_rejection=True, linked_write=rejection["id"],
                        delta_ms=at-calls[rejection["id"]-1][1])
        warnings.append(item)
    times = [r[0] for r in rows]
    return dict(lines=len(rows), first=times[0] if times else None, last=times[-1] if times else None,
                timestamps=times, warning_count=len(warnings), warnings=warnings,
                warning_first=warnings[0]["at"] if warnings else None,
                warning_last=warnings[-1]["at"] if warnings else None)


def fault_counts(stderr):
    return count_signals(stderr.read_bytes())


def count_signals(raw):
    codes = re.findall(rb"Windows fatal exception:\s*(?:code )?([^\r\n]+)", raw)
    return dict(Counter(c.decode("utf-8", "replace") for c in codes))


def windows_event(pid, started, ended=None):
    # 只导出任务准许的四个字段；进程号与时间仅用作过滤条件。
    os.environ["AIPF_PID"] = str(pid)
    os.environ["AIPF_START"] = started.isoformat()
    os.environ["AIPF_END"] = (ended or datetime.now().astimezone()).isoformat()
    raw = p.powershell("""
        $ErrorActionPreference='Stop'
        try {
            $events = Get-WinEvent -FilterHashtable @{LogName='Application';Id=1000;
                StartTime=[DateTime]::Parse($env:AIPF_START);EndTime=[DateTime]::Parse($env:AIPF_END)}
        } catch {
            if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound,*') {throw}
            $events = @()
        }
        foreach ($event in $events) {
            $m = @{}
            ([xml]$event.ToXml()).Event.EventData.Data | ForEach-Object { $m[$_.Name]=$_.InnerText }
            if ($m.ProcessId -and ([int64]$m.ProcessId -eq [int64]$env:AIPF_PID)) {
                @{TimeCreated=$event.TimeCreated.ToString('o');ExceptionCode=$m.ExceptionCode;
                  ModuleName=$m.ModuleName;FaultingOffset=$m.FaultingOffset} | ConvertTo-Json -Compress
                break
            }
        }
        exit 0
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


def supervise(db, label, fn, params=(), fast=False, interrupt=None, launcher=None):
    stderr = Path(p._log.name).parent / f"stderr-{label}.txt"
    trace = stderr.with_name(f"calls-{label}.tsv")
    calls = []
    stderr.touch(exist_ok=False)
    read, write = mp.Pipe(duplex=False)
    stress = fast and db.name == "E-11"
    check(not fast or stress, "快速释放仅用于启动压力测试")
    check(launcher is None or stress, "替代启动器仅用于启动压力测试")
    check(interrupt is None or (db == p.ROOT / "workspace" / "E-13" and not fast),
          "计划中断仅用于 E-13 的实验进程")
    proc = (launcher(write, db, stderr) if launcher else
            mp.Process(target=worker, args=(write, fn, db, params, stderr, fast)))
    start = datetime.now().astimezone()
    proc.start()
    write.close()
    emit("start", label=label, worker=proc.pid, stderr=stderr.name, calls=trace.name)
    phase, last, done = "before", "spawn", False
    killing, elapsed, timeout, pipe_error = None, None, False, None
    begin = rejection = None
    try:
        while True:
            if not read.poll(p.LIMIT):
                timeout = True
                emit("timeout", method=last, limit_s=p.LIMIT)
                proc.kill()
                break
            row = read.recv()
            if isinstance(row, tuple):
                kind, last, at = row
                if kind == "begin":
                    calls.append([last, at, None])
                    if interrupt is not None and killing is None:
                        killing = interrupt.begin(proc, read, last, len(calls))
                else:
                    calls[-1][2] = at
                continue
            p.save(row)
            if row["event"] == "invalid_write_time":
                check(db.name in {"E-06-method", "E-06-string"} and rejection is None and
                      (row["key"], row["requested"]) in {("iopt_mde", 99), ("iopt_shc", "AIPF_T00_BAD_FAULT")}
                      and calls[-1] == ["SetAttribute", row["start_ms"], row["end_ms"]],
                      "非法写入时间与调用不符")
                rejection = dict(id=len(calls), bounds=(row["start_ms"]-1000, row["end_ms"]+1000))
            if row["event"] in ("begin", "end", "exception"):
                at = round(datetime.fromisoformat(row["at"]).timestamp() * 1000)
                last = row["method"]
                if row["event"] == "begin":
                    calls.append([last, at, None])
                else:
                    calls[-1][2] = at
            if row["event"] == "begin" and row["method"] == "GetApplicationExt":
                phase, begin, last = "starting", time.perf_counter(), "GetApplicationExt"
            if row["event"] in ("end", "exception") and row.get("method") == "GetApplicationExt":
                phase, elapsed = "returned", row["seconds"]
            if row["event"] == "interrupt_ready" and interrupt:
                interrupt.arm(proc, row)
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
    kill_to_exit = time.perf_counter() - killing if killing else None
    pending_call = calls[-1][0] if calls and calls[-1][2] is None else None
    code = proc.exitcode
    exit_ms = now_ms()
    emit("worker_exit", label=label, worker=proc.pid, exit_code=code, phase=phase, done=done)
    with trace.open("x", encoding="utf-8", newline="\n") as out:
        print("id\tmethod\tstart_unix_ms\tend_unix_ms\tend_source", file=out)
        for i, record in enumerate(calls, 1):
            interrupted = record[2] is None
            if interrupted:
                record[2] = exit_ms
            print(i, *record, "exit_observed" if interrupted else "worker", sep="\t", file=out)
    size, signals = scrub(stderr)
    evidence = dict(label=label, worker=proc.pid, phase=phase, call_s=elapsed,
                    begin_to_exit_s=observed, exit_code=code, done=done, interrupted=killing is not None,
                    stderr_bytes=size, faulthandler_counts=signals,
                    calls=len(calls), workspace_log=logs(db, proc.pid, calls, start, rejection))
    if stress:
        evidence.update(spawn_ms=round(start.timestamp()*1000), exit_observed_ms=exit_ms)
    if code:
        try:
            evidence["windows_event"] = windows_event(proc.pid, start)
        except Exception:
            emit("exit", **evidence, event_query_failed=True)
            raise
    emit("exit", **evidence)
    warnings = evidence["workspace_log"]["warnings"]
    check(not timeout and not any(w["stop"] for w in warnings), "调用超时或工作库日志达到停止条件")
    check(not warnings or not code, "工作库告警伴随异常退出")
    check(all(len(w["calls"]) == 1 or (w.get("expected_rejection") and not w["calls"])
              for w in warnings), "告警无法唯一对应调用")
    if killing:
        check(code == -15 and pipe_error and phase == "returned" and not done, "未确认计划中断")
        emit("interrupted", worker=proc.pid, method=interrupt.method, pipe=pipe_error,
             final_call=calls[-1][0], pending_call=pending_call, exit_code=code,
             kill_to_observed_exit_s=kill_to_exit)
        check(pending_call == interrupt.method, "未确认目标调用在中断时仍未返回")
        return evidence
    if stress and code and phase == "starting":
        # E-11 中仅原生启动调用尚未返回就退出时计入崩溃序列，组内不重试。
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
    check(not db.parent.is_junction() and not db.parent.is_symlink() and db.resolve() == db, "库路径异常")
    db.mkdir(parents=True, exist_ok=False)
    version = win32api.GetFileVersionInfo(str(p.HOME / "PowerFactory.exe"), "\\")
    hi, lo = version["FileVersionMS"], version["FileVersionLS"]
    pf_version = f"{hi >> 16}.{hi & 65535}.{lo >> 16}.{lo & 65535}"
    with path.open("x", encoding="utf-8", newline="\n") as p._log:
        emit("run", experiment=base, command=f"python -I -B experiments/{base}/script.py " + " ".join(sys.argv[1:]),
             workspace=db.name, initially_empty=not any(db.iterdir()), timeout_s=p.LIMIT,
             python=sys.version.split()[0], python_bits=64 if sys.maxsize > 2**32 else 32,
             pf_version=pf_version)
        try:
            check(pf_version == "24.0.2.0", "安装版本不符")
            yield db
            wait_logs(db)
            p.cleanup(db)
        except Exception as exc:
            emit("halt", **p.error(exc), workspace_retained=db.exists())
            raise
