"""T01 跨网潮流和短路：前后有效标志、当次原生消息、单位和独立拓扑核对。"""
from collections import Counter
from contextlib import ExitStack, contextmanager
from time import perf_counter
import math
import re

import lab
import neutral
from dispatch import apply
from lab import call, check, emit, net, s
from models import PORTS
from n01 import configure, same, write
from solve import LF, temporary, verify_options

IEC = dict(iopt_mde=1, iec_pub=2016, iopt_cur=0, iopt_shc="3psc", iopt_allbus=0, shcobj=None,
           iopt_mot=0, iMotor4Min=0, iopt_cdef=0, i_lvtol=10, iopt_tdef=0,
           Rf=0., Xf=0., iopt_peak="C(1)", Ta=0.1, Tk=1.)
FULL = dict(iopt_mde=3, ildfinit=1, iopt_shc="3psc", iopt_allbus=0, shcobj=None,
            Rf=0., Xf=0., iopt_peak_full="C(1)", Ta=0.1, Tk=1.)
FAULT = {"3ph": ("3psc", 0), "1ph_g": ("spgf", 1), "2ph": ("2psc", 2)}
CHANNELS = dict(ikss_ka="Ikss", ip_ka="ip", ib_ka="Ib", ik_ka="Ik", ith_ka="Ith", skss_mva="Skss")
UNITS = dict(P="MW", Q="Mvar", I="kA", Ikss="kA", ip="kA", Ib="kA", Ik="kA", Ith="kA",
             Skss="MVA", u="p.u.", phiu="deg", upref="p.u.", urpref="p.u.", uipref="p.u.",
             phiupref="deg", R="Ohm", X="Ohm", loading="%", Ploss="MW")


def classify(text):
    if lab.zero_substitution(text):
        return "零序替代"
    base = s.warning_category(text)
    if base != "未分类":
        return base
    for label, regex in [
        ("有功超过上限", r"超出有功功率最大值|Pmax\s*=|maximum active power.*exceed"),
        ("未收敛", r"未收敛|不收敛|没有收敛|未能收敛|not converg|no convergence|diverg"),
        ("迭代次数", r"迭代|iterat"), ("同点控制", r"控制状态|control status"),
        ("馈入或电源", r"馈入|电源|infeed|feed.in|source|generator"),
        ("失电或开路", r"失电|孤立|供电|断开|开路|未连接|disconnected|isolated|unsupplied|de-energ"),
        ("额定值", r"额定|nominal|rated"), ("电压控制", r"电压|volt"),
        ("阻抗", r"阻抗|impedance"), ("短路", r"短路|short.circuit"), ("潮流", r"潮流|load flow"),
    ]:
        if re.search(regex, text, re.I):
            return label
    return base


def execute(m, kind, label, expected, *, observe_failure=False):
    cmd, validity = (m.lf, "IsLdfValid") if kind == "lf" else (m.sc, "IsShcValid")
    check(call(m.app, "GetActiveProject") == m.project and call(m.app, "GetActiveStudyCase") == m.case
          and call(m.app, "GetActiveScenario") == m.scenario and call(m.grid, "IsCalcRelevant"),
          "上下文发生变化")
    verify_options(cmd, expected, label)
    call(m.app, "ResetCalculation")
    before = call(m.app, validity)
    check(before == 0, "旧结果未失效")
    lab.window(m.app, m.pf, label+"-before", clear=True)
    window = call(m.app, "GetOutputWindow")
    mode = m.pf.OutputWindow.MessageType
    # 仅取诊断，不在此处读取任何电气量。即使原生日志出现 ERROR 也留存返回值与消息分类。
    trial = {}
    start = perf_counter()
    rc = s._timed(cmd, "Execute", trial=trial)
    elapsed = perf_counter()-start
    valid = s._timed(m.app, validity)
    s._timed(window, "Flush")
    warnings = s._timed(window, "GetContent", mode.Warn)
    errors = s._timed(window, "GetContent", mode.Error)
    messages = s._timed(window, "GetContent")
    categories = Counter(classify(x) for x in warnings+errors)
    zero = any(lab.zero_substitution(x) for x in warnings+errors)
    risks = sum(bool(s.RISK.search(x)) for x in warnings+errors)
    iterations = []
    for text in messages:
        if re.search(r"迭代|iterat|收敛|converg|残差|residual", text, re.I):
            iterations.append(dict(convergence=bool(re.search("收敛|converg", text, re.I)),
                                   numbers=re.findall(r"(?<![\w\\])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", text)[:8]))
    ok = rc == 0 and valid == 1 and not (errors or zero or risks or categories["未收敛"] or "failure" in trial)
    emit("solve", label=label, kind=kind, before=before, rc=rc, valid=valid, seconds=elapsed, trial=trial,
         accepted=ok, observation=observe_failure, iterations=iterations)
    emit("window", label=label, messages=len(messages), warnings=len(warnings), errors=len(errors),
         categories=categories, zero_substitution=zero, risks=risks)
    for text in warnings:
        if classify(text)=="有功超过上限":
            emit("active_limit_warning", label=label, category=classify(text),
                 sources=[x["name"] for x in m.data["sync_gens"] if x["name"] in text],
                 quantities_mw=[float(v) for v in re.findall(r"([-+]?\d+(?:\.\d+)?)\s*MW\b",text,re.I)])
    s._guard()
    check(not zero and not risks and "failure" not in trial, "原生错误或零序替代")
    if not ok:
        check(observe_failure and kind == "lf" and (rc != 0 or valid != 1), "当次计算未通过准入："+label)
    call(window, "Clear")
    call(window, "Flush")
    check(not call(window, "GetContent", mode.Warn) and not call(window, "GetContent", mode.Error),
          "消息未清空")
    return ok


def read(m, name, required, optional=()):
    """同一进程同一对象的变量说明和单位首读核实，随后只复用元数据，不复用值。"""
    obj = m.obj[name]
    fields = {}
    for attr in (*required, *optional):
        key = name, attr
        var = attr.split(":")[1]
        if key not in m.meta:
            if not call(obj, "HasAttribute", attr):
                check(attr in optional, "必需通道缺失："+name+"."+attr)
                continue
            desc = call(obj, "GetAttributeDescription", attr)
            unit = call(obj, "GetAttributeUnit", attr).strip()
            check(unit == UNITS[var] or (unit == "Ω" and UNITS[var] == "Ohm"), "单位异常："+name+"."+attr)
            m.meta[key] = dict(description=desc, unit=unit)
        elif attr in optional and not call(obj, "HasAttribute", attr):
            continue
        value = net.get(obj, attr)
        check(isinstance(value, (int,float)) and math.isfinite(value), "非有限量："+name+"."+attr)
        if var in {"I", "u", "upref", "loading", *CHANNELS.values()}:
            check(value >= 0, "负幅值："+name+"."+attr)
        fields[attr] = dict(**m.meta[key], value=value)
    emit("measurement", obj=m.identities[name], fields=fields)
    return {k:v["value"] for k,v in fields.items()}


@contextmanager
def commands(m, *, complete=False, short=True):
    m.meta = {}
    m.identities = {k: [m.paths[k].rsplit(".",1)[1], k] for k in m.obj}
    with ExitStack() as saved:
        saved.enter_context(temporary(m.lf, LF))
        if short:
            saved.enter_context(temporary(m.sc, {**IEC, **(FULL if complete else {})}))
        configure(m.lf, **LF)
        yield


def lf_results(m, cid, groups):
    buses, branches = [], []
    assignment = {}
    for x in m.data["buses"]:
        name = x["name"]
        obj = m.obj[name]
        energized = call(obj, "IsEnergized")
        check(energized in (0,1), "母线带电状态不明")
        if not energized:
            emit("dead_bus", case_id=cid, bus=name)
            continue
        if name not in m.island_meta:
            check(call(obj, "HasAttribute", "b:ipat"), "母线缺少电气岛变量")
            m.island_meta[name] = dict(description=call(obj, "GetAttributeDescription", "b:ipat"),
                                       unit=call(obj, "GetAttributeUnit", "b:ipat"))
        island = net.get(obj, "b:ipat")
        region = call(obj, "GetRegion")
        emit("island", case_id=cid, bus=name, key="b:ipat", value=island, region=region,
             energized=energized, **m.island_meta[name])
        check(isinstance(island, (float,int)) and math.isfinite(island) and int(island)==island,
              "电气岛编号异常")
        assignment.setdefault(int(island), []).append(name)
        v = read(m, name, ["m:u", "m:phiu"])
        un = net.get(obj, "uknom")
        row = dict(case_id=cid, bus=name, un_kv=un, u_pu=v["m:u"], u_kv=v["m:u"]*un,
                   angle_deg=v["m:phiu"], island=int(island))
        emit("lf_bus", row=row)
        buses.append(row)
    components = sorted(sorted(v) for v in assignment.values())
    expected = sorted(g["buses"] for g in groups if g["reference"])
    emit("partition", case_id=cid, observed=components, expected=expected, matches=components == expected)
    check(components == expected, "PF 电气岛与独立拓扑不一致")
    alive = {r["bus"] for r in buses}
    for section, cls in (("lines","line"), ("trafos","transformer"), ("trafos3w","transformer3w")):
        ports = list(PORTS[section].values())
        first, last = ports[:2]
        required = [f"m:{k}:{p}" for p in ports for k in ("P", "Q", "I")]+["c:loading"]
        for x in m.data[section]:
            name = x["name"]
            obj = m.obj[name]
            ends = [x[k] for k in PORTS[section]]
            if net.get(obj, "outserv") or not set(ends) <= alive:
                emit("dead_branch", case_id=cid, element=name, outserv=net.get(obj,"outserv"))
                continue
            v = read(m, name, required, ["c:Ploss"])
            i = max(v["m:I:"+p] for p in ports) if cls == "line" else v["m:I:"+first]
            row = dict(case_id=cid, element=name, from_bus=ends[0], to_bus=ends[1],
                       p_from_mw=v["m:P:"+first], q_from_mvar=v["m:Q:"+first],
                       p_to_mw=v["m:P:"+last], q_to_mvar=v["m:Q:"+last],
                       i_ka=i, loading_pct=v["c:loading"], loss_mw=sum(v["m:P:"+p] for p in ports),
                       third_bus="", p_third_mw="", q_third_mvar="")
            row["class"] = cls
            if len(ports)==3:
                row.update(third_bus=ends[2], p_third_mw=v["m:P:"+ports[2]], q_third_mvar=v["m:Q:"+ports[2]])
            emit("lf_branch", row=row, pf_class=m.identities[name][0], ports=ports)
            branches.append(row)
    sources = {}
    for group in groups:
        for name in group["synchronous"] + group["converters"] + group["external"]:
            v = read(m, name, ["m:P:bus1","m:Q:bus1","m:I:bus1"])
            sources[name] = dict(reference=name in group["reference"], p_mw=v["m:P:bus1"],
                                 q_mvar=v["m:Q:bus1"], i_ka=v["m:I:bus1"])
    emit("sources_lf", case_id=cid, values=sources)
    return dict(lf_bus=buses, lf_branch=branches, sources=sources)


def short_values(m, loc, ft, *, no_infeed, pure):
    suffix, notes = "", ["Ta 默认 0.1 s；Ib 仅记录"]
    if ft == "3ph":
        data = {}
    else:
        data = read(m, loc, ["m:Ikss:"+p for p in "ABC"])
        suffix = ":"+max("ABC", key=lambda p: data["m:Ikss:"+p])
        notes.append("最大相"+suffix[1])
    names = {k:"m:"+v+suffix for k,v in CHANNELS.items()}
    required = [] if suffix or no_infeed else [names["ikss_ka"]]
    optional = [k for k in names.values() if k not in data and k not in required]
    if not suffix and not pure:
        optional += ["m:R", "m:X"]
    data.update(read(m, loc, required, optional))
    record = {k:data.get(attr, "") for k,attr in names.items()}
    missing = [v for v in names.values() if v not in data]
    if missing:
        notes.append("PF 无通道："+" ".join(missing))
    if no_infeed:
        notes.append("纯变流器岛 IEC 最小无可用馈入；禁止用于灵敏度")
    if pure:
        notes.append("C 级，限流上限检查；不用于正式结论")
    check(no_infeed or record["ikss_ka"] != "", "缺少带电点短路电流")
    return record, data, notes


def short_one(m, case, lf, loc, ft, group, *, complete=False):
    cid = case["case_id"]
    method = "complete" if complete else case["sc_method"]
    minimum = not complete and case["sc_minmax"] == "min"
    pure = group["converter_only"]
    no_infeed = minimum and pure
    code, fault_id = FAULT[ft]
    label = "|".join((cid,loc,ft,method))
    opt = dict(FULL) if complete else dict(IEC, iopt_cur=int(minimum))
    bus = m.obj[loc]
    opt.update(iopt_shc=code, shcobj=bus)
    if net.get(m.sc, "iopt_shc") != code:
        write(m.sc, "iopt_shc", code)
    write(m.sc, "shcobj", bus)
    check(call(m.sc, "GetFaultType") == fault_id, "故障类型不符")
    emit("fault", label=label, fault_id=fault_id, path=net.path(m.project, bus),
         pure=pure, no_infeed_expected=no_infeed, reference=group["reference"])
    if complete:
        verify_options(m.lf, LF, label+"-initialization")
    execute(m, "sc", label, opt)
    values, data, notes = short_values(m, loc, ft, no_infeed=no_infeed, pure=pure)
    ikss = values["ikss_ka"]
    check(no_infeed or pure or ikss > 0, "带电常规电源岛短路电流为零")
    if complete:
        before, = [r for r in lf["lf_bus"] if r["bus"] == loc]
        v = read(m, loc, ["m:upref", "m:phiupref"], ["m:urpref", "m:uipref"])
        delta_u = v["m:upref"]-before["u_pu"]
        delta_a = math.remainder(v["m:phiupref"]-before["angle_deg"], 360.)
        same_start = abs(delta_u) <= .001 and abs(delta_a) <= .05
        emit("prefault", label=label, bus=loc, lf_u=before["u_pu"], lf_deg=before["angle_deg"],
             values=v, delta_pu=delta_u, delta_deg=delta_a, matches=same_start)
        if not same_start:
            notes.append("初始状态与单算潮流不一致")
    else:
        key = (case["outage"],case["switch_overrides"],case["reference_source"],case["load_scale"],
               case["gen_scale"],loc,ft)
        if minimum and ikss != "":
            check(key in m.maxima, "缺少同运行状态最大值")
            emit("minmax", label=label, maximum=m.maxima[key], minimum=ikss)
            check(ikss <= m.maxima[key], "最小短路电流大于同点最大值")
        elif not minimum:
            m.maxima[key] = ikss
    contributions = {}
    if ft == "3ph":
        for name in group["synchronous"]+group["converters"]+[x["name"] for x in m.data["motors"]
                                                               if x["bus"] in group["buses"]]:
            contributions[name] = read(m, name, [], ["m:Ikss:bus1"]).get("m:Ikss:bus1")
    emit("sc_observation", label=label, fault=data, source_ka=contributions,
         no_infeed=no_infeed, sensitivity_usable=False if no_infeed or pure or complete else None)
    # 资格单列；不改变 PF 实测量、上限或最小值。
    record = dict(case_id=cid, location=loc, fault_type=ft, method=method,
                  minmax="" if complete else case["sc_minmax"], **values,
                  purpose="运行点短路" if complete else "保护灵敏度" if minimum else "设备选型",
                  confidence="C" if pure or (complete and not same_start) else "B", note="；".join(notes))
    emit("complete_results" if complete else "sc_results", row=record)
    return record


def calculate(m, case, groups, *, complete=False, lf_only=False, run="core"):
    cid = case["case_id"]
    plan = [] if lf_only else neutral.faults(m.data, case)
    check(not complete or all(ft == "3ph" for _,ft in plan), "完整法观察范围仅三相")
    emit("plan", case=case, keys=plan, complete=complete, run=run)
    execute(m, "lf", cid+"-lf", LF)
    result = lf_results(m, cid, groups)
    results = []
    result["sc_results"] = results
    if any(g["missing_limit"] for g in groups if any(loc in g["buses"] for loc,_ in plan)):
        emit("rejected", case_id=cid, reason="E_GATE_MISSING_CONVERTER_DATA", keys=plan, short_calls=0)
        return result
    if plan:
        if not complete and case["sc_minmax"] == "min":
            for name, row in m.data["line_types"].items():
                t = net.inspect(m.typ[name], "alpha rtemp tmax rline", "thermal_inputs")
                check(same(t["rtemp"]["value"], float(row["end_temp_c"])), "末温不符")
        options = FULL if complete else dict(IEC, iopt_cur=int(case["sc_minmax"]=="min"))
        configure(m.sc, **{k:v for k,v in options.items() if k != "shcobj"})
        net.inspect(m.sc, "ildfinit iopt_tap iIgnLoad iIgnShnt iIgnLneCap iIgnTrfMag maxiter curerr",
                    "command_context")
        for loc, ft in plan:
            group, = [g for g in groups if loc in g["buses"]]
            check(loc in {r["bus"] for r in result["lf_bus"]}, "故障点不带电")
            if ft == "1ph_g":
                check(not (group["converters"] or group["synchronous"] or m.data["trafos3w"]),
                      "未给出零序参数的发电单元或三绕组在线，不做接地故障")
            results.append(short_one(m, case, result, loc, ft, group, complete=complete))
    check(len(plan) == len(results), "工况覆盖不全")
    emit("coverage", case_id=cid, run=run, complete=complete, planned=len(plan), completed=len(results),
         failed=0, unevaluated=0, buses=len(result["lf_bus"]), branches=len(result["lf_branch"]))
    return result


def sequence(m, cases, *, complete=False, isolation=None, run="core"):
    result = []
    with commands(m, complete=complete):
        for case in cases:
            with apply(m, case, isolation) as groups:
                result.append(calculate(m, case, groups, complete=complete, run=run))
    return result
