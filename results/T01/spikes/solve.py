"""N01 两类计算的设置恢复和本次求解门禁。"""
from contextlib import contextmanager
import time

import lab
from lab import call, check, emit, net
from n01 import same, configure, ports, spec

LF = dict(iopt_net=0, iopt_lim=0, iopt_at=0, iopt_asht=0, iopt_pq=0)


def verify_options(command, expected, label):
    current = {k: net.get(command, k) for k in expected}
    differences = [k for k, v in expected.items() if not same(current[k], v)]
    emit("options", label=label, command=net.value(command),
         current={k: net.value(v) for k, v in current.items()}, differences=differences)
    check(not differences, "计算选项联动变化：" + ",".join(differences))


@contextmanager
def temporary(obj, keys):
    saved = {k: net.get(obj, k) for k in keys}
    emit("saved", obj=net.value(obj), values={k: net.value(v) for k, v in saved.items()})
    try:
        yield
    finally:
        configure(obj, **saved)
        verify_options(obj, saved, "restored")
        emit("restore", obj=net.value(obj), verified=True)


def execute(m, pf, kind, label, expected):
    cmd, validity = (m.lf, "IsLdfValid") if kind == "lf" else (m.sc, "IsShcValid")
    verify_options(cmd, expected, label)
    check(call(m.app, "GetActiveProject") == m.project and call(m.app, "GetActiveStudyCase") == m.case
          and call(m.app, "GetActiveScenario") is None, "上下文发生变化")
    call(m.app, "ResetCalculation")
    before = call(m.app, validity)
    check(before == 0, "旧结果未失效")
    lab.window(m.app, pf, label+"-before", clear=True)
    start = time.perf_counter()
    rc = call(cmd, "Execute")
    elapsed = time.perf_counter()-start
    valid = call(m.app, validity)
    emit("solve", label=label, kind=kind, rc=rc, valid=valid, before=before, seconds=elapsed)
    lab.window(m.app, pf, label, clear=True)
    check(rc == 0 and valid == 1, "本次计算无效")


def loadflow(m, pf, cid):
    configure(m.lf, **LF)
    execute(m, pf, "lf", cid+"-lf", LF)
    buses = []
    for x in spec["buses"]:
        obj = m.obj[x["name"]]
        energized = call(obj, "IsEnergized")
        emit("energized", case_id=cid, bus=x["name"], status=energized)
        check(energized in (0, 1), "母线带电状态不明")
        if not energized:
            emit("dead_bus", case_id=cid, bus=x["name"])
            continue
        values = net.read_measurements(obj, "m:u m:phiu", {"m:u": "p.u.", "m:phiu": "deg"})
        un = net.get(obj, "uknom")
        row = dict(case_id=cid, bus=x["name"], un_kv=un, u_pu=values["m:u"], u_kv=values["m:u"]*un,
                   angle_deg=values["m:phiu"], island="")
        emit("lf_bus", row=row)
        buses.append(row)
    return buses


def branches(m, cid, alive):
    for section in ("lines", "trafos"):
        (a, first), (b, last) = ports[section].items()
        required = {f"m:{key}:{port}": unit for port in (first, last)
                    for key, unit in (("P", "MW"), ("Q", "Mvar"), ("I", "kA"))}
        required["c:loading"] = "%"
        for x in spec[section]:
            obj = m.obj[x["name"]]
            if net.get(obj, "outserv") or not {x[a], x[b]} <= alive:
                emit("dead_branch", case_id=cid, element=x["name"], outserv=net.get(obj, "outserv"))
                continue
            v = net.read_measurements(obj, " ".join(required)+" c:Ploss", required)
            i = v["m:I:"+first]
            if section == "lines":
                i = max(i, v["m:I:"+last])
            row = dict(case_id=cid, element=x["name"], from_bus=x[a], to_bus=x[b],
                       p_from_mw=v["m:P:"+first], q_from_mvar=v["m:Q:"+first],
                       p_to_mw=v["m:P:"+last], q_to_mvar=v["m:Q:"+last], i_ka=i,
                       loading_pct=v["c:loading"], loss_mw=v["m:P:"+first]+v["m:P:"+last],
                       third_bus="", p_third_mw="", q_third_mvar="")
            row["class"] = "line" if section == "lines" else "transformer"
            emit("lf_branch", row=row, pf_class=call(obj, "GetClassName"))
