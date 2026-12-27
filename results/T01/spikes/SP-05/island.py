"""按 N05 中立输入离线求解，比较两种等值电路、相量恒等式和完整法记录。"""
import cmath
from collections import defaultdict
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, dump
from neutral import inputs, network, require, suite
from records import read, unique, write

OUT = ROOT/"ft/FT-T01-005/output"
SQ3 = math.sqrt(3.)


def polar(value, degrees):
    return cmath.rect(value, math.radians(degrees))


def degrees(z):
    return math.degrees(cmath.phase(z))


def circuit(d, case):
    """三相平衡，逐相 kV、kA，功率为三相 MVA。两条单段辐射线路以 π 型表示。"""
    require(not any(case[k] for k in ("outage", "switch_overrides")) and
            float(case["load_scale"]) == float(case["gen_scale"]) == 1, "运行方式改变")
    require(not any(d[k] for k in ("ext_grids", "sync_gens", "motors", "shunts", "switches",
                                   "trafos", "trafos3w")), "不属于本次三母线纯变流器等值")
    un, = {b["un_kv"] for b in d["buses"]}
    buses = [b["name"] for b in d["buses"]]
    gens = {x["name"]: x for x in d["converters"]}
    slack = case["reference_source"]
    hub = gens[slack]["bus"]
    require(len(buses) == len(gens) == 3 and len(d["lines"]) == 2 and
            {x["frm"] for x in d["lines"]} == {hub} and
            {x["to"] for x in d["lines"]} == set(buses)-{hub}, "接线不符")
    load = {b: 0j for b in buses}
    for x in d["loads"]:
        load[x["bus"]] += complex(x["p_mw"], x["q_mvar"])
    supply = {k: complex(x["p_mw"], x["q_mvar"]) for k, x in gens.items() if k != slack}
    demand = load.copy()
    for k, s in supply.items():
        demand[gens[k]["bus"]] -= s
    base = un/SQ3
    v = {hub: complex(gens[slack]["u_set_pu"]*base)}
    i_slack = (demand[hub]/(3*v[hub])).conjugate()
    y = defaultdict(complex)
    for line in d["lines"]:
        b = line["to"]
        t = d["line_types"][line["type"]]
        z = line["km"]*complex(t["r1"], t["x1"])
        half = 1j*math.pi*d["f_hz"]*t["c1_nf"]*1e-9*line["km"]
        y[hub, hub] += 1/z+half
        y[b, b] += 1/z+half
        y[hub, b] = y[b, hub] = -1/z
        w = v[hub]
        for _ in range(30):
            old = w
            w = (v[hub]-z*(demand[b]/(3*old)).conjugate())/(1+z*half)
            if abs(w-old) < 1e-14:
                break
        else:
            raise ValueError("末端潮流没有收敛："+b)
        v[b] = w
        i_slack += (v[hub]-w)/z+v[hub]*half
    supply[slack] = 3*v[hub]*i_slack.conjugate()
    # 负荷正导纳、发电负导纳。仅在潮流工作点取相同的 P、Q。
    for b in buses:
        y[b, b] += load[b].conjugate()/(3*abs(v[b])**2)
    yg, command = {}, {}
    for k, x in gens.items():
        b = x["bus"]
        yg[k] = supply[k].conjugate()/(3*abs(v[b])**2)
        y[b, b] -= yg[k]
        # 饱和一侧，以各自潮流电压角的相反数作为相对角假设；任一公共旋转不改变幅值。
        limit = x["k_limit"]*x["sn_mva"]/(SQ3*un)
        command[k] = cmath.rect(limit, -cmath.phase(v[b]))
    require(all(y[b, k] == y[k, b] for b in buses for k in buses), "含非互易支路")
    lf_error = max(abs(sum(y[b, k]*v[k] for k in buses)) for b in buses)
    require(lf_error < 1e-12, "潮流等值节点电流不平衡")
    return buses, gens, hub, base, v, supply, y, yg, command, lf_error


def short(data, fault, include_admittance):
    buses, gens, _, _, _, _, y, yg, command, _ = data
    matrix = y.copy()
    j = defaultdict(complex)
    for name, x in gens.items():
        b = x["bus"]
        j[b] += command[name]
        if not include_admittance:
            matrix[b, b] += yg[name]
    # 令故障点电压为零，消去该点后只剩二阶线性方程。
    a, b = [k for k in buses if k != fault]
    det = matrix[a, a]*matrix[b, b]-matrix[a, b]*matrix[b, a]
    require(abs(det) > 1e-12, "故障后导纳矩阵不可逆")
    w = {fault: 0j, a: (j[a]*matrix[b, b]-matrix[a, b]*j[b])/det,
         b: (matrix[a, a]*j[b]-j[a]*matrix[b, a])/det}
    residual = {i: j[i]-sum(matrix[i, k]*w[k] for k in buses) for i in buses}
    require(max(abs(residual[k]) for k in (a, b)) < 1e-12, "非故障节点电流不平衡")
    terms = {n: command[n]+(yg[n]*w[x["bus"]] if include_admittance else 0j)
             for n, x in gens.items()}
    return w, terms, residual[fault]


def weighted_current(data, fault):
    """对称导纳 Y，潮流电压 V 满足 YV=0。用 V 的转置左乘短路方程，独立消去残压。"""
    _, gens, _, _, v, _, _, _, command, _ = data
    return sum(abs(v[gens[n]["bus"]])*abs(j) for n, j in command.items())/v[fault]


def run():
    inputs()
    d, case = network("N05"), suite()["N05-C01"]
    data = circuit(d, case)
    buses, gens, hub, base, v, supply, _, yg, command, lf_error = data
    with_y = {f: short(data, f, True) for f in buses}
    without_y = {f: short(data, f, False) for f in buses}
    weighted = {f: weighted_current(data, f) for f in buses}
    require(all(abs(with_y[f][2]-weighted[f]) < 1e-12 for f in buses), "加权电流恒等式不成立")
    # 以下才读现场通道。核对同点、同工况的三次重测。
    rows = read(5, "injection")
    full = read(5, "full")
    initial, = [r for r in rows if r["event"] == "sources_lf"]
    context, = [r for r in rows if r["event"] == "command_context"]
    settings = {k: x["value"] for k, x in context["fields"].items()}
    require(settings["ildfinit"] == 1 and not any(settings[k] for k in
            ("iiterMethod", "iIgnLoad", "iIgnShnt", "iIgnLneCap")), "完整法选项不同")
    lf = {r["row"]["bus"]: r["row"] for r in rows if r["event"] == "lf_bus"}
    require(len(lf) == 3 and initial["case_id"] == case["case_id"], "潮流运行点不同")
    probes = unique((r for r in rows if r["event"] == "bus_probe"), "fault bus")
    valid = unique((r for r in rows if r["event"] == "simultaneous_validity"), "fault")
    require(set(valid) == {(b,) for b in buses} and
            all((r["lf"], r["sc"]) == (0, 1) for r in valid.values()), "潮流及短路有效标志不符")
    observations = unique((r for r in rows if r["event"] == "sc_observation"), "label")
    originals = unique((r for r in full if r["event"] == "sc_observation"), "label")
    locations = {}
    for i, r in enumerate(rows):
        if r["event"] == "converter_probe":
            point = rows[i+1]
            key = (point["fault"], point["source"])
            require(point["event"] == "converter_lf" and point["bus"] == gens[key[1]]["bus"] and
                    r["obj"] == ["ElmGenstat", key[1]] and key not in locations, "电源探针错位")
            locations[key] = r
        if r["event"] == "bus_probe":
            prev = rows[i-1]
            require(prev["event"] == "measurement" and prev["obj"] == ["ElmTerm", r["bus"]] and
                    {k: t["value"] for k, t in prev["fields"].items()} == r["sc"] and
                    all(t["unit"] == ("deg" if k.startswith("m:phi") else "p.u.")
                        for k, t in prev["fields"].items()), "母线通道或单位不符")
    require(len(probes) == len(locations) == 9 and len(observations) == 3, "完整法补测数量不符")
    phase, terms, faults = [], [], []
    for f in buses:
        vsc, curr, total = with_y[f]
        label = "|".join((case["case_id"], f, "3ph", "complete"))
        obs = observations[label,]
        require(all(obs[k] == originals[label,][k] for k in ("fault", "source_ka")), "跨进程读数不同")
        measured = obs["fault"]["m:Ikss"]
        faults.append(dict(fault=f, measured_ka=measured, command_sum_ka=sum(map(abs, command.values())),
                           command_only_ka=abs(without_y[f][2]), with_admittance_ka=abs(total),
                           weighted_ka=abs(weighted[f]), identity_error_ka=abs(total-weighted[f]),
                           measured_times_lf_ka=measured*lf[f]["u_pu"],
                           model_times_lf_ka=abs(weighted[f]*v[f])/base,
                           command_only_error_ka=measured-abs(without_y[f][2]),
                           error_ka=measured-abs(total), original_ref=originals[label,]["ref"], repeat_ref=obs["ref"]))
        ratio = {}
        for b in buses:
            r = probes[f, b]
            require(r["lf"] == lf[b], "原潮流快照不同")
            sc = r["sc"]
            ratio[b] = complex(sc["m:urpref"], sc["m:uipref"])/polar(lf[b]["u_pu"], lf[b]["angle_deg"])
        for b in buses:
            r = probes[f, b]
            phase.append(dict(fault=f, bus=b, lf_model_pu=abs(v[b])/base, lf_pu=lf[b]["u_pu"],
                              lf_angle_model_deg=degrees(v[b]), lf_angle_deg=lf[b]["angle_deg"],
                              ratio_abs=abs(ratio[b]), ratio_angle_deg=degrees(ratio[b]),
                              relative_shape_error=abs(ratio[b]/ratio[hub]-1),
                              fault_model_pu=abs(vsc[b])/base, fault_pu=r["sc"]["m:u"],
                              fault_error_pu=r["sc"]["m:u"]-abs(vsc[b])/base, bus_ref=r["ref"]))
        for name, x in gens.items():
            b = x["bus"]
            record = locations[f, name]
            m = {k: t["value"] for k, t in record["fields"].items() if t}
            require(record["fields"]["m:phii:bus1"]["unit"] == "deg" and
                    record["fields"]["m:Ikss:bus1"]["unit"] == "kA" and
                    m["iShcModel"] == 3 and m["shcDeadband"] == 0 and
                    math.isclose(x["k_limit"], m["imax"], rel_tol=1e-6) and
                    math.isclose(x["sn_mva"], m["sgn"], rel_tol=1e-6) and
                    m["Kfactor"]*abs(v[b])/base > m["imax"] == m["c:di1ss"] and
                    m["m:Ikss:bus1"] == obs["source_ka"][name], "限幅假设或实测电流不同")
            actual = polar(m["m:Ikss:bus1"], m["m:phii:bus1"])
            s = initial["values"][name]
            term = yg[name]*vsc[b]
            terms.append(dict(fault=f, source=name, bus=b, connected_at_fault=b == f,
                              lf_p_mw=supply[name].real, lf_q_mvar=supply[name].imag,
                              lf_residual_mva=abs(supply[name]-complex(s["p_mw"], s["q_mvar"])),
                              saturated_ka=abs(command[name]), y_re_s=yg[name].real, y_im_s=yg[name].imag,
                              voltage_term_ka=abs(term), terminal_model_ka=abs(curr[name]), terminal_ka=abs(actual),
                              measured_minus_limit_ka=abs(actual)-abs(command[name]),
                              model_minus_limit_ka=abs(curr[name])-abs(command[name]),
                              terminal_error_ka=abs(actual)-abs(curr[name]),
                              rotation_deg=degrees(actual/curr[name]), lf_ref=initial["ref"], probe_ref=record["ref"]))
    peak = lambda rs, k: max(abs(r[k]) for r in rs)
    summary = dict(case_id=case["case_id"], confidence="C", formal_use=False, computed_before_observations=True,
                   inputs="N05_ISL_GFM.json;core.csv", command_ref=context["ref"], lf_kcl_ka=lf_error,
                   lf_voltage_error_pu=max(abs(r["lf_model_pu"]-r["lf_pu"]) for r in phase),
                   lf_degree_error_deg=max(abs(r["lf_angle_model_deg"]-r["lf_angle_deg"]) for r in phase),
                   lf_source_error_mva=peak(terms, "lf_residual_mva"),
                   normalized_shape_error=peak(phase, "relative_shape_error"),
                   fault_voltage_error_pu=peak(phase, "fault_error_pu"),
                   terminal_rotation_range_deg=[fn(r["rotation_deg"] for r in terms) for fn in (min, max)],
                   terminal_max_abs_error_ka=peak(terms, "terminal_error_ka"),
                   fault_max_abs_error_ka=peak(faults, "error_ka"),
                   identity_max_abs_error_ka=peak(faults, "identity_error_ka"),
                   measured_product_spread_ka=max(r["measured_times_lf_ka"] for r in faults)-
                                              min(r["measured_times_lf_ka"] for r in faults),
                   command_only_fault_max_abs_error_ka=peak(faults, "command_only_error_ka"),
                   off_bus_excess_ka=[fn(r["measured_minus_limit_ka"] for r in terms
                                         if not r["connected_at_fault"]) for fn in (min, max)],
                   on_bus_max_abs_error_ka=peak([r for r in terms if r["connected_at_fault"]],
                                                "measured_minus_limit_ka"))
    require(all(abs(r["error_ka"]) < abs(r["command_only_error_ka"]) for r in faults) and
            all(abs(r["terminal_error_ka"]) < abs(r["measured_minus_limit_ka"])
                for r in terms if not r["connected_at_fault"]), "等值未解释端电流差额")
    write(OUT/"fault-circuit.csv", faults)
    write(OUT/"bus-circuit.csv", phase)
    write(OUT/"terminal-circuit.csv", terms)
    dump(OUT/"circuit.json", summary)
    print(summary)


if __name__ == "__main__":
    run()
