"""E-13 在专用库中断两次连续潮流和一次算例创建，每次用新进程复核。"""
import json
from pathlib import Path
import sys
from time import perf_counter

import win32api

folder = Path(__file__).resolve().parent
sys.path[:0] = [str(folder), str(folder.parent)]
import model
import network as net
import session as s
from session import call, check, emit

PREFIX = "AIPF_T00_INTERRUPTED_"
LIMIT = 20


def finish(app, project):
    rc = call(project, "Deactivate")
    inactive = call(app, "GetActiveProject") is None
    emit("deactivated", rc=rc, inactive=inactive)
    check(rc == 0 and inactive, "工程未停用")


def create_baseline(app, pf):
    model.startup_messages(app, pf)
    m = net.build(app)
    flow = net.loadflow(m, pf)
    initial = model.snapshot(m)
    call(app, "CommitTransaction")
    finish(app, m.project)
    emit("baseline", model=initial, flow=flow)


def test_cases(m):
    study = call(m.app, "GetProjectFolder", "study", 0)
    check(study is not None and call(m.case, "GetParent") == study, "算例目录不符")
    existing = call(study, "GetContents", "*.IntCase", 0)
    names = sorted(net.name(x) for x in existing if x != m.case)
    check(m.case in existing and names == [PREFIX + str(i).zfill(2) for i in range(1, len(names)+1)]
          and len(names) <= LIMIT, "出现计划外算例")
    emit("additional_cases", names=names, count=len(names))
    return study, names


def interrupt_run(app, pf, trial, baseline, ready):
    model.startup_messages(app, pf)
    m = model.reopen(app, baseline["model"]["paths"]["case"])
    study, names = test_cases(m)
    check(not names, "中断前已有额外算例")
    model.compare(m, pf, f"before-{trial}", baseline)
    method = "Execute" if trial in (1, 2) else "CreateObject"
    emit("interrupt_ready", trial=trial, method=method)
    check(ready.wait(30), "父进程未确认本次工作进程")
    for index in range(1, LIMIT+1):
        if method == "Execute":
            net.solve(m, pf, "lf", f"loop-{trial}-{index}")
            value = net.read_measurements(m.b, "m:u", {"m:u": "p.u."})["m:u"]
            check(abs(value-baseline["flow"]["u_b_pu"]) <= 1e-10, "连续潮流电压变化")
        else:
            net.create(study, "IntCase", PREFIX + str(index).zfill(2))
    raise RuntimeError("未能在限定循环内确认中断")


class Interrupt:
    """先核实本次进程句柄及加载模块，再等本次目标方法的开始通知。"""

    def __init__(self, trial):
        self.trial = trial
        self.ready = s.mp.Event()
        self.method = "Execute" if trial in (1, 2) else "CreateObject"
        self.worker = None

    def arm(self, proc, row):
        check(row["trial"] == self.trial and row["method"] == self.method and row["pid"] == proc.pid
              and self.worker is None and proc.is_alive(), "中断目标不唯一")
        handle = win32api.OpenProcess(0x0410, False, proc.pid)
        try:
            loaded = s.p.modules(handle)
        finally:
            handle.Close()
        matches = {"powerfactory.pyd", "digapi.dll", "digcal.dll"}.issubset(loaded)
        emit("target", worker=proc.pid, trial=self.trial, modules=loaded, pf_in_worker=matches, method=self.method)
        check(matches and proc.is_alive(), "无法核实本次工作进程归属")
        self.worker = proc
        self.ready.set()

    def begin(self, proc, read, method, index):
        if self.worker is None or method != self.method:
            return None
        check(proc is self.worker and proc.is_alive(), "中断目标已变化")
        # 若结束通知已经到达，继续下一轮；只使用父进程持有的本次工作进程句柄。
        if read.poll():
            return None
        sent_ms = s.now_ms()
        sent = perf_counter()
        proc.kill()
        elapsed = perf_counter()-sent
        emit("terminate_sent", worker=proc.pid, trial=self.trial, method=method, call_id=index,
             sent_ms=sent_ms, kill_call_s=elapsed, return_seen_before_request=False)
        return sent


def recover(app, pf, trial, baseline):
    model.startup_messages(app, pf)
    m = model.reopen(app, baseline["model"]["paths"]["case"])
    _, names = test_cases(m)
    check(trial == 3 or not names, "潮流中断后出现额外算例")
    model.compare(m, pf, f"after-{trial}", baseline)
    if trial == 3:
        net.delete(app, m.project)
    else:
        finish(app, m.project)


def main(db):
    log = Path(s.p._log.name)
    s.sample(db, "baseline", create_baseline)
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    baseline, = [r for r in rows if r["event"] == "baseline"]
    for trial in (1, 2, 3):
        interrupt = Interrupt(trial)
        outcome = s.sample(db, f"interrupt-{trial}", interrupt_run, trial, baseline, interrupt.ready,
                           interrupt=interrupt)
        check(outcome["interrupted"] and outcome["exit_code"] == -15, "未确认计划中断")
        s.sample(db, f"recover-{trial}", recover, trial, baseline)
        emit("trial_complete", trial=trial, method=interrupt.method, restarted=True)


if __name__ == "__main__":
    check(len(sys.argv) == 1, "本实验不接受额外参数")
    with s.run(__file__) as workspace:
        main(workspace)
