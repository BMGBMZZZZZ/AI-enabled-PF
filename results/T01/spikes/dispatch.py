"""临时工况计划：只取工况输入，登记旧值，切换后和恢复后分别全读。"""
from contextlib import contextmanager
from time import perf_counter

from lab import call, check, emit, net
from n01 import same, write
import neutral


def snapshot(m, label):
    result = {}
    for section in neutral.SECTIONS[1:]:
        for row in m.data[section]:
            name = row["name"]
            keys = ["on_off"] if section == "switches" else ["outserv"]
            if section == "loads":
                keys += ["scale0", "plini", "qlini"]
            if section in ("sync_gens", "converters"):
                keys += ["ip_ctrl", "bustp", "av_mode", "pgini", "qgini", "usetp", "phiini"]
            if section == "ext_grids":
                keys += ["bustp", "usetp", "phiini"]
            if section in ("trafos", "trafos3w"):
                keys += ["nntap" if section == "trafos" else "n3tap_h", "ntrcn"]
            result[name] = {k: net.get(m.obj[name], k) for k in keys}
    for name in m.data["line_types"]:
        result[name] = {k: net.get(m.typ[name], k) for k in ("rtemp", "alpha")}
    for name in m.controls:
        result[name] = {k: net.get(m.obj[name], k) for k in ("outserv", "usetp")}
    emit("state", label=label, network=m.data["id"], scenario=net.value(call(m.app, "GetActiveScenario")),
         values=result)
    return result


def changes(m, case, before):
    off, switched = neutral.state(m.data, case)
    ref = case["reference_source"]
    plan = []
    for name, attrs in before.items():
        if "outserv" in attrs and name not in m.controls:
            check(attrs["outserv"] == 0, "非初始停运状态："+name)
        if "scale0" in attrs:
            check(attrs["scale0"] == 1., "初始缩放状态异常")
        if "ip_ctrl" in attrs:
            x, = [r for r in m.data["sync_gens"]+m.data["converters"] if r["name"] == name]
            check(attrs["ip_ctrl"] == int(x.get("reference", False)), "初始参考源错误")
    for x in m.data["switches"]:
        name = x["name"]
        check(before[name]["on_off"] == int(x["closed"]), "初始开关状态异常")
        if x["closed"] != switched[name]:
            plan.append((name, "on_off", int(switched[name])))
    plan += [(k, "outserv", 1) for k in sorted(off)]
    for x in m.data["loads"]:
        if float(case["load_scale"]) != 1:
            plan.append((x["name"], "scale0", float(case["load_scale"])))
    for section in ("sync_gens", "converters"):
        for x in m.data[section]:
            name = x["name"]
            if name == ref and not before[name]["ip_ctrl"]:
                if before[name]["bustp"] != "PV":
                    plan.append((name, "bustp", "PV"))
                plan.append((name, "ip_ctrl", 1))
            if x.get("reference") and name != ref:
                raise ValueError("基线离网参考未指定或发生未登记切换")
            if name != ref and x["p_mw"] is not None and float(case["gen_scale"]) != 1:
                plan.append((name, "pgini", x["p_mw"]*float(case["gen_scale"])))
    for name, station in m.controls.items():
        active = any(len(set(g["synchronous"]) & set(station["machines"])) >= 2
                     for g in neutral.islands(m.data, case))
        if before[name]["outserv"] != int(not active):
            plan.append((name, "outserv", int(not active)))
    return plan


def validate(m, case, before, plan):
    cid = case["case_id"]
    current = snapshot(m, cid+"-applied")
    expected = {k: dict(v) for k,v in before.items()}
    for name, attr, v in plan:
        expected[name][attr] = v
        if attr == "ip_ctrl" and v == 1:
            expected[name].update(bustp="SL", av_mode="constv")
    diff = [(n,k,v,current[n][k]) for n,attrs in expected.items()
            for k,v in attrs.items() if not same(current[n][k], v)]
    groups = neutral.islands(m.data, case)
    for group in groups:
        refs = [n for n in group["synchronous"]+group["converters"]+group["external"]
                if current[n]["bustp"] == "SL"]
        check(sorted(refs) == sorted(group["reference"]), "参考源与工况不符")
    emit("topology", case_id=cid, groups=groups, differences=diff)
    check(not diff, "工况值联动变化")
    if any(len(g["reference"]) != 1 for g in groups):
        raise ValueError("带电工况电气岛缺少唯一参考源")
    return groups


@contextmanager
def apply(m, case, isolation=None):
    """逐项恢复采用逆序；隔离试验由上下文关闭时统一撤销。两种方式同样校验初末值。"""
    cid, t0 = case["case_id"], perf_counter()
    before = snapshot(m, cid+"-initial")
    plan = changes(m, case, before)
    emit("changes", case_id=cid, plan=plan, mode="isolated" if isolation else "direct")
    undo = []
    ctx = isolation(m, cid, plan) if isolation else None
    if ctx:
        ctx.__enter__()
    try:
        for name, k, v in plan:
            undo.append((name, k, before[name][k]))
            write(m.obj[name], k, v)
        groups = validate(m, case, before, plan)
        t1 = perf_counter()
        yield groups
    finally:
        t2 = perf_counter()
        if ctx:
            ctx.__exit__(None, None, None)
        else:
            for name, k, v in reversed(undo):
                write(m.obj[name], k, v)
        restored = snapshot(m, cid+"-restored")
        delta = [(n,k) for n,attrs in before.items() for k,v in attrs.items() if restored[n][k] != v]
        emit("restored_state", case_id=cid, changed=len(undo), differences=delta,
             verified=not delta, seconds=perf_counter()-t2)
        check(not delta, "恢复状态不一致")
    emit("timing", case_id=cid, mode="isolated" if isolation else "direct",
         setup_s=t1-t0, calculation_and_readout_s=t2-t1, teardown_s=perf_counter()-t2,
         total_s=perf_counter()-t0)
