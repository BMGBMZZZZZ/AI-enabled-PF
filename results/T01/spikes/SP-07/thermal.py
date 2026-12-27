"""分路热效应假设。使用输入等值和主表 Ik，先算各路，再对照总 Ith；不读取支路补测。"""
from collections import Counter
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import OUT, PF, KEYS, dump, neutral, read_csv, require, unique, write
from heat_plan import TEST_CASES, incident
from physics import groups_at
from sequence import predictions, thermal_m


def mean_square(ratio, tk, fast=.1):
    """以稳态电流为基准，积分双指数包络的平方，再折到初始电流基准。假设见 heat.md。"""
    require(ratio >= 1.25 and tk > 0 and fast > 0, "衰减模型范围外")
    p = ratio/(.88+.17*ratio)
    t = 3.1/p
    terms = [(1., 0.), (p-1, tk/t), (ratio-p, tk/(fast*t))]

    def avg(rate):
        return -math.expm1(-rate)/rate if rate else 1.

    return sum(a*b*avg(i+j) for a, i in terms for b, j in terms)/ratio**2


def numeric(ratio, tk):
    """独立用复合辛普森法积分，不使用解析式的交叉项。"""
    p = ratio/(.88+.17*ratio)
    steps = 4096

    def integrand(i):
        x = math.exp(-i*tk*p/(3.1*steps))
        return ((1+(p-1)*x+(ratio-p)*x**10)/ratio)**2

    return (integrand(0)+integrand(steps)+math.fsum(
        (4 if i % 2 else 2)*integrand(i) for i in range(1, steps)))/(3*steps)


def part(name, kind, initial, steady, kappa, hz, tk):
    ratio = initial/steady if steady else None
    m = thermal_m(kappa, hz, tk) if kappa else 0.
    diff = ""
    if kind == "motors":
        require(steady == 0, "电动机等值不符")
        n, choice = 0., "电机交流项取零"
    elif kind == "converters":
        require(steady == 0 and not kappa, "变流器等值不符")
        n, choice = 1., "另加变流器"
    elif ratio is not None and 0 < ratio < 1.25:
        n, choice = 1., "交流项取一"
    else:
        require(ratio is not None and ratio >= 1.25, "稳态量不符")
        n, choice = mean_square(ratio, tk), "双指数"
        diff = numeric(ratio, tk)-n
        require(abs(diff) < 1e-11, "解析积分与数值积分不符")
    return dict(source=name, kind=kind, model=choice, initial_ka=initial, steady_ka=steady,
                ratio=ratio if ratio else "", kappa=kappa if kappa else "", m=m, n=n,
                ith_model_ka=initial*math.sqrt(m+n), integral_check=diff)


def build(key, row, case, steady):
    """分路时从故障点稳态量中扣外网。多台同型机只在等值阻抗相同、路径对称时均分。"""
    cid, loc, ft, method, mode = key
    data, group = groups_at(case, loc)
    meta = row["heat"]
    freq, tk = meta["hz"], meta["tk_s"]
    parts = meta["parts"]
    addition = row["sum_of_moduli_ka"] if meta["branch_model"] != "共同等值" else 0.
    paths = []
    if parts:
        require(meta["branch_model"] == "分路相加" and len(parts) == meta["voltage_feeders"], "来路数不符")
        kind = {x["name"]: s for s in ("sync_gens", "motors", "ext_grids") for x in data[s]}
        grids = [x for x in parts if kind[x["source"]] == "ext_grids"]
        sg = [x for x in parts if kind[x["source"]] == "sync_gens"]
        require(set(group["synchronous"]) == {x["source"] for x in sg}, "同步电源范围不符")
        if len(sg) > 1:
            require(all(abs(x[k]-sg[0][k]) < 1e-10 for x in sg for k in ("ikss_ka", "angle_deg", "kappa")),
                    "不同机组不可均分")
        left = steady-sum(x["ikss_ka"] for x in grids)
        require(left > 0 if sg else abs(left) < 1e-6*steady, "外网以外的稳态分量不符")
        for item in parts:
            source, current = item["source"], item["ikss_ka"]
            k = kind[source]
            ik = left/len(sg) if k == "sync_gens" else current if k == "ext_grids" else 0.
            paths.append(part(source, k, current, ik, item["kappa"], freq, tk))
    else:
        paths.append(part("equivalent", meta["branch_model"], row["model_ka"]-addition, steady,
                          meta["common_kappa"], freq, tk))
    if addition:
        devices = [q for q in data["converters"] if q["name"] in group["converters"]]
        require(abs(sum(q["k_limit"]*q["i_rated_ka"] for q in devices)-addition) < 1e-10,
                "本批分路变流器不应经过分流或变比折算")
        for q in devices:
            paths.append(part(q["name"], "converters", q["k_limit"]*q["i_rated_ka"], 0., None, freq, tk))
    return paths


def inverse_check(heat):
    """诊断快速与慢速时间常数之比。限定单一、无变流器、交流衰减且有 R/X 补测的工况。"""
    rows = []
    for i, r in enumerate(heat, 2):
        if r["branch_model"] != "独立单路" or float(r["pf_inv_equiv_ka"]) or not r["rx_ref"]:
            continue
        ratio, tk, n = (float(r[k]) for k in ("pf_ikss_over_ik", "tk_s", "pf_n_terminal"))
        if ratio < 1.25:
            continue
        a, b = .001, 1.
        require(mean_square(ratio, tk, a) < n < mean_square(ratio, tk, b), "推断区间不包含根")
        for _ in range(60):
            mid = (a+b)/2
            if mean_square(ratio, tk, mid) < n:
                a = mid
            else:
                b = mid
        rows.append(dict(case_id=r["case_id"], location=r["location"], thermal_line=i, ratio=ratio,
                         n_from_ith=n, inferred_fast_over_slow=(a+b)/2, result_ref=r["result_ref"]))
    return rows


def probe_plan(cases, plan, values):
    """按未读取的新通道事先列出预测。共同等值只预测总量及分流比例，不预设支路实测电流。"""
    rows = []
    for k, paths in plan.items():
        cid, loc, ft, _, mode = k
        if cid not in TEST_CASES or ft != "3ph":
            continue
        data = neutral.network(cid[:3])
        ports = incident(data, cases[cid], loc)
        route = values[k]["heat"]["branch_model"]
        common = route == "共同等值"
        if not common:
            require(len(ports) == len(paths) and all(len(p["sources"]) == 1 for p in ports),
                    "独立来路与拓扑不符")
        names = [p["source"] for p in paths]
        for port in ports:
            name = port["sources"][0]
            item = paths[names.index(name)] if name in names else paths[names.index("equivalent")]
            rows.append(dict(case_id=cid, location=loc, minmax=mode, element=port["element"], port=port["port"],
                             sources=";".join(port["sources"]), route=route, model=item["model"],
                             predicted_initial_ka="" if common else item["initial_ka"],
                             predicted_steady_ka="" if common else item["steady_ka"],
                             predicted_ith_ka="" if common else item["ith_model_ka"],
                             predicted_ith_over_initial=item["ith_model_ka"]/item["initial_ka"]))
    require({r["case_id"] for r in rows} == set(TEST_CASES), "补测工况不全")
    unique(rows, "case_id location element port")
    return rows


def run():
    neutral.inputs()
    values, _ = predictions()
    cases = neutral.suite()
    sc = unique(read_csv(PF/"sc_results.csv"), KEYS["sc_results"])
    # 仅取本次同一点的 Ik。模型所需 I″k、R/X、κ、来路与电流源项均来自中立输入。
    plan = {k: build(k, v, cases[k[0]], float(sc[k]["ik_ka"])) for k, v in values.items() if "heat" in v}
    checks = probe_plan(cases, plan, values)
    heat = read_csv(OUT/"thermal.csv")
    fits = inverse_check(heat)
    rows, feeders = [], []
    for i, (k, paths) in enumerate(plan.items(), 2):
        r = heat[i-2]
        cid, loc, ft, _, mode = k
        require([cid, loc, ft, mode] == [r[n] for n in ("case_id","location","fault_type","minmax")]
                and r["pf_ith_ka"] == sc[k]["ith_ka"], "热等效主表错位")
        actual, ref = float(r["pf_ith_ka"]), float(r["ref_ith_ka"])
        model = sum(x["ith_model_ka"] for x in paths)
        formula = ";".join(x["model"] for x in paths)
        key = dict(case_id=cid, location=loc, fault_type=ft, minmax=mode)
        feeders.extend(dict(**key, **x, point_line=i) for x in paths)
        rows.append(dict(**key, hz=r["hz"], tk_s=r["tk_s"], route=r["branch_model"], parts=len(paths),
                         model=formula, pf_ik_ka=sc[k]["ik_ka"], predicted_ka=model, pf_ka=actual,
                         pf_minus_model_ka=actual-model, ref_ka=ref, pf_minus_ref_ka=actual-ref,
                         whole_n1_ka=r["pf_ith_n1_ka"], whole_n1_error_ka=r["remaining_ka"],
                         exceeds=r["exceeds"], thermal_line=i, result_ref=r["result_ref"]))
    require(len(heat) == len(rows) == 191 and len(fits) == 3, "热效应复核覆盖变化")
    require(all(abs(x["pf_minus_model_ka"]) < 1e-6*x["pf_ka"] for x in rows), "分路热效应解释与观测不符")
    fail = [x for x in rows if x["exceeds"] == "True"]
    require(len(fail) == 17, "原版比较差异数有变化")
    summary = dict(points=len(rows), uses_pf_ik=True, uses_pf_ith_for_prediction=False,
                   probe_cases=list(TEST_CASES), probe_points=len({(r["case_id"], r["location"]) for r in checks}),
                   probe_ports=len(checks), probe_direct=sum(r["predicted_ith_ka"] != "" for r in checks),
                   timescale_hypothesis=.1, inverse_cases=len(fits),
                   inverse_range=[f(x["inferred_fast_over_slow"] for x in fits) for f in (min,max)],
                   parts=len(feeders), methods=Counter(x["model"] for x in feeders),
                   max_integral_error=max(abs(x["integral_check"]) for x in feeders if x["integral_check"] != ""),
                   max_relative_residual_pct=max(100*abs(x["pf_minus_model_ka"])/x["pf_ka"] for x in rows),
                   max_abs_residual_ka=max(abs(x["pf_minus_model_ka"]) for x in rows),
                   original_exceeds=len(fail), exceeds_by_method=Counter(x["model"] for x in fail),
                   max_before_ka=max(abs(float(x["whole_n1_error_ka"])) for x in fail),
                   max_after_ka=max(abs(x["pf_minus_model_ka"]) for x in fail))
    write(OUT/"heat-inference.csv", fits)
    write(OUT/"heat-parts.csv", feeders)
    write(OUT/"heat-points.csv", rows)
    write(OUT/"heat-plan.csv", checks)
    dump(OUT/"heat.json", summary)
    print(summary)


if __name__ == "__main__":
    run()
