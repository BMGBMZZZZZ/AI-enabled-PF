"""T01 现场实验：独立库，串行工作进程，逐调用计时和退出诊断。"""
from collections import Counter
from datetime import datetime
import gc
import hashlib
import importlib.metadata as metadata
import inspect
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback

import win32api
import win32con
import win32event
import win32file

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
DB = ROOT / "workspace" / "t01-pf"
MARKER = DB.with_suffix(".json")
SOURCE = REPO / "cases/networks/N01_RAD.json"
sys.path.insert(0, str(ROOT.parent / "T00/experiments"))
import session as s
import network as net
from session import call, check, emit, p

# 只在当前解释器中复用已验收的计时、日志、去敏及电网身份核对函数。
p.ROOT = ROOT
net.PROJECT = "AIPF_N01_RAD"
net.GRID = "AIPF_N01_GRID"
original_classify = s.classify
MOTOR_ERROR = "原生模块-5101be85ce07"
EXTRA_RISK = re.compile(r"(?i)恢复|锁|损毁|破坏|修补|复原|还原|损坏|授权|restor|recover|rebuild|corrupt|licen[cs]|repair|damag|lock")


def sha(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def zero_substitution(text):
    text = re.sub(r"\s+", "", text.casefold())
    return ("r0=r1" in text or "x0=x1" in text or
            (("零序" in text or "zerosequence" in text or "zero-sequence" in text)
             and any(t in text for t in ("正序", "替代", "代替", "改用", "positivesequence", "positive-sequence"))))


def classify(line, pid):
    record = original_classify(line, pid)
    if record and record[2] and any(zero_substitution(line.decode(c, "replace")) for c in ("utf8", "gb18030")):
        return record[0], record[1], "零序参数被替代", True, True
    if record and record[1] == "ERROR" and any(EXTRA_RISK.search(line.decode(c, "replace"))
                                               for c in ("utf8", "gb18030")):
        return record[0], record[1], "工作库风险", True, True
    return record


s.classify = classify


class LogIndex:
    """逐调用查本 PID 与共享日志；退出时核对异 PID 独占日志摘要，父进程再查全部日志。"""
    def __init__(self, db):
        self.root = db
        self.history = {}
        self.handle = win32file.FindFirstChangeNotification(
            str(db), True, win32con.FILE_NOTIFY_CHANGE_FILE_NAME | win32con.FILE_NOTIFY_CHANGE_DIR_NAME)
        for file in db.rglob("*.log"):
            if file.stem.isdecimal() and int(file.stem) != os.getpid():
                body = file.read_bytes()
                ids = {int(m[2]) for line in body.splitlines() if (m := s.HEADER.match(line))}
                if ids == {int(file.stem)}:
                    self.history[file] = hashlib.sha256(body).digest()
        emit("log_index", exclusive_history=len(self.history), current_pid=os.getpid(),
             shared_and_current_every_call=True, entire_database_at_exit=True)
        self.files = None

    def rglob(self, pattern):
        check(pattern == "*.log", "日志过滤器异常")
        while True:
            state = win32event.WaitForSingleObject(self.handle, 0)
            if state == win32event.WAIT_TIMEOUT:
                if self.files is not None:
                    return self.files
            else:
                check(state == win32event.WAIT_OBJECT_0, "工作库日志目录监视异常")
                win32file.FindNextChangeNotification(self.handle)
            self.files = [f for f in self.root.rglob(pattern) if f not in self.history]

    def close(self):
        if self.handle is not None:
            win32file.FindCloseChangeNotification(self.handle)
            self.handle = None
        else:
            return
        changed = sum(not f.is_file() or hashlib.sha256(f.read_bytes()).digest() != digest
                      for f, digest in self.history.items())
        emit("history_unchanged", count=len(self.history), changed=changed)
        check(not changed, "异进程独占日志发生变化，请隔离核查")

    def guard(self, bounds=None):
        """与 T00 同一分级。已触发异常的行只抛一次，允许 finally 核对恢复；父进程仍拒收。"""
        stop = False
        for file in self.rglob("*.log"):
            with file.open("rb") as stream:
                size = stream.seek(0, 2)
                offset = self.positions.get(file, 0)
                stream.seek(offset if offset <= size else 0)
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    r = classify(line, os.getpid())
                    self.positions[file] = stream.tell()
                    if r and r[3] and not s.expected_rejection(r, bounds):
                        emit("log_stop", stamp=r[0], level=r[1], category=r[2], risk=r[4])
                        stop = True
        check(not stop, "工作库日志达到停止条件")


def paired_write(obj, key, target, *, exact=True):
    """先取得同一次写操作的诊断回读，再联合检查日志。任何异常均不再写下一项。"""
    check(exact and call(obj, "HasAttribute", key), "属性不存在或写入模式不符：" + key)
    desc = call(obj, "GetAttributeDescription", key)
    unit = call(obj, "GetAttributeUnit", key)
    identity = net.value(obj)
    val = net.value(target)
    write, read = {}, {}
    s._timed(obj, "SetAttribute", key, target, trial=write)
    actual = s._timed(obj, "GetAttribute", key, trial=read)
    ok = ("failure" not in write and "failure" not in read and
          (isinstance(actual, (int, float)) and abs(actual-target) <= 1e-6*abs(target)
           if isinstance(target, float) else actual == target))
    # 对象型回读尚需查询类名和对象名，先保存标量及异常，再触发工作库门禁。
    serial = isinstance(actual, (float, int, str, bool, type(None)))
    if serial:
        emit("write", obj=identity, key=key, description=desc, unit=unit, requested=val, readback=actual,
             matches=ok, write=write, read=read)
    s._guard()
    if not serial:
        emit("write", obj=identity, key=key, description=desc, unit=unit, requested=val,
             readback=net.value(actual), matches=ok, write=write, read=read)
    check(ok, "写入异常或回读不符：" + key)
    return actual


def preflight():
    state = json.loads(p.powershell(r"""
        $ErrorActionPreference='Stop'
        $id=[Security.Principal.WindowsIdentity]::GetCurrent()
        $me=[Security.Principal.WindowsPrincipal]::new($id)
        $pf=@(Get-CimInstance Win32_Process -Filter "Name='PowerFactory.exe' OR Name='PFEngine.exe'" |
            Select-Object ProcessId,Name,@{n='readable';e={![string]::IsNullOrEmpty($_.ExecutablePath)}},
            @{n='installation';e={$_.ExecutablePath -eq (Join-Path $env:PF_HOME $_.Name)}})
        @{elevated=$me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator);
          integrity=([regex]::Match((whoami /groups | Out-String),'S-1-16-\d+')).Value;
          engines=$pf} | ConvertTo-Json -Depth 3 -Compress
    """))
    state["other_python_engines"] = p.other_workers()
    emit("preflight", **state)
    check(not state["elevated"] and state["integrity"] == "S-1-16-8192", "执行权限不是普通权限")
    check(all(x["readable"] for x in state["engines"]), "状态不明：无法读取界面进程路径")
    check(not state["engines"] and not state["other_python_engines"], "已有 PF 进程，未核实异库")


def window(app, pf, label, clear=False):
    out = call(app, "GetOutputWindow")
    call(out, "Flush")
    kinds = pf.OutputWindow.MessageType
    warnings = call(out, "GetContent", kinds.Warn)
    errors = call(out, "GetContent", kinds.Error)
    messages = call(out, "GetContent")
    zero = any(zero_substitution(x) for x in warnings + errors)
    risks = sum(bool(s.RISK.search(x)) for x in warnings + errors)
    emit("window", label=label, messages=len(messages), errors=len(errors), warnings=len(warnings),
         categories=Counter(s.warning_category(x) for x in warnings + errors), zero_substitution=zero, risks=risks)
    check(not zero and not errors and not risks, "输出窗口出现零序替代、错误或风险")
    if clear:
        call(out, "Clear")
        call(out, "Flush")
        check(not call(out, "GetContent", kinds.Warn) and not call(out, "GetContent", kinds.Error),
              "未清空原生消息")


def switch(app, mode, reason):
    if reason == "restore":
        # 两次调用均计时。先完成恢复和独立回读，再让旧日志触发停止。
        write, read = {}, {}
        s._timed(app, "SetAttributeModeInternal", mode, trial=write)
        actual = s._timed(app, "IsAttributeModeInternal", trial=read)
        emit("mode", reason=reason, requested=mode, readback=actual, write=write, read=read)
        s._guard()
        check("failure" not in write and "failure" not in read and actual == mode, "访问模式恢复失败")
        return
    call(app, "SetAttributeModeInternal", mode)
    actual = call(app, "IsAttributeModeInternal")
    emit("mode", reason=reason, requested=mode, readback=actual)
    check(actual == mode, "访问模式回读不符")


def launch(pf, db):
    args = f'/general.workspacedirectory "{db}"'
    check(db in (ROOT/"workspace"/"t01-pf", ROOT/"workspace"/"t01-import"), "未登记的工作库")
    emit("launch", arguments=[None, None, f'/general.workspacedirectory "<WORKSPACE>/workspace/{db.name}"'])
    with p.timing("GetApplicationExt"):
        return pf.GetApplicationExt(None, None, args)


def tools_trial(db):
    """实调包的加载和连接方法；阻止默认库和未经回读的自动项目设置变更。"""
    from powerfactory_tools.versions.pf2024 import interface as module
    cls = module.PowerFactoryInterface
    deps = {}
    for dist in metadata.distributions():
        info = dist.metadata
        license_id = info.get("License-Expression") or info.get("License") or next(
            (k.rsplit(" :: ", 1)[-1] for k in info.get_all("Classifier", []) if k.startswith("License ::")), "")
        deps[info["Name"]] = [dist.version, license_id.split("\n")[0].strip()]
    emit("package", installed=deps, requires_python=metadata.metadata("ieeh-powerfactory-tools")["Requires-Python"],
         module_versions=[v.value for v in module.ValidPythonVersion], pf=module.POWERFACTORY_VERSION,
         workspace_argument="workspacedirectory" in inspect.signature(cls).parameters,
         methods={name: hasattr(cls, name) for name in ("create_project", "create_object", "create_ldf_command",
                  "create_short_circuit_command", "create_transformer", "terminal", "result", "get_attribute")},
         constructor_used=False)
    check(module.POWERFACTORY_VERSION == p.HOME.name and p.PY == "3.12", "包的接口版本不匹配")
    obj = object.__new__(cls)
    obj.python_version = module.ValidPythonVersion.VERSION_3_12
    obj.powerfactory_path = p.HOME.parent
    obj.powerfactory_ini_name = obj.powerfactory_service_pack = None
    obj.powerfactory_user_profile = obj.powerfactory_user_password = None
    p._dll = os.add_dll_directory(str(p.HOME))
    with p.timing("load_powerfactory_module_from_path"):
        pf = obj.load_powerfactory_module_from_path()
    check(Path(pf.__file__).resolve() == p.INTERFACE / "powerfactory.pyd", "包加载的接口路径不匹配")
    emit("interface", path="<PF_HOME>/Python/3.12/powerfactory.pyd")

    class Isolated:
        ExitError = pf.ExitError

        def GetApplicationExt(self, user, password, options):
            check(user is password is options is None, "包的启动参数超出预期")
            emit("package_connection", method="connect_to_app", original_options=options, workspace_enforced=True)
            return launch(pf, db)

    return pf, obj.connect_to_app(Isolated())


def worker(pipe, fn, db, stderr, tools):
    s._sender = p._pipe = pipe
    s.attach(stderr)
    index = None
    try:
        index = LogIndex(db)
        index.positions = {}
        s._guard = index.guard
        emit("diagnostics", file=stderr.name, faulthandler=s.faulthandler.is_enabled())
        if tools:
            pf, app = tools_trial(db)
        else:
            pf = p.load()
            app = launch(pf, db)
        check(app is not None, "未取得应用对象")
        s._guard()
        workspace = Path(call(app, "GetWorkspaceDirectory")).resolve()
        home = Path(call(app, "GetInstallationDirectory")).resolve()
        idle = call(app, "GetActiveProject") is None
        emit("connected", workspace_matches=workspace == db, installation_matches=home == p.HOME,
             no_project=idle, modules=p.modules())
        check(workspace == db and home == p.HOME and idle, "工作库、安装或初始工程不符合隔离条件")
        window(app, pf, "startup", clear=True)
        mode = call(app, "IsAttributeModeInternal")
        emit("original_mode", mode=mode)
        try:
            switch(app, 1, "internal")
            if Path(stderr).name.startswith(tuple(f"SP-{k:02}-" for k in range(5, 12))):
                net.write = paired_write
            fn(app, pf)
            window(app, pf, "finish")
        finally:
            switch(app, mode, "restore")
        check(call(app, "GetActiveProject") is None, "结束时仍有活动工程")
        with p.timing("release"):
            del app
            gc.collect()
        index.close()
        index = None
        emit("done")
    except BaseException as exc:
        emit("worker_error", **p.error(exc))
        traceback.print_exc()
        sys.exit(1)
    finally:
        if index is not None:
            index.close()


def archive_read(path):
    # 仅用于工作进程退出后的标准错误归档。权限不变，其他异常直接上报。
    deadline = time.monotonic() + 10
    retries = 0
    while True:
        try:
            return path.read_bytes(), retries
        except PermissionError as exc:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            retries += 1
            emit("archive_retry", file=path.name, retry=retries, errno=exc.errno)
            time.sleep(min(remaining, 0.25))


def archive(raw, stderr, data):
    content, first = archive_read(raw)
    cleaned = re.sub(rb"\r+\n", b"\n", s.clean_bytes(content))
    counts = s.count_signals(content)
    check(counts == s.count_signals(cleaned), "去敏前后异常计数不同")
    with stderr.open("xb") as stream:
        stream.write(cleaned)
    saved, second = archive_read(stderr)
    digest = hashlib.sha256(cleaned).hexdigest()
    check(hashlib.sha256(saved).hexdigest() == digest and s.count_signals(saved) == counts,
          "归档文件摘要或计数不符")
    data.update(stderr_sha256_lf=digest, faulthandler_counts=counts, archive_retries=[first, second])


def monitor(folder, label, fn, tools):
    stderr = folder / f"stderr-{label}.txt"
    raw = DB.parent / (folder.name + "-" + stderr.name)
    trace = folder / f"calls-{label}.tsv"
    check(not stderr.exists() and not trace.exists(), "诊断文件已存在")
    raw.touch(exist_ok=False)
    reader, writer = mp.Pipe(duplex=False)
    child = mp.Process(target=worker, args=(writer, fn, DB, raw, tools))
    start = datetime.now().astimezone()
    child.start()
    writer.close()
    emit("start", worker=child.pid, label=label, stderr=stderr.name, calls=trace.name)
    calls, closed, done = [], None, False
    phase, deadline, timeout = "spawn", None, False
    cleanup, observed = [], []
    try:
        while True:
            remaining = p.LIMIT if deadline is None else max(0, deadline-time.monotonic())
            if not reader.poll(remaining):
                timeout = True
                break
            item = reader.recv()
            if isinstance(item, dict):
                p.save(item)
                kind = item["event"]
                if kind in ("delete", "deactivated", "mode", "restore", "retained"):
                    cleanup.append(item)
                if kind == "motor_error_observed" and label in ("motor2-1", "motor2-2") and folder.name == "SP-01":
                    observed.append(item)
                if kind == "done":
                    done = True
                    break
                if kind not in ("begin", "end", "exception"):
                    continue
                stamp = datetime.fromisoformat(item["at"]).timestamp()
                ms, method = round(stamp*1000), item["method"]
                if method == "GetApplicationExt":
                    phase = "starting" if kind == "begin" else "returned"
                if method == "release" and kind == "begin":
                    phase = "release"
                    deadline = time.monotonic()+max(0, p.LIMIT-(time.time()-stamp))
            else:
                kind, method, ms = item
            if kind == "begin":
                calls.append([method, ms, None])
            else:
                check(calls and calls[-1][0] == method and calls[-1][2] is None, "调用记录次序异常")
                calls[-1][2] = ms
    except (EOFError, BrokenPipeError) as exc:
        closed = type(exc).__name__
        emit("pipe_closed", worker=child.pid, exception=closed)
    finally:
        reader.close()
        if not timeout:
            child.join(p.LIMIT if deadline is None else max(0, deadline-time.monotonic()))
        if child.is_alive():
            timeout = True
            child.kill()
            child.join(10)
        end = datetime.now().astimezone()
    code = child.exitcode
    released_late = timeout and phase == "release"
    emit("worker_exit", worker=child.pid, exit_code=code, done=done, phase=phase,
         timeout=timeout, release_timeout=released_late, observed=end.isoformat())
    check(not child.is_alive(), "本次子进程未退出")
    data = dict(label=label, worker=child.pid, start=start.isoformat(), end=end.isoformat(),
                exit_code=code, phase=phase, pipe_error=closed, done=done, timeout=timeout,
                release_timeout=released_late, stderr=stderr.name, trace=trace.name,
                windows_event=dict.fromkeys(["TimeCreated", "ExceptionCode", "ModuleName", "FaultingOffset"]),
                cleanup=cleanup, calls=len(calls))
    try:
        with trace.open("x", encoding="utf-8", newline="\n") as stream:
            print("id\tmethod\tstart_unix_ms\tend_unix_ms\tend_source", file=stream)
            for i, record in enumerate(calls, 1):
                incomplete = record[2] is None
                if incomplete:
                    record[2] = round(end.timestamp()*1000)
                print(i, *record, "exit_observed" if incomplete else "worker", sep="\t", file=stream)
        if code:
            data["windows_event"] = s.windows_event(child.pid, start)
        data["workspace_log"] = s.logs(DB, child.pid, calls, start)
        if observed and done and code == 0 and not timeout:
            # 进程正常退出后，逐条与实际调用起止及原始错误分类核对。保留原级别和原归属。
            for w in data["workspace_log"]["warnings"]:
                if (w["level"], w["category"]) != ("ERROR", MOTOR_ERROR):
                    continue
                ms = round(datetime.fromisoformat(w["at"]).timestamp()*1000)
                for entry in observed:
                    hit = ["SetAttribute", entry["begin_ms"], entry["end_ms"]]
                    if (entry["pid"] == child.pid and entry["stamp"] == w["at"]
                            and entry["object"] in ("AIPF_M2_A", "AIPF_M2_B") and calls.count(hit) == 1
                            and hit[1]-1000 <= ms <= hit[2]+1000):
                        w.update(stop=False, disqualified=True, linked_write=calls.index(hit)+1,
                                 observed_type=entry["object"], key=entry["key"])
                        observed.remove(entry)
                        break
        archive(raw, stderr, data)
    finally:
        emit("exit", **data)
    warnings = data["workspace_log"]["warnings"]
    check(not observed and not any(w["stop"] or (len(w["calls"]) != 1 and not w.get("disqualified"))
                                   for w in warnings), "工作库异常或告警归属不明")
    check(not warnings or (not code and not timeout), "警告伴随异常退出或超时")
    check(not timeout or released_late, "工作进程调用超时")
    if released_late:
        emit("release_timeout", worker=child.pid, limit_s=p.LIMIT)
    elif phase == "starting" and code == s.START_CRASH:
        check(all(data["windows_event"].values()), "启动崩溃事件不完整")
    else:
        check(code == 0 and done, "工作进程异常结束")
    return data


def diagnostics():
    rows = []
    for path in sorted((ROOT / "spikes").glob("SP-*/output*.txt")):
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            row = json.loads(line)
            if row["event"] == "exit":
                audit = path.with_name("audit-fields.json")
                if path.name == "output-fields.txt" and audit.is_file():
                    extra = json.loads(audit.read_text(encoding="utf8"))
                    check(row["worker"] == extra["worker"] and sha(path) == extra["log_sha256_lf"],
                          "盘点补证与原始记录不符")
                    row.update(offline_supplement=audit.name, **{key: extra[key] for key in
                               ("workspace_log", "faulthandler_counts", "stderr_sha256_lf")})
                rows.append(dict(spike=path.parent.name, source=f"{path.name}:{i}", **row))
    rows.sort(key=lambda x: x["start"])
    (ROOT / "diagnostics.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2)+"\n",
                                           encoding="utf-8", newline="\n")
    return rows


def run(script, fn, stage="", *, initialize=False):
    folder = Path(script).resolve().parent
    check(not stage or re.fullmatch(r"[a-z0-9-]+", stage), "阶段标签无效")
    dest = folder / ("output" + ("-"+stage if stage else "") + ".txt")
    with dest.open("x", encoding="utf-8", newline="\n") as p._log:
        try:
            version = win32api.GetFileVersionInfo(str(p.HOME / "PowerFactory.exe"), "\\")
            a, b = version["FileVersionMS"], version["FileVersionLS"]
            pf_version = f"{a >> 16}.{a & 65535}.{b >> 16}.{b & 65535}"
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
            emit("run", spike=folder.name, stage=stage, revision=revision, pf_version=pf_version,
                 python=sys.version.split()[0], bits=64 if sys.maxsize > 2**32 else 32,
                 timeout_s=p.LIMIT, model_sha256_lf=sha(SOURCE), workspace=DB.name,
                  command=f"python -I -B spikes/{folder.name}/script.py " + " ".join(sys.argv[1:]))
            if folder.name >= "SP-05" or (folder.name,stage)==("SP-01","verify-fields"):
                inputs = [*sorted((REPO/"cases/networks").glob("*.json")),
                          *sorted((REPO/"cases/suites").glob("*.csv"))]
                scripts = [*sorted(folder.parent.glob("*.py")), *sorted(folder.glob("*.py"))]
                emit("sources", sha256_lf={f.relative_to(REPO).as_posix(): sha(f) for f in inputs+scripts},
                     marker_anchor=SOURCE.name, log_index="recursive_file_and_dir_change",
                     log_scan="current_and_shared_each_call_history_digest_full_post_exit")
            check(pf_version == "24.0.2.0" and p.PY == "3.12" and sys.maxsize > 2**32 and
                  (p.INTERFACE / "powerfactory.pyd").is_file(), "版本或位数不符")
            preflight()
            check(DB.resolve() == DB and not DB.is_junction() and not DB.is_symlink() and
                  not DB.parent.is_junction() and not MARKER.is_symlink(), "库位置异常")
            if initialize:
                check((folder.name, DB.name) in (("SP-01","t01-pf"),("SP-08","t01-import")),
                      "初始化入口与独立库不符")
                check(not MARKER.exists(), "初始化标记已存在")
                DB.mkdir(parents=True, exist_ok=False)
                check(not any(DB.iterdir()), "新库不为空")
                MARKER.write_text(json.dumps([DB.stat().st_ino, sha(SOURCE)]), encoding="utf-8")
            check(json.loads(MARKER.read_text(encoding="utf8")) == [DB.stat().st_ino, sha(SOURCE)],
                  "工作库身份或输入变化")
            emit("workspace", new=initialize, initially_empty=not any(DB.iterdir()), identity_verified=True)
            for attempt in (1, 2):
                result = monitor(folder, f"{stage or 'run'}-{attempt}", fn, initialize and folder.name=="SP-01")
                preflight()
                if result["exit_code"] != s.START_CRASH:
                    break
                check(attempt == 1, "启动崩溃重试仍失败")
                emit("retry", reason="0xC0000409", same_workspace=True)
            records = [r for r in diagnostics() if r["spike"] == folder.name]
            check(len(records) < 2 or not all(x["release_timeout"] for x in records[-2:]),
                  "同一子任务连续两次释放超时")
            s.wait_logs(DB)
            emit("complete", stage=stage, workspace_retained=True)
        except Exception as exc:
            emit("halt", **p.error(exc), workspace_retained=DB.exists())
            diagnostics()
            raise
    diagnostics()


def stage(script, actions):
    """每次尝试独立保留日志。只允许固定实验动作，可附加一次性证据标签。"""
    action, *suffix = sys.argv[1:]
    check(action in actions and len(suffix) <= 1, "未知实验动作或标签过多")
    tag = "-".join(([action] if action != "run" else []) + suffix)
    run(script, actions[action], tag)
