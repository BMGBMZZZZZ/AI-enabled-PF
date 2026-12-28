"""只用新库录用日志与固定送审数据核对 N04；其他网络仅复核历史热效应解释。"""
from importlib.util import module_from_spec, spec_from_file_location
import math
import sys

from evidence import ROOT, CASES, read_csv
import neutral
from records import raw, require, same, unique, write
from rework_audit import checkpoints, events, model_comparisons, one, stage


KEYS = {
    "lf_bus": "case_id bus",
    "lf_branch": "case_id element",
    "sc_results": "case_id location fault_type method minmax",
    "complete_results": "case_id location fault_type method minmax",
}
KINDS = {"lf_bus": "潮流母线", "lf_branch": "潮流支路", "sc_results": "短路"}
CASES_N04 = ("N04-C01", "N04-C02")
SP07 = ROOT / "spikes/SP-07"
HIST = ROOT / "ft/FT-T01-007/output"


def match_history(name, new_rows, original, out):
    old = unique([r["row"] for r in events(original, name) if r["row"]["case_id"] in CASES_N04], KEYS[name])
    new = unique([r["row"] for r in new_rows], KEYS[name])
    origins = {tuple(r["row"][k] for k in KEYS[name].split()): r["ref"] for r in new_rows}
    require(new.keys() == old.keys() and new, "N04 工况或对象集合不一致：" + name)
    diff = []
    for key, row in new.items():
        previous = old[key]
        require(previous.keys() == row.keys(), "N04 结果列变化")
        for field, value in row.items():
            expected = previous[field]
            if not same(value, expected):
                require(type(value) in (int, float) and type(expected) in (int, float),
                        "N04 结果身份、证据等级或缺值变化：" + str((key, field)))
                diff.append(dict(key="|".join(key), field=field, historical=expected,
                                 fresh=value, delta=value - expected, ref=origins[key]))
    if diff:
        write(out / f"{name}-deltas.csv", diff)
    write(out / f"{name}.csv", [dict(r["row"], source=r["ref"]) for r in new_rows])
    return dict(rows=len(new), exact=not diff, different_fields=len(diff),
                max_absolute_delta=max((abs(r["delta"]) for r in diff), default=0.0))


def reference_checks(output, rows):
    spec = spec_from_file_location("case_compare", CASES / "tools/compare.py")
    comparison = module_from_spec(spec)
    spec.loader.exec_module(comparison)
    detail = []
    for name, kind in KINDS.items():
        old = [r for r in read_csv(CASES / "expected" / f"{name}.csv") if r["case_id"] in CASES_N04]
        actual = [r["row"] for r in events(rows, name)]
        comparison.compare(kind, old, actual, KEYS[name].split(),
                           [k for k in comparison.TOL if k in actual[0]], detail)
    archived = [r for r in read_csv(ROOT / "compare/compare_detail.csv")
                if r["key"].split("|")[0] in CASES_N04]
    keys = "kind key field"
    verdict = unique(detail, keys)
    old_verdict = unique(archived, keys)
    require(len(verdict) == len(old_verdict) == 58 and verdict.keys() == old_verdict.keys(),
            "N04 原比较范围不同")
    require(all(float(old_verdict[k]["expected"]) == v["expected"] and
                old_verdict[k]["verdict"] == v["verdict"] for k, v in verdict.items()),
            "N04 超差判定发生变化")
    write(output / "reference-comparison.csv", detail)
    return dict(comparisons=len(detail), outside=sum(r["verdict"] == "超差" for r in detail))


def hand_checks(out, rows):
    sys.path.insert(0, str(SP07))
    from physics import hand
    cases = neutral.suite()
    measured = unique([e["row"] for e in events(rows, "sc_results")], "case_id location fault_type")
    checks = []
    for entry in read_csv(CASES / "expected/hand_checks.csv"):
        if entry["id"] not in ("HC-03", "HC-04"):
            continue
        cid, loc, kind = (entry[k] for k in ("case_id", "location", "fault_type"))
        _, predicted, _, extra = hand(entry, cases[cid])
        baseline = float(entry["hand_ka"])
        actual = measured[cid, loc, kind]["ikss_ka"]
        delta = 100 * (actual / baseline - 1)
        require(round(predicted, 4) == baseline and abs(delta) <= 1., "N04 手算复核不符")
        checks.append(dict(id=entry["id"], case_id=cid, location=loc, calculated_ka=predicted,
                           case_hand_ka=baseline, observed_ka=actual, deviation_pct=delta,
                           kg=extra["kg"], parallel=extra["parallel"], tolerance_pct=1.0))
    require(len(checks) == 2, "手算复核点缺失")
    write(out / "hand.csv", checks)
    return {r["id"]: r["deviation_pct"] for r in checks}


def heat_checks(out, rows):
    sys.path.insert(0, str(SP07))
    from thermal import inverse_check, mean_square, thermal_m
    case = neutral.suite()["N04-C02"]
    data = neutral.network("N04")
    group, = neutral.islands(data, case)
    require(len(group["synchronous"]) == 1 and not (group["external"] or group["converters"]),
            "N04-C02 不是同步机独立单路")
    opts = {r["label"]: r["current"] for r in events(rows, "options") if "|iec60909" in r["label"]}
    thermal = []
    for e in events(rows, "sc_observation"):
        cid, loc, _, method = e["label"].split("|")
        if cid != "N04-C02" or method != "iec60909":
            continue
        v = e["fault"]
        rx = v["m:R"] / v["m:X"]
        k = 1.02 + .98 * math.exp(-3 * rx)
        tk = opts[e["label"]]["Tk"]
        n = (v["m:Ith"] / v["m:Ikss"])**2 - thermal_m(k, data["f_hz"], tk)
        thermal.append(dict(case_id=cid, location=loc, rx=rx, tk_s=tk,
                            pf_ikss_over_ik=v["m:Ikss"] / v["m:Ik"], pf_n_terminal=n,
                            branch_model="独立单路", pf_inv_equiv_ka=0., rx_ref=e["ref"], result_ref=e["ref"]))
    fits = inverse_check(thermal)
    require(len(fits) == 3, "热效应反算点数不符")
    old = unique(read_csv(HIST / "heat-inference.csv"), "case_id location")
    for fit in fits:
        fit["historical_fast_over_slow"] = float(old[fit["case_id"], fit["location"]]["inferred_fast_over_slow"])
        fit["delta"] = fit["inferred_fast_over_slow"] - fit["historical_fast_over_slow"]
    write(out / "heat-inference.csv", fits)
    candidates = [r["inferred_fast_over_slow"] for r in fits]
    points = read_csv(HIST / "heat-points.csv")
    parts = read_csv(HIST / "heat-parts.csv")
    evidence = {int(r["discrepancy_line"]): r for r in read_csv(ROOT / "compare/evidence.csv")}
    sensitivity = []
    for line in (44, 45, 46, 48, 52):
        record = evidence[line]
        ix = int(record["conditional_ith"].rsplit(":", 1)[1])
        point = points[ix - 2]
        branches = [r for r in parts if int(r["point_line"]) == ix]
        require(len(branches) == int(point["parts"]) and any(r["model"] == "双指数" for r in branches),
                "跨网热效应解释来源不符")

        def predicted(fast):
            return sum(float(r["initial_ka"]) * math.sqrt(float(r["m"]) +
                       (mean_square(float(r["ratio"]), float(point["tk_s"]), fast)
                        if r["model"] == "双指数" else float(r["n"]))) for r in branches)

        nominal = predicted(.1)
        require(abs(nominal - float(point["predicted_ka"])) < 1e-10, "旧热效应预测未复算")
        moved = max(abs(predicted(r) - nominal) for r in candidates)
        sensitivity.append(dict(issue_line=line, case_id=point["case_id"], location=point["location"],
                                historical_measurement_ka=point["pf_ka"], old_prediction_ka=nominal,
                                max_delta_ka=moved, same_point_port_ref=record["port_measurements"],
                                scope="仅历史解释复核", new_pf_for_other_network=False))
    write(out / "heat-impact.csv", sensitivity)
    return dict(inferred_fast_over_slow=candidates, max_refit_shift=max(abs(r["delta"]) for r in fits),
                cross_network_points=len(sensitivity),
                same_point_ports=sum(bool(r["same_point_port_ref"]) for r in sensitivity),
                largest_shift_ka=max(r["max_delta_ka"] for r in sensitivity))


def check_n04(folder, out):
    rows, batch, pairs = stage(folder, "n04-rebuild")
    reopened, after, reopen_pairs = stage(folder, "n04-reopen")
    require(batch["fresh"] and not after["fresh"] and batch["worker"] != after["worker"]
            and batch["library"] == after["library"] and one(reopened, "delete")["absent"],
            "N04 没有全新库与跨进程核对")
    refs = checkpoints(rows, reopened)
    input_fields = model_comparisons(rows)
    require(len(input_fields) == 72 and same(input_fields, model_comparisons(reopened)), "N04 输入字段变化")
    require(batch["solves"] == {"lf": 2, "sc": 12} and not after["solves"], "N04 求解范围变化")
    coverage = events(rows, "coverage")
    require({(r["case_id"], r["complete"]) for r in coverage} ==
            {(c, method) for c in CASES_N04 for method in (False, True)} and len(coverage) == 4 and
            all((r["planned"], r["completed"], r["failed"], r["unevaluated"]) == (3, 3, 0, 0) for r in coverage),
            "N04 覆盖不符")
    baseline = raw(ROOT / "spikes/SP-05/output.txt")
    full = raw(ROOT / "spikes/SP-05/output-full.txt")
    historic_fields = model_comparisons([r for r in baseline if r.get("network") == "N04_ISL_SG"])
    require(same(historic_fields, input_fields), "全新 N04 的输入回读与送审批不同")
    historic_options = {}
    for r in events(baseline, "options") + events(full, "options"):
        label = r["label"]
        if label.startswith("N04-") and ("-lf" in label or "|" in label):
            if label in historic_options:
                require(same(historic_options[label]["current"], r["current"]), "历史命令选项不一致")
            historic_options[label] = r
    options = [r for r in events(rows, "options") if r["label"].startswith("N04-")]
    require({r["label"] for r in options} == historic_options.keys() and len(options) == len(historic_options)
            and all(same(r["current"], historic_options[r["label"]]["current"]) for r in options),
            "N04 命令选项未逐项复现")
    comparisons = {name: match_history(name, events(rows, name), full if name == "complete_results" else baseline, out)
                   for name in KEYS}
    prefault = []
    for r in events(rows, "prefault"):
        du = r["values"]["m:upref"] - r["lf_u"]
        da = math.remainder(r["values"]["m:phiupref"] - r["lf_deg"], 360.)
        require(r["matches"] and abs(du) <= .001 and abs(da) <= .05, "完整法的故障前相量不符")
        prefault.append(dict(key=r["label"], lf_u_pu=r["lf_u"], lf_deg=r["lf_deg"], du_pu=du, da_deg=da, ref=r["ref"]))
    require(len(unique(prefault, "key")) == len(prefault) == 6, "完整法故障前相量未覆盖")
    write(out / "prefault.csv", prefault)
    ref_check = reference_checks(out, rows)
    require(ref_check["outside"] == 12, "N04 超差数量变化")
    return dict(batch=batch, reopened=after, fields=len(input_fields), baseline_refs=refs,
                historical_input_match=True, historical_option_sets_matched=len(options),
                historical_comparison=comparisons, reference_comparison=ref_check, prefault=len(prefault),
                max_prefault_pu=max(abs(r["du_pu"]) for r in prefault),
                max_prefault_deg=max(abs(r["da_deg"]) for r in prefault),
                hand_pct=hand_checks(out, rows), heat=heat_checks(out, rows)), {
                    "n04-rebuild": pairs, "n04-reopen": reopen_pairs}
