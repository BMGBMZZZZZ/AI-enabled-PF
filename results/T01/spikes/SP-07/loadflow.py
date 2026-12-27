"""按中立输入复算主表的交流潮流。只针对本批平衡、固定档位网络，不调用 PF。"""
import cmath
from collections import Counter
from fractions import Fraction
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import CASES, KEYS, OUT, PF, TITLES, dump, inputs, neutral, read_csv, require, unique, write
from three_winding import PORTS, solve_linear

SQ3 = math.sqrt(3)
PRECISION = {"u_pu": 6, "u_kv": 5, "angle_deg": 4, "i_ka": 5, "loading_pct": 3, "loss_mw": 6,
             **{f"{k}_{s}_{u}": 5 for k, u in (("p", "mw"), ("q", "mvar")) for s in PORTS}}


def series(y, a, b, z):
    y[a][a] += 1/z
    y[b][b] += 1/z
    y[a][b] -= 1/z
    y[b][a] -= 1/z


def eliminate(y, k):
    """消去外部注入电流为零的内部节点或断开的端口，零行零列保留原索引。"""
    row = y[k][:]
    for r in y:
        q = r[k]/row[k]
        for j, a in enumerate(row):
            r[j] -= q*a
        r[k] = 0j
    y[k] = [0j]*len(y)


def transformer(t, tap, bases, pf_side):
    """绕组端口导纳。取 1 MVA 基准、标称线电压，端口有功和无功均指向设备。"""
    n = len(bases)
    ratio = 1+tap*t["tap_step_pct"]/100
    require(t["tap_side"] == "hv" and t["vector"] in ("Dyn11", "YNd11", "YNyn0d11"), "不支持该接线")
    ends = ("hv", "lv") if n == 2 else ("hv", "mv", "lv")
    rated = [t[k+"_kv"] for k in ends]
    a = [r/b for r, b in zip(rated, bases, strict=True)]
    a[0] *= ratio
    a[-1] *= cmath.rect(1, math.pi/6)
    y = [[0j]*(n+2) for _ in range(n+2)]
    sn = [t["sn_mva"]]*n if n == 2 else [t["sn_"+k+"_mva"] for k in ends]
    g = t["pfe_kw"]/1000
    ym = complex(g, -math.sqrt((t["i0_pct"]*sn[0]/100)**2-g*g))

    def pair(i, j):
        suffix = "" if n == 2 else "_"+ends[i][0]+ends[j][0]
        z, r = [t[k+suffix+"_pct"]/100 for k in ("uk", "ukr")]
        return complex(r, math.sqrt(z*z-r*r))/min(sn[i], sn[j])

    if n == 2:
        z = pair(0, 1)
        series(y, 0, n, z/2)
        series(y, 1, n, z/2)
        y[n][n] += ym
    else:
        # 独立于 three_winding.py 的五复变量方程，直接消去星点和励磁节点。
        hm, ml, hl = pair(0, 1), pair(1, 2), pair(0, 2)
        series(y, 1, n, (hm+ml-hl)/2)
        series(y, 2, n, (hl+ml-hm)/2)
        zh = (hm+hl-ml)/2
        if pf_side:
            series(y, 0, n, zh/ratio**2)
            y[n][n] += ym
        else:
            series(y, 0, n+1, zh/2)
            series(y, n+1, n, zh/2)
            y[n+1][n+1] += ym
            eliminate(y, n+1)
    eliminate(y, n)
    matrix = [[y[i][j]/(a[i].conjugate()*a[j]) for j in range(n)] for i in range(n)]
    return matrix, [s/(SQ3*r) for s, r in zip(sn, rated, strict=True)]


def product(matrix, v):
    return [sum(a*b for a, b in zip(r, v, strict=True)) for r in matrix]


def jacobian(y, v, current, free, pv):
    """直角坐标下的雅可比矩阵。PV 节点第二个方程约束幅值平方。"""
    jac = []
    for i in free:
        dp, dq = [], []
        for j in free:
            for du in (1, 1j):
                own = du if i == j else 0j
                ds = own*current[i].conjugate()+v[i]*(y[i][j]*du).conjugate()
                dp.append(ds.real)
                dq.append(2*(own*v[i].conjugate()).real if i in pv else ds.imag)
        jac.extend((dp, dq))
    return jac


def solve(y, slack, pq, pv):
    """先解无注入的线性方程，再用直角坐标及解析雅可比矩阵求解 PQ、PV 节点。"""
    free = [i for i in range(len(y)) if i not in slack]
    v = [complex(slack.get(i, 0)) for i in range(len(y))]
    x0 = solve_linear([[y[i][j] for j in free] for i in free],
                      [-sum(y[i][j]*v[j] for j in slack) for i in free])
    for i, u in zip(free, x0, strict=True):
        v[i] = u
    for iteration in range(16):
        current = product(y, v)
        rhs = []
        for i in free:
            f = pq[i]-v[i]*current[i].conjugate()
            rhs.extend((f.real, pv[i]**2-abs(v[i])**2 if i in pv else f.imag))
        error = max(map(abs, rhs), default=0.)
        if error < 1e-10:
            require(all(math.isfinite(abs(u)) and abs(u) > 0 for u in v), "非有限值或失电节点")
            return v, iteration, error
        dx = solve_linear(jacobian(y, v, current, free, pv), rhs)
        for i, re, im in zip(free, dx[::2], dx[1::2], strict=True):
            v[i] += complex(re, im)
    raise ValueError("独立交流潮流未收敛")


def predict(d, case, pf_side):
    off, positions = neutral.state(d, case)
    groups = [g for g in neutral.islands(d, case) if g["reference"]]
    require(all(len(g["reference"]) == 1 for g in groups), "本批要求每岛一个参考源")
    alive = {b for g in groups for b in g["buses"]}
    un = {x["name"]: x["un_kv"] for x in d["buses"] if x["name"] in alive}
    nodes = {b: b for b in un}
    opened = set()
    for x in d["switches"]:
        a, b = x["bus"], x["element"]
        if x["kind"] == "bus_bus":
            if positions[x["name"]]:
                require(un[a] == un[b], "合母联的标称电压不一致")
                nodes = {k: nodes[a] if v == nodes[b] else v for k, v in nodes.items()}
        elif not positions[x["name"]]:
            opened.add((b, a))
    order = sorted(set(nodes.values()))
    index = {b: order.index(i) for b, i in nodes.items()}
    y = [[0j]*len(order) for _ in order]
    branches = []
    for kind, ends in neutral.ENDPOINTS.items():
        for x in d[kind]:
            name = x["name"]
            buses = [x[k] for k in ends]
            if name in off or not set(buses) <= alive:
                continue
            bases = [un[b] for b in buses]
            if kind == "lines":
                t = d["line_types"][x["type"]]
                require(bases[0] == bases[1], "线路两端标称电压不同")
                z = complex(t["r1"], t["x1"])*x["km"]/bases[0]**2
                sh = 1j*math.pi*d["f_hz"]*t["c1_nf"]*1e-9*x["km"]*bases[0]**2
                m = [[1/z+sh, -1/z], [-1/z, 1/z+sh]]
                rated = [t["i_rated_ka"]]*2
            else:
                t = d["trafo_types" if kind == "trafos" else "trafo3w_types"][x["type"]]
                m, rated = transformer(t, x["tap_pos"], bases, pf_side)
            for i, b in enumerate(buses):
                if (name, b) in opened:
                    eliminate(m, i)
            ports = [index[b] for b in buses]
            for i, a in enumerate(ports):
                for j, b in enumerate(ports):
                    y[a][b] += m[i][j]
            branches.append((name, kind, buses, m, bases, rated))
    slack, pv, pq = {}, {}, [0j]*len(order)
    for kind in ("loads", "motors", "shunts", "ext_grids", "sync_gens", "converters"):
        for x in d[kind]:
            name, bus = x["name"], x["bus"]
            if name in off or bus not in alive or (name, bus) in opened:
                continue
            i = index[bus]
            if kind == "loads":
                pq[i] -= complex(x["p_mw"], x["q_mvar"])*float(case["load_scale"])
            elif kind == "motors":
                p = x["p_mech_mw"]*100/x["eff_pct"]
                expected = complex(p, p*math.tan(math.acos(x["cos_phi"])))
                pq[i] -= complex(x["p_el_mw"], x["q_mvar"]) if pf_side else expected
            elif kind == "shunts":
                y[i][i] += 1j*x["q_mvar_rated"]*(un[bus]/x["un_kv"])**2
            elif kind == "ext_grids" or name == case["reference_source"]:
                require(i not in slack, "同一节点多个平衡源")
                slack[i] = x["u_set_pu"]
            else:
                pq[i] += x["p_mw"]*float(case["gen_scale"])
                if kind == "sync_gens":
                    pv[i] = x["u_set_pu"]
                else:
                    pq[i] += 1j*x["q_mvar"]
    require(len(slack) == len(groups) and all(pv[i] == slack[i] for i in pv.keys() & slack.keys()),
            "参考电源或联合调压不符")
    v, iterations, err = solve(y, slack, pq, pv)
    result = {}
    for b, i in index.items():
        result["lf_bus", b] = dict(u_pu=abs(v[i]), u_kv=un[b]*abs(v[i]), angle_deg=math.degrees(cmath.phase(v[i])))
    result.update(branch_flows(branches, {b: v[i] for b, i in index.items()}))
    return result, dict(islands=len(groups), nodes=len(order), iterations=iterations, max_equation_error=err), (index, branches)


def branch_flows(branches, v):
    result = {}
    for name, kind, ports, matrix, bases, rated in branches:
        volt = [v[i] for i in ports]
        amps = product(matrix, volt)
        current = [abs(a)/(SQ3*b) for a, b in zip(amps, bases, strict=True)]
        s = [u*i.conjugate() for u, i in zip(volt, amps, strict=True)]
        row = dict(i_ka=max(current) if kind == "lines" else current[0],
                   loading_pct=100*max(i/r for i, r in zip(current, rated, strict=True)), loss_mw=sum(s).real)
        for port, power in zip(PORTS[:len(s)], s, strict=True):
            row["p_"+port+"_mw"] = power.real
            row["q_"+port+"_mvar"] = power.imag
        result["lf_branch", name] = row
    return result


def from_voltages(cid, topology, measured):
    """附加诊断：只把求解电压换成现场相量，检查支路方程。与从输入独立求解分列。"""
    index, branches = topology
    v, first, pairs = {}, {}, []
    for b, i in index.items():
        r = measured[cid, b]
        v[b] = cmath.rect(float(r["u_pu"]), math.radians(float(r["angle_deg"])))
        # 不把独立计算中合并节点的假设强加给原始量。两端用各自相量，并列实际差值。
        if i in first:
            a = first[i]
            left = measured[cid, a]
            pairs.append(dict(case_id=cid, bus_a=a, bus_b=b, pf_line_a=left["line"], pf_line_b=r["line"],
                              delta_u_pu=float(left["u_pu"])-float(r["u_pu"]),
                              delta_angle_deg=float(left["angle_deg"])-float(r["angle_deg"]),
                              phasor_distance_pu=abs(v[a]-v[b])))
        else:
            first[i] = b
    return branch_flows(branches, v), pairs


def summary_row(cid, model, observed):
    """按 export.py 的输出精度核对汇总。并列极值保留全部位置，损耗先求和再取整。"""
    result = dict(case_id=cid, reference_line=observed["line"])
    for key, field, get, where in (("u_min_pu", "u_pu", min, "u_min_bus"),
                                   ("u_max_pu", "u_pu", max, "u_max_bus"),
                                   ("loading_max_pct", "loading_pct", max, "loading_max_element")):
        choices = {n: round(row[field], PRECISION[field]) for (_, n), row in model.items() if field in row}
        value = get(choices.values())
        names = [n for n, v in choices.items() if v == value]
        require(value == float(observed[key]) and observed[where] in names, "参考汇总极值或位置不同："+cid)
        result.update({key: value, where: observed[where], where+"_at_precision": ";".join(names)})
    all_losses = sum(x["loss_mw"] for x in model.values() if "loss_mw" in x)
    third = sum(x["loss_mw"] for x in model.values() if "p_third_mw" in x)
    ref = float(observed["loss_mw"])
    require(round(all_losses-third, 6) == ref, "参考汇总与导出算法不符："+cid)
    return dict(**result, exported_mw=ref, all_branches_mw=all_losses, t3w_mw=third,
                full_loss_rounds=round(all_losses, 6) == ref)


def radial_limit():
    """八倍负荷工况的必要条件。不用迭代失败证明无解，不推断 PF 返回码。"""
    cases = neutral.suite()
    failed, = [c for c in cases.values() if c["expect"] == "reject:E_GATE_LF_NOT_CONVERGED"]
    d = neutral.network(failed["network"].split("_")[0])
    un = {b["name"]:Fraction(str(b["un_kv"])) for b in d["buses"]}
    grid, = d["ext_grids"]
    edges = [(x["frm"],x["to"]) for x in d["lines"]] + [(x["hv"],x["lv"]) for x in d["trafos"]]
    require(not any(d[k] for k in ("switches","converters","sync_gens","trafos3w","shunts"))
            and not failed["outage"] and not failed["switch_overrides"]
            and len(neutral.islands(d,failed)) == 1 and grid["u_set_pu"] == 1.
            and sorted(b for a,b in edges) == sorted(set(un)-{grid["bus"]})
            and all(a in un for a,b in edges), "电压界只用于单电源、按供电方向登记的辐射网")
    require(all(x["p_mw"]>=0 and x["q_mvar"]>=0 for x in d["loads"])
            and all(x["p_el_mw"]>=0 and x["q_mvar"]>=0 for x in d["motors"]), "下游存在负负荷")
    # 有理数运算；任一根到节点的串联电抗不大于全网总和，变压器用 |Z| 代替 X 取上界。
    def f(x):
        return Fraction(str(x))

    xs = cap = Fraction()
    for item in d["trafos"]:
        t = d["trafo_types"][item["type"]]
        require(item["tap_pos"] == 0 and t["hv_kv"] == un[item["hv"]] and f(t["lv_kv"]) == un[item["lv"]]
                and 0 <= t["ukr_pct"] < t["uk_pct"] and t["sn_mva"]>0
                and 0 <= f(t["pfe_kw"])/1000 <= f(t["i0_pct"])*f(t["sn_mva"])/100, "变压器不满足无源等幅变比假设")
        xs += f(t["uk_pct"])/(100*f(t["sn_mva"]))
    lines = []
    for item in d["lines"]:
        t, base = d["line_types"][item["type"]], un[item["to"]]**2
        require(un[item["frm"]] == un[item["to"]] and item["km"]>0 and
                min(t["x1"],t["r1"],t["c1_nf"]) >= 0, "线路参数越出证明范围")
        r, x = (f(t[k])*f(item["km"])/base for k in ("r1","x1"))
        xs += x
        cap += 2*Fraction(22,7)*f(d["f_hz"])*f(t["c1_nf"])*f(item["km"])*base/10**9
        lines.append((item,r,x))
    require(0 < 2*xs*cap < 1, "充电上界不能限制最高电压")
    vmax2 = 1/(1-2*xs*cap)
    bounds = []
    for cid,c in cases.items():
        if c["network"] != d["id"] or c["outage"] or c["switch_overrides"]:
            continue
        scale = f(c["load_scale"])
        require(scale>0, "倍率非正")
        for line,r,x in lines:
            # 仅计受端本地普通负荷，忽略其他消耗；允许全网充电都补到这一处。
            loads = [a for a in d["loads"] if a["bus"] == line["to"]]
            p, q = (scale*sum(f(a[k]) for a in loads) for k in ("p_mw","q_mvar"))
            qmin = q-cap*vmax2
            require(p>0 and qmin>0, "本算例受端负荷下界应为正")
            # |Vs|² ≥ 2(rP+xQ) + 2|z||S|。根号先向下截取 12 位；全程按分数比较。
            square = (r*r+x*x)*(p*p+qmin*qmin)
            product_floor = Fraction(math.isqrt(int(square*10**24)),10**12)
            require(product_floor**2 <= square < (product_floor+Fraction(1,10**12))**2, "下界舍入方向错误")
            lower = 2*(r*p+x*qmin+product_floor)
            bounds.append(dict(case_id=cid,load_scale=float(scale),line=line["name"],sending_bus=line["frm"],
                               receiving_bus=line["to"],r_pu=float(r),x_pu=float(x),local_load_mw=float(p),
                               local_load_mvar=float(q),q_lower_mvar=float(qmin),sending_u2_lower=float(lower),
                               u2_lower_minus_upper=float(lower-vmax2),contradiction=lower>vmax2))
    conflicts = [b for b in bounds if b["contradiction"]]
    require({x["case_id"] for x in conflicts} == {failed["case_id"]}, "无解界与同拓扑对照不符")
    return dict(case_id=failed["case_id"],pf_executed=False,base_mva=1,slack=grid["bus"],pi_upper="22/7",
                sum_x_upper_pu=float(xs),charging_upper_pu=float(cap),all_u2_upper=float(vmax2),
                max_charging_mvar=float(cap*vmax2),inconsistent_lines=[x["line"] for x in conflicts],bounds=bounds)


def run():
    tests = inputs()
    limit = radial_limit()
    # 两组预报全部完成后才打开结果文件。参考侧电机按额定参数换算，PF 侧采用 JSON 的恒功率。
    models = {(cid, pf): predict(neutral.network(c["network"].split("_")[0]), c, pf)
              for cid, c in tests.items() for pf in (True, False)}
    tables = {(k, pf): unique([dict(r, line=i) for i, r in enumerate(read_csv(path/(k+".csv")), 2)], KEYS[k])
              for k in ("lf_bus", "lf_branch") for pf, path in ((True, PF), (False, CASES/"expected"))}
    trace = unique(read_csv(OUT/"provenance.csv"), "kind key")
    independent = unique(read_csv(OUT/"n07-predictions.csv"), "case_id object field source")
    summaries = unique([dict(r, line=i) for i, r in enumerate(read_csv(CASES/"expected/summary.csv"), 2)], "case_id")
    data, runs, verified, envelopes, ties = [], [], [], [], []
    for cid in tests:
        first, p, topology = models[cid, True]
        second, r, _ = models[cid, False]
        conditional, pairs = from_voltages(cid, topology, tables["lf_bus", True])
        ties.extend(pairs)
        envelopes.append(summary_row(cid, second, summaries[cid,]))
        require(first.keys() == second.keys() == {(k, n) for k in ("lf_bus", "lf_branch")
                for case, n in tables[k, True] if case == cid}, "独立模型与实测的对象范围不符")
        runs.append(dict(case_id=cid, **p, reference_iterations=r["iterations"],
                         reference_error=r["max_equation_error"]))
        for (k, name), values in first.items():
            a, b = [tables[k, side][cid, name] for side in (True, False)]
            ref = trace[TITLES[k], cid+"|"+name]
            require(int(ref["output_line"]) == a["line"], "潮流追溯行号不同")
            for field, pf_model in values.items():
                ref_model = second[k, name][field]
                pf, expected = float(a[field]), float(b[field])
                fixed = conditional[k, name][field] if k == "lf_branch" else None
                row = dict(case_id=cid, table=k, object=name, field=field, pf=pf, pf_model=pf_model,
                           pf_residual=pf-pf_model, reference=expected, reference_model=ref_model,
                           reference_residual=expected-ref_model, ref_rounds=round(ref_model, PRECISION[field]) == expected,
                           using_pf_voltage=fixed if fixed is not None else "",
                           residual_at_pf_voltage=pf-fixed if fixed is not None else "",
                           pf_line=a["line"], reference_line=b["line"], result_ref=ref["result_ref"])
                data.append(row)
                for source, model in (("PF", pf_model), ("reference", ref_model)):
                    prev = independent.get((cid, name, field, source))
                    if prev:
                        verified.append(abs(float(prev[prev["hypothesis"]])-model))
    require(len(verified) == len(independent) and max(verified) < 1e-9, "三绕组两套方程的数值解不一致")
    require(all(x["ref_rounds"] for x in data), "未能按发布精度重现参考潮流")
    result = dict(cases=len(runs), islands=sum(x["islands"] for x in runs), values=len(data),
                  fields=Counter(x["field"] for x in data), ref_rounds=sum(x["ref_rounds"] for x in data),
                  n07_second_check=len(verified), max_n07_cross_error=max(verified),
                  max_equation_error=max(max(x["max_equation_error"], x["reference_error"]) for x in runs),
                  summary_extrema_verified=len(envelopes),
                  closed_couplers=len(ties), max_tie_delta_pu=max(x["phasor_distance_pu"] for x in ties),
                  loss_omits_t3w=[x["case_id"] for x in envelopes if not x["full_loss_rounds"]],
                  max_abs_at_pf_voltage={k: max(abs(x["residual_at_pf_voltage"]) for x in data if x["field"] == k)
                                         for k in PRECISION if k not in ("u_pu", "angle_deg", "u_kv")})
    for side in ("pf", "reference"):
        result[side+"_largest"] = {k: max((dict(line=i, case_id=x["case_id"], object=x["object"],
                residual=x[side+"_residual"]) for i, x in enumerate(data, 2) if x["field"] == k),
                key=lambda x: abs(x["residual"])) for k in PRECISION}
    write(OUT/"lf-model.csv", data)
    write(OUT/"lf-iterations.csv", runs)
    write(OUT/"lf-summary.csv", envelopes)
    write(OUT/"lf-couplers.csv", ties)
    dump(OUT/"loadflow.json", result)
    dump(OUT/"voltage-bound.json",limit)
    print({k: v for k, v in result.items() if not k.endswith("_largest")})


if __name__ == "__main__":
    run()
