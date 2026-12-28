"""独立工作库、进程监督和限定的恢复。只供 T01 路径三验证使用。"""
from contextlib import contextmanager
import gc
import json
from pathlib import Path
import subprocess
import sys
import traceback

import lab
from lab import call, check, emit, net, p, s
import dispatch
from guarded import WriteGate
from n01 import configure
import neutral
from solve import verify_options
import study


BASE = "867b074d9bf9b53280636d428dbb3242f675f8e6"
LOCAL = lab.ROOT / "workspace" / "path-three"
GATE = None


def encode(item):
    if item is None or type(item) in (bool, int, float, str):
        return item
    if isinstance(item, (list, tuple)):
        return [encode(v) for v in item]
    # 仅做回读诊断。同一次 GetAttribute 的记录已发给父进程，下面不触发日志门禁。
    return [GATE.raw(item, "GetClassName"), GATE.raw(item, "GetAttribute", "loc_name")]


def write(obj, key, value, *, exact=True):
    GATE.require_open("SetAttribute")
    check(exact and call(obj, "HasAttribute", key), "不允许观察式写入或属性不存在：" + key)
    return GATE.pair(obj, value, identity=net.value(obj), attribute=key,
                     unit=call(obj, "GetAttributeUnit", key),
                     description=call(obj, "GetAttributeDescription", key))


@contextmanager
def command_restore(obj, keys):
    saved = {k: net.get(obj, k) for k in keys}
    identity = net.value(obj)
    values = {k: net.value(v) for k, v in saved.items()}
    emit("saved", obj=identity, values=values)
    try:
        yield
        configure(obj, **saved)
        verify_options(obj, saved, "restored")
    except Exception:
        GATE.isolate("command_group")
        emit("restore", obj=identity, verified=False, saved=values)
        raise
    emit("restore", obj=identity, verified=True)


@contextmanager
def operating_case(m, case):
    cid = case["case_id"]
    before = dispatch.snapshot(m, cid + "-initial")
    plan = dispatch.changes(m, case, before)
    emit("changes", case_id=cid, plan=plan, mode="direct")
    try:
        for name, key, value in plan:
            write(m.obj[name], key, value)
        yield dispatch.validate(m, case, before, plan)
        for name, key, _ in reversed(plan):
            write(m.obj[name], key, before[name][key])
        after = dispatch.snapshot(m, cid + "-restored")
        diff = [(n, k) for n, values in before.items() for k, v in values.items() if after[n][k] != v]
        check(not diff, "工况恢复不符：" + cid)
    except Exception:
        GATE.isolate("operating_case")
        emit("restored_state", case_id=cid, verified=False)
        raise
    emit("restored_state", case_id=cid, changed=len(plan), differences=diff, verified=True)


def worker(pipe, action, db, stderr, fresh):
    global GATE
    s._sender = p._pipe = pipe
    s.attach(stderr)
    log_index = lab.LogIndex(db)
    log_index.positions = {}
    GATE = WriteGate(s._timed, log_index.guard, encode, emit, p.error)
    s._timed, s._guard, net.write = GATE.timed, GATE.guard, write
    study.temporary = command_restore
    emit("diagnostics", file=stderr.name, faulthandler=s.faulthandler.is_enabled())
    try:
        pf = p.load()
        emit("launch", arguments=[None, None, '/general.workspacedirectory "<WORKSPACE>/' + db.name + '"'])
        with p.timing("GetApplicationExt"):
            app = pf.GetApplicationExt(None, None, f'/general.workspacedirectory "{db}"')
        check(app is not None, "未取得应用对象")
        workspace = Path(call(app, "GetWorkspaceDirectory")).resolve() == db
        installation = Path(call(app, "GetInstallationDirectory")).resolve() == p.HOME
        idle = call(app, "GetActiveProject") is None
        emit("connected", workspace_matches=workspace, installation_matches=installation,
             no_project=idle, modules=p.modules())
        check(workspace and installation and idle, "连接身份不符")
        if fresh:
            user = call(app, "GetCurrentUser")
            projects = call(user, "GetContents", "*.IntPrj", 1)
            emit("clean_database", projects=len(projects))
            check(not projects, "新库已有项目")
        lab.window(app, pf, "startup", clear=True)
        original = call(app, "IsAttributeModeInternal")
        emit("original_mode", mode=original)
        try:
            GATE.pair(app, 1, identity=["Application"], mode_reason="internal")
            action(app, pf)
            GATE.require_open("finish")
            lab.window(app, pf, "finish")
            check(call(app, "GetActiveProject") is None, "结束时仍有活动工程")
        finally:
            try:
                GATE.pair(app, original, identity=["Application"], mode_reason="restore")
            finally:
                with p.timing("release"):
                    del app
                    gc.collect()
        log_index.close()
        emit("done")
    except BaseException as exc:
        emit("worker_error", **p.error(exc))
        traceback.print_exc()
        sys.exit(1)
    finally:
        log_index.close()


def run(folder, phase, library, action, *, fresh, inputs):
    """只重开同一任务目录内上一阶段已正常结束并核对的库。"""
    db = folder / library
    lease = db.with_suffix(".json")
    stage = folder / phase
    repo = lab.REPO
    check(folder.parent == LOCAL and folder.resolve() == folder and db.resolve() == db
          and not db.is_junction() and not lease.is_symlink(), "工作目录存在跳转")
    check(not stage.exists() and not stage.is_symlink(), "阶段已运行")
    check(not LOCAL.is_junction() and LOCAL.resolve() == LOCAL, "工作目录存在跳转")
    check(isinstance(fresh, bool) and library != phase, "工作库标识异常")
    loaded = None if fresh else json.loads(lease.read_text(encoding="utf-8"))
    if fresh:
        check(not lease.exists() and not db.exists(), "工作库不是全新")
    else:
        check(loaded.get("reopen") is True and loaded.get("inode") == db.stat().st_ino,
              "工作库不可复用或已变化")
    log = stage / "log.txt"
    stage.mkdir(parents=True, exist_ok=False)
    with log.open("x", encoding="utf-8", newline="\n") as p._log:
        version = lab.win32api.GetFileVersionInfo(str(p.HOME / "PowerFactory.exe"), "\\")
        first, last = version["FileVersionMS"], version["FileVersionLS"]
        release = f"{first >> 16}.{first & 65535}.{last >> 16}.{last & 65535}"
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True, timeout=15).strip()
        emit("run", phase=phase, work_library=library, fresh=fresh, reference_commit=BASE,
             revision=sha, pf_version=release, python=sys.version.split()[0],
             bits=64 if sys.maxsize > 2**32 else 32, timeout_s=p.LIMIT)
        try:
            check(release == "24.0.2.0" and p.PY == "3.12" and sys.maxsize > 2**32 and
                  (p.INTERFACE / "powerfactory.pyd").is_file(), "PF 与 Python 接口版本不符")
            neutral.inputs()
            emit("sources", sha256_lf={f.relative_to(repo).as_posix(): lab.sha(f) for f in inputs})
            lab.preflight()
            if fresh:
                db.mkdir(exist_ok=False)
                check(not any(db.iterdir()), "新建数据库目录不为空")
            emit("workspace", new=fresh, initially_empty=not any(db.iterdir()),
                 prior_phase=None if fresh else loaded["phase"], identity_verified=True)
            state = dict(inode=db.stat().st_ino, reopen=False, phase=phase)
            lease.write_text(json.dumps(state), encoding="utf-8")
            # 原监督器保留逐调用时序、超时、日志归属和标准错误。仅本入口换工作进程函数。
            lab.DB, old_worker = db, lab.worker
            lab.worker = worker
            try:
                for attempt in (1, 2):
                    try:
                        reply = lab.monitor(stage, f"pf-{attempt}", action, fresh)
                    finally:
                        lab.preflight()
                    if reply["exit_code"] != s.START_CRASH:
                        break
                    check(attempt == 1, "启动崩溃重试仍失败")
                    emit("retry", reason="0xC0000409", same_workspace=True)
            finally:
                lab.worker = old_worker
            check(reply["exit_code"] == 0 and reply["done"] and not reply["timeout"], "工作进程未完成")
            s.wait_logs(db)
            emit("complete", phase=phase, work_library=library)
            state["reopen"] = True
            lease.write_text(json.dumps(state), encoding="utf-8")
        except Exception as exc:
            emit("halt", **p.error(exc), work_library=library, retained=db.is_dir())
            raise
    return log
