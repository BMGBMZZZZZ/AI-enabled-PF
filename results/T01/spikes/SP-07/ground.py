"""原版 ip、Ith 留空的故障：单相序网、实际端口、纯变流器上限。仅作独立诊断。"""
from collections import Counter, defaultdict
import cmath
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import CASES, KEYS, OUT, PF, dump, inputs, neutral, read_csv, require, unique, write
from ground_plan import CASES_TO_OBSERVE, connected
from infeed import deg, distributed
from sequence import SQ3, bus_matrix, coefficient, impedance, peak_prediction, separated, thermal_m, transformer

SQ2 = math.sqrt(2.)


def zero_ports(d, case, area, idx, z0, loc, un):
    """从零序转移阻抗列重建各物理端口的单位电流响应，先分开母联两端，后核对 KCL。"""
    off, sw = neutral.state(d, case)
    opened = {(q["element"], q["bus"]) for q in d["switches"] if q["kind"] != "bus_bus" and not sw[q["name"]]}
    mode = case["sc_minmax"]
    minimum = mode == "min"
    drop = {b: z0[i][idx[loc]] for b, i in idx.items()}
    currents = {b: {} for b in idx}
    for x in d["ext_grids"]:
        n, b = x["name"], x["bus"]
        if n in area["external"]:
            z = impedance(coefficient(un[b], minimum)/x["sk_"+mode+"_mva"], x["rx_"+mode])
            currents[b][n] = drop[b]/(z.imag*x["x0x1_"+mode]*complex(x["r0x0_"+mode], 1.))
    for x in d["trafos"]:
        n, a, b = x["name"], x["hv"], x["lv"]
        if n in off or any((n, k) in opened or k not in idx for k in (a, b)):
            continue
        t = d["trafo_types"][x["type"]]
        require(t["vector"] == "Dyn11" and t["lv_neutral"] == "solid", "零序接线超出本组范围")
        r = t["ukr0_pct"]
        z = complex(r, math.sqrt(t["uk0_pct"]**2-r*r))/(100*t["sn_mva"])
        currents[b][n] = drop[b]*(un[b]/t["lv_kv"])**2/(z*(1. if minimum else transformer(t)[1]))
        currents[a][n] = 0j
    for x in d["lines"]:
        n, a, b = x["name"], x["frm"], x["to"]
        if n in off:
            continue
        t = d["line_types"][x["type"]]
        factor = 1+.004*(t["end_temp_c"]-20) if minimum else 1.
        z = x["km"]*complex(factor*t["r0"], t["x0"])/un[a]**2
        sh = 1j*math.pi*d["f_hz"]*t["c0_nf"]*1e-9*x["km"]*un[a]**2
        for j, k in ((a,b), (b,a)):
            if j not in idx or (n,j) in opened:
                continue
            # 另一端断开时由远端节点的零注入约束求电压，保留两端电容。
            far = drop[j]/(1+z*sh) if (n,k) in opened else drop[k]
            currents[j][n] = (drop[j]-far)/z + sh*drop[j]
    paired = set()
    for q in d["switches"]:
        n, a, b = q["name"], q["bus"], q["element"]
        if q["kind"] != "bus_bus" or not sw[n] or a not in idx:
            continue
        require(not paired.intersection((a,b)) and idx[a] == idx[b], "仅核对孤立的一对闭合母联")
        paired.update((a,b))
        flow = int(loc == a)-sum(currents[a].values())
        currents[a][n], currents[b][n] = flow, -flow
    err = max(abs(sum(v.values())-int(b == loc)) for b,v in currents.items())
    require(err < 1e-9, "零序端口不闭合")
    return currents[loc], err


def positive_ports(d, idx, z1, top, loc, local):
    """将合并节点中另一侧的各正序来路相加，作为流入故障母线的母联电流。"""
    f = idx[loc]
    total, _, ports, err = distributed(top, z1, f, z1[f][f], {})
    other = set(ports)-local
    result = {k: v for k, v in ports.items() if k in local}
    if other:
        tie, = [q["name"] for q in d["switches"] if q["kind"] == "bus_bus" and q["name"] in local]
        result[tie] = sum(ports[k] for k in sorted(other))
    require(abs(total-1) < 1e-10 and abs(sum(result.values())-1) < 1e-9, "正序端口不闭合")
    return result, err


def model(d, case, area, loc):
    """本组故障端 Z2=Z1；只在故障母线同侧组合正负零序电流。"""
    require(not (area["converters"] or area["synchronous"] or d["shunts"] or d["trafos3w"]), "超出单相范围")
    un = {x["name"]: x["un_kv"] for x in d["buses"]}
    top = {}
    idx, z1, _ = bus_matrix(d, case, area, topology=top)
    iz, z0, _ = bus_matrix(d, case, area, zero=True)
    ic, zc, _ = bus_matrix(d, case, area, peak=True)
    require(idx == iz == ic, "不同频率或序网的节点不一致")
    f = idx[loc]
    ports = connected(d, case, loc)
    local = {n for n,p in ports}
    pos, err1 = positive_ports(d, idx, z1, top, loc, local)
    zero, err0 = zero_ports(d, case, area, idx, z0, loc, un)
    require(zero.keys() <= local, "故障所在侧遗漏零序端口")
    split = separated(top, f, [], idx)
    hz = d["f_hz"]
    u = un[loc]
    c = coefficient(u, case["sc_minmax"] == "min")
    fault = SQ3*c/(u*(2*z1[f][f]+z0[f][f]))
    i = abs(fault)
    rx, k, peak = peak_prediction(zc[f][f], hz, i, 0.)
    heat = i*math.sqrt(1+thermal_m(k, hz, 1.))
    rows = []
    totals = [0j, 0j]
    ip = ith = 0.
    for n, p in ports:
        a, b = pos.get(n, 0j), zero.get(n, 0j)
        alpha, beta = (2*a+b)/3, (b-a)/3
        totals[0] += alpha
        totals[1] += beta
        # 只清除单位分配网络求逆产生的浮点噪声，保留清除前的复数分量。
        ia = 0. if abs(alpha) < 1e-12 else abs(alpha)*i
        ib = 0. if abs(beta) < 1e-12 else abs(beta)*i
        route = "共同等值"
        r, kj = rx, k
        if split:
            if abs(a) > 1e-12:
                path = z1[f][f]/a
                r = path.real/path.imag
                kj = 1.02+.98*math.exp(-3*r)
                route = "正序来路"
            else:
                # 对没有正序馈入的端口，检验只留初始分相电流的假设。
                r, kj = "", None
                route = "仅零序" if ia else "无馈入"
        pj = SQ2*kj*ia if kj else 0.
        tj = ia*math.sqrt(1+thermal_m(kj,hz,1.)) if kj else 0.
        ip += pj
        ith += tj
        rows.append(dict(element=n, port=p, route=route, a_real=a.real, a_imag=a.imag,
                         b_real=b.real, b_imag=b.imag, rx=r, kappa=kj if kj else "",
                         ia_ka=ia, ib_phase_ka=ib, ic_ka=ib, rel_a_deg=deg(alpha) if ia else "",
                         rel_b_deg=deg(beta) if ib else "", rel_c_deg=deg(beta) if ib else "",
                         ip_a_ka=pj, ik_a_ka=ia, ith_a_ka=tj))
    residual = max(abs(totals[0]-1), abs(totals[1]))
    require(residual < 1e-9, "三相电流未闭合")
    return dict(hz=hz, split=split, ports=len(ports), positive_kcl=err1, zero_kcl=err0, phase_kcl=residual,
                model_ka=i, model_deg=deg(fault), common_rx=rx, common_ip_ka=peak, common_ith_ka=heat,
                model_ip_ka=ip if split else peak, model_ith_ka=ith if split else heat), rows


def predictions(tests):
    points, paths, plan = {}, [], []
    for cid, case in tests.items():
        if "1ph_g" not in neutral.split(case["sc_fault_types"]) or not case["expect"].startswith("ok"):
            continue
        data = neutral.network(cid[:3])
        for loc, kind in neutral.faults(data, case):
            if kind != "1ph_g":
                continue
            area, = [g for g in neutral.islands(data, case) if loc in g["buses"]]
            pred, rows = model(data, case, area, loc)
            key = cid, loc, kind, case["sc_method"], case["sc_minmax"]
            label = dict(case_id=cid, location=loc, minmax=key[-1])
            points[key] = dict(**label, **pred, first_port_line=len(paths)+2)
            for x in rows:
                entry = dict(**label, **x, ground_line=len(points)+1)
                paths.append(entry)
                if cid in CASES_TO_OBSERVE:
                    plan.append(entry)
    require(len(points) == 40 and tuple(dict.fromkeys(p["case_id"] for p in plan)) == CASES_TO_OBSERVE
            and len({p["ground_line"] for p in plan}) == 23, "单相覆盖不符")
    return points, paths, plan


def converters(actual, origins):
    limits = unique(read_csv(OUT/"converter-limits.csv"), "case_id location")
    devices = defaultdict(list)
    for r in read_csv(OUT/"source-limits.csv"):
        devices[r["case_id"],r["location"]].append(r)
    require(limits.keys() == devices.keys() and len(limits) == 7, "纯变流器范围不一致")
    rows = []
    for key, r in actual.items():
        if r["confidence"] != "C":
            continue
        cid, loc, kind, _, mode = key
        src = devices[cid,loc]
        record = limits[cid,loc]
        require(kind == "3ph" and src and record["formal_use"] == "False" and
                record["pf_ka"] == r["ikss_ka"], "纯变流器证据不符")
        i, p, steady, t = (float(r[k+"_ka"]) for k in ("ikss","ip","ik","ith"))
        total = sum(float(x["pf_ka"]) for x in src)
        rows.append(dict(case_id=cid,location=loc,minmax=mode,source_on_bus=any(x["bus"] == loc for x in src),
                         local_reference=neutral.suite()[cid]["reference_source"] in
                         {x["name"] for x in src if x["bus"] == loc},source_sum_ka=total,
                         ikss_ka=i, ip_ka=p, ik_ka=steady, ith_ka=t, peak_minus_sqrt2_i_ka=p-SQ2*i,
                         ith_minus_i_ka=t-i, peak_minus_sqrt2_sources_ka=p-SQ2*total,
                         ith_minus_sources_ka=t-total, confidence="C", formal_use=False,
                         result_ref=origins["短路","|".join(key)]["result_ref"]))
    return rows


def largest(rows, names):
    return {n: max(abs(r[n]) for r in rows) for n in names.split()}


def run():
    tests = inputs()
    points, paths, plan = predictions(tests)
    actual, ref = [unique(read_csv(base/"sc_results.csv"), KEYS["sc_results"]) for base in (PF, CASES/"expected")]
    origins = unique(read_csv(OUT/"provenance.csv"),"kind key")
    seq = unique(read_csv(OUT/"sequence.csv"), "case_id location fault_type")
    phases = unique(read_csv(OUT/"phases.csv"), "case_id location fault_type")
    limits = converters(actual, origins)
    keys = {k for k,v in actual.items() if v["confidence"] == "C"}
    require(actual.keys() == ref.keys() and not (keys & points.keys()) and
            all(keys | points.keys() == {k for k,x in ref.items() if not x[f]} for f in ("ip_ka","ith_ka")),
            "参考空值范围不同")
    for k, x in points.items():
        row = actual[k]
        i,p,s,t = [float(row[v+"_ka"]) for v in ("ikss","ip","ik","ith")]
        ph = phases[k[:3]]
        require(ph["selected"] == "A" and i == float(ph["A_ka"]) and float(ph["B_ka"]) == float(ph["C_ka"]) == 0
                and abs(x["model_ka"]-float(seq[k[:3]]["model_ka"])) < 1e-10, "选相或初始电流不符")
        x.update(pf_ka=i, pf_ip_ka=p, pf_ik_ka=s, pf_ith_ka=t, initial_delta_ka=i-x["model_ka"],
                 steady_delta_ka=s-i, common_peak_delta_ka=p-x["common_ip_ka"], common_ith_delta_ka=t-x["common_ith_ka"],
                 peak_delta_ka=p-x["model_ip_ka"], ith_delta_ka=t-x["model_ith_ka"],
                 result_ref=origins["短路","|".join(k)]["result_ref"])
    ground = list(points.values())
    high = [r for r in limits if r["minmax"] == "max"]
    require(len(high) == 6 and len(limits) == 7 and len(keys) == 7, "筛查范围不符")
    extra = [r for r in ground if abs(r["peak_delta_ka"]) > r["pf_ip_ka"]*1e-6
             or abs(r["ith_delta_ka"]) > r["pf_ith_ka"]*1e-6]
    summary = dict(reference_blanks_per_field=len(points)+len(limits), ground=len(points), ports=len(paths),
                   split=sum(x["split"] for x in ground), port_routes=Counter(p["route"] for p in paths),
                   diagnostic_plan=dict(cases=len(CASES_TO_OBSERVE), points=len({r["ground_line"] for r in plan}),
                                        ports=len(plan)), max_abs=largest(ground, "positive_kcl zero_kcl phase_kcl "
                   "initial_delta_ka steady_delta_ka common_peak_delta_ka common_ith_delta_ka peak_delta_ka ith_delta_ka"),
                   outside_relative_1e_6=[(r["case_id"],r["location"]) for r in extra],
                   converter_only=len(limits), maximum=len(high), maximum_ik_zero=sum(x["ik_ka"] == 0 for x in high),
                   maximum_ik_equals_initial=sum(x["ik_ka"] == x["ikss_ka"] for x in high),
                   maximum_max_abs=largest(high, "peak_minus_sqrt2_i_ka ith_minus_i_ka"))
    write(OUT/"ground.csv", ground)
    write(OUT/"ground-paths.csv", paths)
    write(OUT/"ground-plan.csv", plan)
    write(OUT/"converter-extra.csv", limits)
    dump(OUT/"ground.json", summary)
    print(summary)


if __name__ == "__main__":
    run()
