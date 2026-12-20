"""E-06 独立空库分步试验。每个模式先核对网络，试完删除实验工程。"""
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import network as net
import session as s
from session import call, check, emit


LINE = dict(rline0=0.492, xline0=0.315, cline0=0.0)
SOURCE = dict(x0tx1=1.0, r0tx0=0.1, x0tx1min=1.0, r0tx0min=0.1,
              snssmin=400.0, rntxnmin=0.1, cmax=1.10, cmin=1.00)
RATIOS = {"x0tx1": "X0/X1", "r0tx0": "R0/X0", "x0tx1min": "X0/X1", "r0tx0min": "R0/X0"}
SC_BASE = dict(iopt_mde=1, iec_pub=2016, iopt_cur=0, iopt_shc="3psc", iopt_allbus=2,
               iopt_cdef=0, iopt_tdef=0, Rf=0.0, Xf=0.0, Ta=0.1, Tk=1.0, iopt_peak="C(1)")


def verify_inputs(m, amended):
    source = net.inspect(m.source, " ".join(SOURCE) + " snss rntxn z2tz1 z2tz1min", "source_inputs")
    line = net.inspect(m.typ, "rline xline cline rline0 xline0 cline0 tmax rtemp", "line_inputs")
    for key, ratio in RATIOS.items():
        item = source[key]
        check(item and not item["unit"].strip(), "零序参数缺失或单位不符：" + key)
        desc = item["description"].replace(" ", "").lower()
        limits = ("最小", "min") if key.endswith("min") else ("最大", "max")
        check(ratio.lower() in desc and any(x in desc for x in limits), "未核实阻抗比含义：" + key)
    for key, unit in [("rline0", "Ohm/km"), ("xline0", "Ohm/km"), ("cline0", "uF/km")]:
        check(line[key] and line[key]["unit"] == unit, "线路零序单位不符：" + key)
        check(math.isclose(line[key]["value"], LINE[key] if amended else 0.0, rel_tol=1e-6),
              "线路零序回读不符：" + key)
    check(source["snssmin"]["unit"] == "MVA" and source["snss"]["value"] == 500.0,
          "短路容量或单位不符")
    if amended:
        for key, requested in SOURCE.items():
            check(math.isclose(source[key]["value"], requested, rel_tol=1e-6), "补参回读不符：" + key)
        check(source["snssmin"]["value"] < source["snss"]["value"], "最小短路容量未核实")
    emit("inputs_verified", amended=amended, ratios=RATIOS, min_mva=source["snssmin"]["value"])


def supplement(m):
    net.configure(m.typ, **LINE)
    net.configure(m.source, **SOURCE)
    verify_inputs(m, True)


def prepared(app):
    m = net.build(app)
    verify_inputs(m, False)
    supplement(m)
    return m


def phase_results(m, label):
    results = {}
    for bus in (m.a, m.b):
        data = net.read_measurements(bus, "m:u:A m:u:B m:u:C m:phiu:A m:phiu:B m:phiu:C",
                                     {key + ph: unit for key, unit in (("m:u:", "p.u."), ("m:phiu:", "deg"))
                                      for ph in "ABC"})
        results[net.name(bus)] = data
    emit("unbalanced_results", label=label, buses=results)


def fault_results(m, label, fault, buses=None):
    results = {}
    for bus in (buses or [m.a, m.b]):
        if fault == 0:
            required = {"m:Ikss": "kA"}
            if net.get(m.sc, "iopt_mde") == 1:
                required.update({"m:ip": "kA", "m:Ib": "kA", "m:Ik": "kA", "m:Ith": "kA", "m:Skss": "MVA"})
            row = net.read_measurements(bus, "m:Ikss m:ip m:Ib m:Ik m:Ith m:Skss", required)
            current = row["m:Ikss"]
        else:
            row = net.read_measurements(bus, "m:Ikss:A m:Ikss:B m:Ikss:C m:I0x3 m:phii:A m:phii:B m:phii:C",
                                        {"m:Ikss:" + ph: "kA" for ph in "ABC"})
            phases = [row["m:Ikss:" + ph] for ph in "ABC"]
            current = max(phases)
            if fault == 3:
                earth = net.read_measurements(bus, "m:I0x3", {"m:I0x3": "kA"})
                current = earth["m:I0x3"]
        check(current > 0, "带电母线故障电流为零")
        results[net.name(bus)] = current
    emit("fault_results", label=label, type_id=fault, current_ka=results,
         quantity="3I0" if fault == 3 else "Ikss" if fault == 0 else "max_phase_Ikss")
    return results


def pair(app, pf):
    m = net.build(app)
    verify_inputs(m, False)
    for amended in (False, True):
        label = "specified" if amended else "zero"
        if amended:
            supplement(m)
        net.configure(m.lf, iopt_net=1, iopt_pq=0)
        net.solve(m, pf, "lf", label, zero_control=not amended)
        phase_results(m, label)
        net.configure(m.sc, **dict(SC_BASE, iopt_shc="spgf"))
        fault = call(m.sc, "GetFaultType")
        emit("fault", label=label, type_id=fault, locations=[net.path(m.project, x) for x in (m.a, m.b)])
        check(fault == 1 and net.get(m.sc, "iopt_cur") == 0 and net.get(m.sc, "iopt_allbus") == 2,
              "单相接地最大方式未核实")
        net.solve(m, pf, "sc", label, zero_control=not amended)
        fault_results(m, label, fault)
    net.delete(app, m.project)


def defaults(app, pf):
    m = net.build(app)
    study = call(app, "GetProjectFolder", "study")
    fresh = net.create(study, "IntCase", "AIPF_T00_DEFAULTS")
    check(call(fresh, "Activate") == 0 and call(app, "GetActiveStudyCase") == fresh,
          "新算例未激活")
    emit("default_case", path=net.path(m.project, fresh), separate=fresh != m.case)
    for cls, keys in [("ComLdf", net.LF_KEYS), ("ComShc", net.SC_KEYS)]:
        obj = net.command(app, fresh, cls)
        net.inspect(obj, keys, "defaults")
    check(call(m.case, "Activate") == 0 and call(app, "GetActiveStudyCase") == m.case,
          "原算例恢复失败")
    net.check_grids(app, m.project, m.case, m.grid, call(app, "GetProjectFolder", "netdat"), empty=False)
    net.inspect(m.typ, "rline0 xline0 cline0 tmax rtemp")
    net.inspect(m.source, "snss snssmin cmax cmin rntxn rntxnmin x0tx1 r0tx0 z2tz1")
    net.delete(app, m.project)


def lf_options(app, pf):
    m = prepared(app)
    net.inspect(m.lf, net.LF_KEYS, "before")
    cases = [("iopt_net", [0, 1, 2]), ("iopt_lim", [0, 1]), ("iopt_at", [0, 1]),
             ("iopt_asht", [0, 1]), ("iopt_pq", [0, 1]), ("itrlx", [25, 30]),
             ("ictrlx", [20, 25]), ("errlf", [1.0, 0.5]), ("erreq", [0.1, 0.05])]
    for key, options in cases:
        original = net.get(m.lf, key)
        for candidate in options:
            label = f"{key}={candidate}"
            emit("trial", label=label)
            net.write(m.lf, key, candidate)
            net.solve(m, pf, "lf", label)
            buses = net.inspect(m.b, "m:u m:phiu m:u:A m:u:B m:u:C m:phiu:A m:phiu:B m:phiu:C",
                                "lf_bus")
            branch = net.inspect(m.line, "m:P:bus1 m:Q:bus1 m:I:bus1 m:P:bus1:A m:P:bus1:B m:P:bus1:C "
                                 "m:Q:bus1:A m:I:bus1:A c:Ploss c:loading", "lf_branch")
            emit("trial_result", label=label, readback=net.get(m.lf, key),
                 net=net.get(m.lf, "iopt_net"), phase_u=all(buses["m:u:"+ph] for ph in "ABC"),
                 phase_p=all(branch["m:P:bus1:"+ph] for ph in "ABC"))
        net.write(m.lf, key, original)
    net.inspect(m.lf, net.LF_KEYS, "restored")
    net.delete(app, m.project)


# 故障字符串的候选来自安装随附的工作库，编号由本机 Python Reference 的
# GetFaultType 条目核对。手算表按三相、单相接地、两相、两相接地入地电流排序。
FAULTS = ("3psc", "spgf", "2psc", "2pgf")
REF = {
    "max_a": (26.2432, 26.2432, 22.7273, 26.2432),
    "max_b": (11.7887, 8.3108, 10.2093, 6.3857),
    "min_a": (20.9946, 20.9946, 18.1818, 20.9946),
    "min_b_20": (10.1779, 7.3020, 8.8143, 5.6614),
    "min_b_80": (9.4470, 6.6032, 8.1814, 5.0455),
}


def compare(label, fault, currents, minimum):
    for key in (["min_a", "min_b_20", "min_b_80"] if minimum else ["max_a", "max_b"]):
        ref = REF[key][fault]
        actual = currents["AIPF_A" if key.endswith("_a") else "AIPF_B"]
        deviation = (actual - ref) / ref
        emit("reference", label=label, type_id=fault, reference_row=key, reference_ka=ref,
             actual_ka=actual, delta_ka=actual-ref, relative_pct=100*deviation,
             analyze=abs(deviation) >= 0.01)


def sc_trial(m, pf, label, fault, buses=None):
    kind = call(m.sc, "GetFaultType")
    options = {key: net.get(m.sc, key) for key in (*SC_BASE, "temp", "cfac", "cfac_min", "cfacMax",
                                                    "cfacMin", "cfac_def", "cfac_use", "iopt_peak_full")}
    if options["iopt_cur"] == 1:
        minimum = net.get(m.source, "snssmin")
        check(minimum == 400.0, "最小短路容量未按要求写入")
        emit("minimum_source", snssmin_mva=minimum, rx=net.get(m.source, "rntxnmin"))
    emit("fault", label=label, type_id=kind, options=options,
         locations=[net.path(m.project, x) for x in (buses or [m.a, m.b])],
         selection=net.value(net.get(m.sc, "shcobj")))
    check(kind == fault and options["iopt_shc"] == FAULTS[fault], "故障类型编号或字符串不符")
    net.solve(m, pf, "sc", label)
    return fault_results(m, label, kind, buses)


def currents(app, pf):
    m = prepared(app)
    net.loadflow(m, pf)
    net.configure(m.sc, **SC_BASE)
    maximum = {}
    for series, minimum, user_temp, temp in [
            ("max", 0, 0, None), ("min", 1, 0, None),
            ("min20", 1, 1, 20.0), ("min80", 1, 1, 80.0)]:
        net.configure(m.sc, iopt_cur=minimum, iopt_tdef=user_temp)
        if temp is not None:
            net.write(m.sc, "temp", temp)
        for fault, token in enumerate(FAULTS):
            label = series + "-" + token
            net.write(m.sc, "iopt_shc", token)
            results = sc_trial(m, pf, label, fault)
            if not minimum:
                maximum[fault] = results
            else:
                check_minimum(label, results, maximum[fault])
            compare(label, fault, results, minimum)
    net.delete(app, m.project)


def check_minimum(label, values, maximum):
    ok = values.keys() == maximum.keys() and all(x <= maximum[k] for k, x in values.items())
    emit("min_max_check", label=label, minimum_ka=values, maximum_ka=maximum, consistent=ok)
    check(ok, "最小短路电流大于最大短路电流或母线不一致")


def complete(m, pf):
    # 重新求潮流，在切换短路命令前独立记录故障前的电压。
    net.loadflow(m, pf)
    u = {net.name(bus): net.read_measurements(bus, "m:u m:phiu", {"m:u": "p.u.", "m:phiu": "deg"})
         for bus in (m.a, m.b)}
    un, sn, c = net.get(m.a, "uknom"), net.get(m.source, "snss"), net.get(m.source, "cmax")
    emit("prefault", voltage=u, un_kv=un, snss_mva=sn, source_cmax=c, valid=call(m.app, "IsLdfValid"))
    check(call(m.app, "IsLdfValid") == 1 and un == 11 and sn == 500, "完整法故障前条件不符")
    net.configure(m.sc, iopt_mde=3, iopt_peak_full="C(1)")
    check(net.get(m.sc, "iopt_cur") == 0 and net.get(m.sc, "iopt_allbus") == 2, "完整法方式不符")
    results = sc_trial(m, pf, "complete", 0)
    ia, ib = results["AIPF_A"], results["AIPF_B"]
    check(ib < ia, "完整法母线电流次序矛盾")
    phase_kv = u["AIPF_A"]["m:u"] * un / math.sqrt(3)
    estimates = {"c_Un2_S": c*un**2/sn, "Un2_S": un**2/sn}
    # m:Z1 为附加探针；另由故障前电压和本次 I″k 计算等值，不将负荷支路等同于外网。
    probe = net.inspect(m.a, "m:Z1", "impedance_probe")["m:Z1"]
    if probe is not None:
        check(probe["unit"].strip() == "Ohm" and math.isfinite(probe["value"]) and probe["value"] > 0,
              "正序阻抗测量异常")
    implied = phase_kv / ia
    emit("complete_check", current_ka=results, interval_ka=[23.86, 26.24], within=23.86 <= ia <= 26.24,
         b_less_than_a=ib < ia, implied_ohm=implied, candidates_ohm=estimates,
         expected_ka={k: phase_kv/z for k, z in estimates.items()},
         delta_ka={k: ia-phase_kv/z for k, z in estimates.items()},
         closer=min(estimates, key=lambda k: abs(estimates[k]-implied)))
    return results


def options(app, pf):
    m = prepared(app)
    net.loadflow(m, pf)
    net.configure(m.sc, **SC_BASE)
    standard = sc_trial(m, pf, "standard", 0)
    for key, candidates in [("Ta", [0.05, 0.1]), ("Tk", [0.5, 1.0]),
                            ("Rf", [0.1, 0.0]), ("Xf", [0.1, 0.0]),
                            ("iopt_peak", ["B", "C(012)", "-", "C(1)"])]:
        for request in candidates:
            net.write(m.sc, key, request)
            sc_trial(m, pf, f"{key}={request}", 0)
    net.configure(m.sc, iopt_cdef=1, cfac=1.05)
    sc_trial(m, pf, "c=1.05", 0)
    net.configure(m.sc, cfac=1.10)
    sc_trial(m, pf, "c=1.10", 0)
    net.configure(m.sc, iopt_cur=1, cfac_min=1.0)
    check_minimum("cmin=1.00", sc_trial(m, pf, "cmin=1.00", 0), standard)
    net.configure(m.sc, cfac_min=0.95)
    check_minimum("cmin=0.95", sc_trial(m, pf, "cmin=0.95", 0), standard)
    net.configure(m.sc, iopt_cur=0, iopt_cdef=0, iopt_allbus=1)
    sc_trial(m, pf, "buses-and-junctions", 0)
    net.configure(m.sc, iopt_allbus=0, shcobj=m.b)
    sc_trial(m, pf, "single-b", 0, [m.b])
    selected = net.create(m.case, "SetSelect", "AIPF_T00_BOTH")
    call(selected, "AddRef", [m.a, m.b])
    contents = call(selected, "All")
    emit("selection", selected=net.path(m.project, selected),
         members=[net.path(m.project, obj) for obj in contents])
    check(len(contents) == 2 and m.a in contents and m.b in contents, "故障母线集合回读异常")
    net.write(m.sc, "shcobj", selected)
    sc_trial(m, pf, "multiple-a-b", 0)
    net.configure(m.sc, iopt_allbus=2, shcobj=None)
    sc_trial(m, pf, "all", 0)
    complete(m, pf)
    net.delete(app, m.project)


def invalid(app, pf):
    m = prepared(app)
    net.loadflow(m, pf)
    net.configure(m.sc, **SC_BASE)
    reference = sc_trial(m, pf, "valid-three", 0)
    net.write(m.sc, "iopt_shc", "2psc")
    two = sc_trial(m, pf, "valid-two", 2)
    for key, bad in (("iopt_shc", "AIPF_T00_BAD_FAULT"), ("iopt_mde", 99)):
        # 先从已核实的两相或 IEC 开始，区分保留原值与退回默认值。
        if key == "iopt_mde":
            net.configure(m.sc, iopt_shc="3psc", iopt_mde=1)
            sc_trial(m, pf, "valid-iec", 0)
        window = call(app, "GetOutputWindow")
        call(window, "Clear")
        call(window, "Flush")
        before = net.get(m.sc, key)
        emit("invalid_request", key=key, before=before, requested=bad)
        try:
            after = net.write(m.sc, key, bad, exact=False)
        except Exception as exc:
            emit("invalid_rejected", key=key, readback=net.get(m.sc, key), **s.p.error(exc))
            raise
        call(window, "Flush")
        mode = pf.OutputWindow.MessageType
        warnings = call(window, "GetContent", mode.Warn)
        errors = call(window, "GetContent", mode.Error)
        emit("invalid_write", key=key, readback=after, warning_count=len(warnings),
             categories=[s.warning_category(w) for w in warnings], error_count=len(errors))
        check(not errors and not any(s.RISK.search(w) for w in warnings), "非法写入伴随原生错误或风险")
        emit("invalid_before_solve", key=key, type_id=call(m.sc, "GetFaultType"),
             fault=net.get(m.sc, "iopt_shc"), method=net.get(m.sc, "iopt_mde"),
             allbus=net.get(m.sc, "iopt_allbus"), current=net.get(m.sc, "iopt_cur"))
        net.solve(m, pf, "sc", "invalid-" + key)
        kind = call(m.sc, "GetFaultType")
        emit("invalid_after_solve", key=key, type_id=kind, fault=net.get(m.sc, "iopt_shc"),
             method=net.get(m.sc, "iopt_mde"))
        # 记录当前母线数据，即使无效选项本身仍被原样回读，也不由字符串推定实际计算。
        currents = {}
        for bus in (m.a, m.b):
            required = ({"m:Ikss:" + ph: "kA" for ph in "ABC"} if kind in (1, 2, 3)
                        else {"m:Ikss": "kA"})
            fields = net.read_measurements(bus, "m:Ikss m:Ikss:A m:Ikss:B m:Ikss:C m:I0x3 m:ip m:Skss",
                                           required)
            currents[net.name(bus)] = max(fields[k] for k in required)
        emit("invalid_results", key=key, ka=currents,
             delta_from_three_ka={k: v-reference[k] for k, v in currents.items()},
             delta_from_two_ka={k: v-two[k] for k, v in currents.items()})
        check(all(v > 0 for v in currents.values()), "故障点电流异常")
        net.write(m.sc, key, before)
    net.delete(app, m.project)


if __name__ == "__main__":
    stages = {"defaults": defaults, "pair": pair, "repeat": pair, "modes": lf_options,
              "currents": currents, "options": options, "complete": options, "invalid": invalid}
    if len(sys.argv) != 2 or sys.argv[1] not in stages:
        sys.exit("指定阶段：" + ", ".join(stages))
    stage = sys.argv[1]
    with s.run(__file__, "" if stage == "invalid" else stage) as db:
        s.sample(db, stage, stages[stage])
