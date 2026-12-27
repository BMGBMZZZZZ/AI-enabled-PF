"""独立核对单相补测。先对照启动前的端口预测，另用实测相量核对母联合流和各相平衡。"""
from collections import Counter, defaultdict
import cmath
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import (KEYS, OUT, PF, breakdown, collect, current, digest, dump, inputs, loadflow, neutral,
                         read, read_csv, require, unique, write)
from ground_plan import CASES_TO_OBSERVE, attributes, connected
from operating import dispatch

REVISION = "d5c35c21dfd714950eecb955fef448e64495c1de"
FROZEN = "b40f53da60adf5fc172ddeab096db434b250c3e57884d854e1b51c36e4ca1063"
PREDICTED = {"ia_ka": "Ikss:A", "ib_phase_ka": "Ikss:B", "ic_ka": "Ikss:C",
             "ip_a_ka": "ip:A", "ik_a_ka": "Ik:A", "ith_a_ka": "Ith:A"}
INITIAL = dict(zip("ABC", ("ia_ka", "ib_phase_ka", "ic_ka"), strict=True))


def repeated(rows, tests):
    batches = collect(rows, tests)
    require(tuple(batches) == CASES_TO_OBSERVE, "单相补测工况或顺序不同")
    baseline = {k: unique(read_csv(PF/(k+".csv")), v) for k,v in KEYS.items()}
    result = {}
    counts = Counter()
    for cid, (lf, *sc) in batches.items():
        case = tests[cid]
        d = neutral.network(cid[:3])
        groups, alive, branches = breakdown(d, case)
        plan, = [r for r in rows if r["event"] == "plan" and r["case"]["case_id"] == cid]
        require(plan["run"] == "ground" and [list(s["keys"]) for s in sc] == plan["keys"], "补测计划不符")
        dispatch(d, case, rows, plan, fault_types={"1ph_g"})
        records = loadflow(cid, d, lf, groups, alive, branches, {})
        for point in sc:
            loc, fault = point["keys"]
            row, phases = current(cid, case, point, groups)
            require(fault == "1ph_g" and phases["A"] > 0 and phases["B"] == phases["C"] == 0, "故障相别不符")
            records.append(row)
            result[cid,loc] = (point, connected(d, case, loc))
        for kind, row, ref, _ in records:
            key = tuple(row[k] for k in KEYS[kind].split())
            require({k:str(v) for k,v in row.items()} == baseline[kind][key], "补测和基准不同："+ref)
            counts[kind] += 1
    return result, counts


def fields(meta, raw, cid, loc, n, port, paths, ports, network):
    require(meta["event"] == "ground_channel" and raw["event"] == "ground_fields" and
            (meta["case_id"],meta["location"],meta["element"],meta["port"]) == (cid,loc,n,port),
            "工况或端口顺序有变化")
    cls, obj = raw["obj"]
    require(obj == n and meta["path"] == paths[n] and ("\\AIPF_"+network+".IntPrj\\") in paths[n]
            and paths[n].endswith("\\"+n+"."+cls), "端口对象或工程有变化")
    if port:
        p = ports[network,n,port]
        require(p["pf_class"] == cls and p["bus"] == loc and paths[p["cubicle"]] == meta["cubicle"]
                and meta["cubicle"].endswith("\\"+loc+".ElmTerm\\"+p["cubicle"]+".StaCubic"), "端口侧不符")
    else:
        require(n == loc and cls == "ElmTerm" and not meta["cubicle"], "故障母线不符")
    wanted = attributes(port)
    require(raw["fields"].keys() == wanted.keys(), "分相观察不全")
    data = dict(pf_class=cls, element=n, port=port, port_ref=meta["ref"], measurement_ref=raw["ref"])
    missing = []
    for key, unit in wanted.items():
        tag = key.split(":")[1]+":"+key.split(":")[-1]
        field = raw["fields"][key]
        if field is None:
            data[tag] = ""
            missing.append(key)
            continue
        v = field["value"]
        require(field["description"] and field["unit"].strip() == unit and math.isfinite(v)
                and (unit == "deg" or v >= 0), "电流或单位异常："+raw["ref"])
        data[tag] = v
    return data, missing


def observations(rows, tests, expected):
    ports = unique(read_csv(OUT/"ports.csv"), "network element port")
    points = {}
    active = None
    for i, r in enumerate(rows):
        if r["event"] == "inventory":
            paths = r["paths"]
        if r["event"] == "ground_ports":
            require(active is None, "上一故障尚未结束")
            active = cid,loc = r["case_id"], r["location"]
            point, plan = expected[active]
            require(active not in points and r["ports"] == list(map(list, plan)) and
                    r["line"] < point["solve"]["line"], "测量端口或求解次序不同")
        if r["event"] != "sc_results":
            continue
        require(active and point["events"]["sc_results"] == [r], "测量没有唯一的故障上下文")
        requests = [(loc,""), *plan]
        measured, missing = [], {}
        for j, (n,p) in enumerate(requests):
            meta, raw = rows[i+1+2*j:i+3+2*j]
            values, missing[n] = fields(meta, raw, cid, loc, n, p, paths, ports, tests[cid]["network"])
            measured.append(values)
        end = rows[i+1+2*len(requests)]
        require(end["event"] == "ground_read" and (end["case_id"],end["location"]) == active
                and end["valid"] == 1 and end["missing"] == missing, "现场可见性或有效性不符")
        bus, *branches = measured
        require(not missing[loc] and all(bus[k] == point["measure"]["ElmTerm",loc,"m:"+k][0]["value"]
                for k in PREDICTED.values()), "本次母线两次读数不符")
        points[active] = bus, branches
        active = None
    finish, = [r for r in rows if r["event"] == "ground_complete"]
    require(active is None and list(points) == list(expected) and tuple(finish["cases"]) == CASES_TO_OBSERVE
            and finish["points"] == len(points) == 23 and finish["ports"] == sum(len(v) for b,v in points.values()) == 44
            and all(sum(x["event"] == k for x in rows) == 67 for k in ("ground_channel","ground_fields"))
            and sum(x["event"] == "ground_read" for x in rows) == len(points), "现场记录覆盖变化")
    return points


def compare(points, plan):
    records = []
    checks = defaultdict(Counter)
    for (cid,loc), (bus, rows) in points.items():
        for r in rows:
            key = cid,loc,r["element"],r["port"]
            prediction = plan[key]
            require(prediction["plan_line"] == len(records)+2, "端口预测次序不符")
            result = dict(case_id=cid,location=loc,element=r["element"],port=r["port"],pf_class=r["pf_class"],
                          route=prediction["route"],plan_line=prediction["plan_line"])
            for k, channel in PREDICTED.items():
                model, value = float(prediction[k]), r[channel]
                limit = 1e-6*abs(model) if model else 1e-9
                diff, verdict = "", "未评估"
                if value != "":
                    diff = value-model
                    verdict = "相符" if abs(diff) <= limit else "不符"
                checks[k][verdict] += 1
                result.update({"model_"+k:model, "pf_"+k:value, "delta_"+k:diff, "limit_"+k:limit, "check_"+k:verdict})
            result.update(measurement_ref=r["measurement_ref"], port_ref=r["port_ref"], bus_ref=bus["measurement_ref"])
            records.append(result)
    require(len(records) == len(plan), "有预测行未经核对")
    write(OUT/"ground-test.csv", records)
    return dict(checks), sum(checks.values(), Counter()), {
        k:max((abs(r["delta_"+k]) for r in records if r["delta_"+k] != ""), default=None) for k in PREDICTED}


def vectors(points, plan):
    """只计算有实测值的相量；零电流的相角不参与误差统计。"""
    models = unique(read_csv(OUT/"ground.csv"), "case_id location")
    phases, totals = [], []
    for (cid,loc), (bus, paths) in points.items():
        base = models[cid,loc]
        split = base["split"] == "True"
        check = dict(case_id=cid,location=loc,split=split,ports=len(paths),bus_a_ka=bus["Ikss:A"],
                     bus_a_deg=bus["phii:A"],model_a_deg=base["model_deg"],
                     angle_error_deg=math.remainder(bus["phii:A"]-float(base["model_deg"]),360))
        for ph, column in INITIAL.items():
            phase = ph.lower()
            total = 0j
            for r in paths:
                p = plan[cid,loc,r["element"],r["port"]]
                i, deg = r["Ikss:"+ph], r["phii:"+ph]
                require(i != "" and deg != "" and r["pf_class"] in ("ElmCoup","ElmTr2","ElmLne","ElmAsm"),
                        "分相相量核查缺通道或方向约定")
                vector = -cmath.rect(i, math.radians(deg))
                total += vector
                model = float(p[column])
                angle = p["rel_"+phase+"_deg"]
                rel = math.remainder(deg+180-bus["phii:A"],360) if i else ""
                difference = math.remainder(rel-float(angle),360) if i and angle != "" else ""
                predicted = cmath.rect(model, math.radians(float(angle)+float(base["model_deg"]))) if model else 0j
                phases.append(dict(case_id=cid,location=loc,element=r["element"],port=r["port"],phase=ph,
                                   pf_ka=i,raw_deg=deg,sign_into_bus=-1,bus_a_deg=bus["phii:A"],relative_deg=rel,
                                   model_ka=model,model_relative_deg=angle,relative_error_deg=difference,
                                   vector_error_ka=abs(vector-predicted),plan_line=p["plan_line"],
                                   measurement_ref=r["measurement_ref"]))
            actual = cmath.rect(bus["Ikss:"+ph], math.radians(bus["phii:"+ph]))
            check.update({"sum_"+phase+"_ka":abs(total), "kcl_"+phase+"_ka":abs(total-actual)})
        peak = sum(r["ip:A"] for r in paths)
        check.update(sum_peak_ka=peak,bus_peak_ka=bus["ip:A"],sum_minus_bus_peak_ka=peak-bus["ip:A"],
                     bus_ith_ka=bus["Ith:A"],bus_ref=bus["measurement_ref"],
                     port_refs=";".join(r["measurement_ref"] for r in paths))
        totals.append(check)
    write(OUT/"ground-vectors.csv", phases)
    write(OUT/"ground-totals.csv", totals)
    known = [r for r in phases if r["relative_error_deg"] != ""]
    return dict(phase_rows=len(phases), nonzero_angle_pairs=len(known),
                max_relative_angle_error_deg=max(abs(r["relative_error_deg"]) for r in known),
                max_bus_angle_error_deg=max(abs(t["angle_error_deg"]) for t in totals),
                max_port_vector_error_ka=max(r["vector_error_ka"] for r in phases),
                max_kcl_ka={p:max(t["kcl_"+p+"_ka"] for t in totals) for p in "abc"},
                max_abs_peak_sum_minus_bus_ka={s:max(abs(t["sum_minus_bus_peak_ka"]) for t in totals if t["split"]==v)
                                              for s,v in (("split",True),("common",False))})


def run():
    rows = read(7, "ground")
    file = OUT/"ground-plan.csv"
    require(rows[0]["revision"] == REVISION and digest(file) == FROZEN, "启动版本或预报摘要不符")
    plan = unique((dict(r,plan_line=i) for i,r in enumerate(read_csv(file),2)), "case_id location element port")
    tests = inputs()
    expected, counts = repeated(rows, tests)
    points = observations(rows, tests, expected)
    checks, all_values, error = compare(points, plan)
    extra = vectors(points, plan)
    summary = dict(revision=REVISION, plan_sha256_lf=FROZEN, cases=len(CASES_TO_OBSERVE),
                   points=len(points), ports=len(plan), repeated_rows=counts, predictions=all_values.total(),
                   verdicts=all_values, checks=checks, max_abs_ka=error, vectors=extra)
    dump(OUT/"ground-test.json", summary)
    print(summary)


if __name__ == "__main__":
    run()
