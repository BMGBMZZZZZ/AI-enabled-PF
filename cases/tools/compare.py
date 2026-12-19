# -*- coding: utf-8 -*-
"""把 PF 的计算结果与参考结果逐项对比。

用法：
    python cases/tools/compare.py cases/expected <PF 结果目录> <输出目录>

PF 结果目录中需要有与docs/03-design-spec.md 第 8 节同名同列的文件：
    lf_bus.csv、lf_branch.csv、sc_results.csv
缺哪个文件就跳过哪一类对比。只依赖 Python 标准库。
"""
import csv, os, sys

TOL = {  # (绝对容差, 相对容差)，满足任一即视为一致
    "u_pu": (0.001, 0.0), "angle_deg": (0.05, 0.0),
    "p_from_mw": (0.005, 0.005), "q_from_mvar": (0.005, 0.005), "p_to_mw": (0.005, 0.005), "q_to_mvar": (0.005, 0.005),
    "i_ka": (0.0005, 0.005), "loading_pct": (0.5, 0.005), "loss_mw": (0.0005, 0.02),
    "ikss_ka": (0.0, 0.01), "ip_ka": (0.0, 0.02), "ith_ka": (0.0, 0.02),
}
TOL_MIN_OR_1PH = 0.02   # 最小短路和单相短路的 ikss 相对容差
UPPER_BOUND_FACTOR = 1.02

def read(path):
    if not os.path.exists(path): return None
    with open(path, encoding="utf-8-sig", newline="") as f: return list(csv.DictReader(f))

def num(x):
    try: return float(x)
    except (TypeError, ValueError): return None

def compare(kind, exp, act, keys, fields, out):
    idx = {tuple(r.get(k, "") for k in keys): r for r in act}
    for e in exp:
        k = tuple(e.get(x, "") for x in keys); a = idx.get(k)
        if a is None:
            out.append(dict(kind=kind, key="|".join(k), field="", expected="", actual="", diff="", rel_pct="", verdict="缺失")); continue
        mode = e.get("compare", "数值对比")
        for f in fields:
            ev, av = num(e.get(f)), num(a.get(f))
            if ev is None: continue                      # 参考值为空：不对比
            if av is None:
                out.append(dict(kind=kind, key="|".join(k), field=f, expected=ev, actual="", diff="", rel_pct="", verdict="PF 结果为空")); continue
            d = av - ev; rel = (d / ev * 100) if ev else float("nan")
            if mode.startswith("上限"):
                ok = av <= ev * UPPER_BOUND_FACTOR; verdict = "一致（未超上限）" if ok else "超出上限"
            elif mode.startswith("应返回无有效馈入"):
                ok = abs(av) < 1e-6; verdict = "一致" if ok else "需解释（最小短路出现了馈入）"
            else:
                ta, tr = TOL[f]
                if f == "ikss_ka" and (e.get("minmax") == "min" or e.get("fault_type") != "3ph"): tr = TOL_MIN_OR_1PH
                ok = abs(d) <= ta or (ev and abs(d / ev) <= tr); verdict = "一致" if ok else "超差"
            out.append(dict(kind=kind, key="|".join(k), field=f, expected=ev, actual=av, diff=round(d, 6), rel_pct=round(rel, 3), verdict=verdict))

def main(exp_dir, act_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True); out = []
    spec = [("潮流母线", "lf_bus.csv", ["case_id", "bus"], ["u_pu", "angle_deg"]),
            ("潮流支路", "lf_branch.csv", ["case_id", "element"], ["p_from_mw", "q_from_mvar", "p_to_mw", "q_to_mvar", "i_ka", "loading_pct", "loss_mw"]),
            ("短路", "sc_results.csv", ["case_id", "location", "fault_type", "method", "minmax"], ["ikss_ka", "ip_ka", "ith_ka"])]
    for kind, fn, keys, fields in spec:
        e, a = read(os.path.join(exp_dir, fn)), read(os.path.join(act_dir, fn))
        if e is None or a is None: print(f"跳过 {kind}：缺少 {fn}"); continue
        compare(kind, e, a, keys, fields, out)
    cols = ["kind", "key", "field", "expected", "actual", "diff", "rel_pct", "verdict"]
    with open(os.path.join(out_dir, "compare_detail.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(out)
    stat = {}
    for r in out:
        case = r["key"].split("|")[0]; s = stat.setdefault((case, r["kind"]), {"total": 0, "bad": 0}); s["total"] += 1
        if not r["verdict"].startswith("一致"): s["bad"] += 1
    with open(os.path.join(out_dir, "compare_summary.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f); w.writerow(["case_id", "kind", "items", "not_matching"])
        for (c, k), s in sorted(stat.items()): w.writerow([c, k, s["total"], s["bad"]])
    bad = sum(1 for r in out if not r["verdict"].startswith("一致"))
    print(f"对比 {len(out)} 项，不一致 {bad} 项。明细见 compare_detail.csv")
    return 0

if __name__ == "__main__":
    if len(sys.argv) != 4: print(__doc__); sys.exit(2)
    sys.exit(main(*sys.argv[1:]))
