"""在外部启动调用尚未返回时终止本实验工作进程；再连接同一个隔离库。"""
from pathlib import Path
import json
import re
import sys
from time import perf_counter

import win32api

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import probe as p


def connect_check(db, trial):
    pf = p.load()
    app = p.connect(pf, db)
    window = p.call(app, "GetOutputWindow")
    messages = p.call(window, "GetContent")
    flags = [msg for msg in messages if re.search(r"(?i)locked|repair|corrupt|recover|被锁|锁定|修复|损坏", msg)]
    p.emit("reconnected" if trial else "baseline", trial=trial,
           output_messages=len(messages), lock_repair_messages=len(flags))
    del window
    with p.timing("release"):
        del app
        p.gc.collect()
    p.check(not flags, "输出窗口有锁或修复相关消息，停止检查")


def interrupt(db, trial):
    before, workers = p.engines(), p.other_workers()
    p.emit("preflight", trial=trial, engines=before, python_engines=workers)
    p.check(not before and not workers, "存在其他 PF 会话")
    read, write = p.mp.Pipe(duplex=False)
    proc = p.mp.Process(target=p._child, args=(write, connect_check, db, (trial,)))
    proc.start()
    write.close()
    try:
        while True:
            p.check(read.poll(p.LIMIT), "启动准备超时")
            row = read.recv()
            p.save(row)
            p.check(row["pid"] == proc.pid and row["event"] not in ("stop", "exception", "done"),
                    "工作进程状态异常")
            if row["event"] == "begin" and row.get("method") == "GetApplicationExt":
                break
        start = perf_counter()
        # 不以进程名选择或终止目标；只使用本次创建的进程句柄。
        p.check(not read.poll(4), "启动调用已返回，未执行终止")
        handle = win32api.OpenProcess(0x0410, False, proc.pid)
        try:
            loaded = p.modules(handle)
        finally:
            handle.Close()
        owner = {"powerfactory.pyd", "digapi.dll", "digcal.dll"}.issubset(loaded)
        p.emit("target", worker=proc.pid, modules=loaded, pf_in_worker=owner,
               call_pending=not read.poll(), elapsed_s=perf_counter() - start)
        p.check(owner and proc.is_alive() and not read.poll(), "无法确认 PF 调用仍在本次进程中执行")
        sent = perf_counter()
        proc.kill()
        proc.join(p.LIMIT)
        elapsed = perf_counter() - sent
        p.check(not proc.is_alive(), "终止后进程未退出")
        eof = False
        try:
            if read.poll(max(0, p.LIMIT - elapsed)):
                p.save(read.recv())
        except (EOFError, BrokenPipeError) as exc:
            p.emit("disconnected", trial=trial, observed_s=perf_counter() - sent, **p.error(exc))
            eof = True
        p.emit("terminated", trial=trial, worker=proc.pid, exit_code=proc.exitcode,
               exit_s=elapsed, pipe_eof=eof, observed_s=perf_counter() - sent)
        p.check(eof and proc.exitcode != 0, "未确认通信中断或异常退出")
    finally:
        if proc.is_alive():
            proc.join(p.LIMIT)
            if proc.is_alive():
                proc.kill()
                proc.join(10)
        read.close()
    remaining, workers = p.engines(), p.other_workers()
    p.emit("released", trial=trial, engines=remaining, python_engines=workers)
    p.check(not remaining and not workers, "工作进程未完全释放")


def finish_first():
    # 首次运行的 Windows 管道在 poll 处直接抛出 109。保留该观测，只续做重连和下一轮。
    log = Path(__file__).with_name("output.txt")
    db = p.ROOT / "workspace/E-04"
    rows = [json.loads(s) for s in log.read_text(encoding="utf-8").splitlines()]
    target, result = rows[-2:]
    p.check(target["event"] == "target" and target["call_pending"] and target["pf_in_worker"]
            and result.get("exception") == "BrokenPipeError" and "109" in result["message"]
            and sum(r["event"] == "target" for r in rows) == 1, "原始记录不匹配")
    p.check(db.is_dir() and not db.is_junction() and not db.is_symlink(), "实验库不可用")
    with log.open("a", encoding="utf-8", newline="\n") as p._log:
        p.emit("resume", command="python -I -B experiments/E-04/script.py finish-first",
               prior_worker=target["worker"])
        try:
            p.sample(connect_check, db, 1)
            interrupt(db, 2)
            p.sample(connect_check, db, 2)
            p.cleanup(db)
        except Exception as exc:
            p.emit("halt", **p.error(exc))
            raise


if __name__ == "__main__" and sys.argv[1:] == ["finish-first"]:
    finish_first()
elif __name__ == "__main__":
    with p.run(__file__) as workspace:
        p.sample(connect_check, workspace, 0)
        for trial in (1, 2):
            interrupt(workspace, trial)
            p.sample(connect_check, workspace, trial)
