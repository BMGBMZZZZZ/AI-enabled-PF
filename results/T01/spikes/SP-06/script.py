"""N02：相同的顺序、求解选项和测量，比较临时隔离与原值恢复。"""
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import call, check, emit, net
from models import project
from neutral import suite
from readback import audit
from study import sequence

ORDER = ("N02-C01", "N02-C03", "N02-C05", "N02-C01")
SCENARIO = "AIPF_SP06_BASE"
KEYS = (("ElmCoup", "on_off"), ("StaSwitch", "on_off"), ("ElmTr2", "outserv"), ("ElmLne", "outserv"))


def capabilities(m):
    status = {cls+"."+key: call(m.app, "IsScenarioAttribute", cls, key) for cls,key in
              (*KEYS, ("ElmLod","scale0"), ("ElmSym","ip_ctrl"), ("TypLne","rtemp"))}
    stage = call(m.app, "GetRecordingStage")
    variants = call(m.app, "GetActiveNetworkVariations")
    emit("isolation_scope", scenario_attributes=status, active_variations=net.value(variants),
         recording_stage=net.value(stage))
    check(not variants and stage is None, "存在非预期变体或记录阶段")
    return all(status[cls+"."+key] == 1 for cls,key in KEYS)


def build(app, pf):
    with project(app, pf, "N02", build=True) as m:
        capabilities(m)
        net.inspect(m.case, "iStudyTime")
        for clock in call(m.case, "GetContents", "*.SetTime", 0):
            net.inspect(clock, "datetime")


@contextmanager
def scenario(m, cid, plan):
    base = m.baseline_scenario
    check(call(m.app, "GetActiveScenario") is None, "已有活动运行方式")
    for k, attr, _ in plan:
        cls = call(m.obj[k], "GetClassName")
        check(call(m.app, "IsScenarioAttribute", cls, attr)==1, "隔离范围未覆盖："+cls+"."+attr)
    rc = call(base, "Activate")
    m.scenario = call(m.app, "GetActiveScenario")
    check(rc==0 and m.scenario==base, "临时方式未激活")
    emit("scenario_active", case_id=cid, name=net.name(base), rc=rc)
    try:
        yield
    finally:
        rc = call(base, "Deactivate", 0)
        m.scenario = call(m.app, "GetActiveScenario")
        emit("scenario_discarded", case_id=cid, rc=rc, active=net.value(m.scenario), save=0)
        check(rc==0 and m.scenario is None, "未丢弃临时改动")


def compare(app, pf):
    with project(app, pf, "N02") as m:
        audit(m)
        supported = capabilities(m)
        check(supported, "运行方式不覆盖修改项，需由网络变体隔离")
        check(not call(m.project, "GetContents", SCENARIO+".IntScenario", 1), "同名基线已存在")
        start = perf_counter()
        base = call(app, "SaveAsScenario", SCENARIO, 0)
        net.verify(base, "IntScenario", SCENARIO)
        check(call(app, "GetActiveScenario") is None and
              call(m.project, "GetContents", SCENARIO+".IntScenario", 1)==[base], "基线归属不符")
        emit("clean_scenario", path=net.path(m.project,base), setup_s=perf_counter()-start)
        m.baseline_scenario = base
        cases = suite()
        rows = [cases[k] for k in ORDER]
        results = {}
        for mode, closure in (("direct",None),("isolated",scenario)):
            start = perf_counter()
            trials = sequence(m, rows, isolation=closure, run=mode)
            elapsed = perf_counter()-start
            emit("repeat", mode=mode, order=ORDER, elapsed_s=elapsed,
                 same={k:trials[0][k]==trials[-1][k] for k in trials[0]})
            check(trials[0]==trials[-1], "首尾结果不相同")
            results[mode] = trials
        emit("isolation_comparison", same=results["direct"] == results["isolated"])
        check(results["direct"]==results["isolated"], "两种隔离路径结果不同")
        audit(m)


if __name__ == "__main__":
    lab.stage(__file__, {"build": build, "run": compare})
