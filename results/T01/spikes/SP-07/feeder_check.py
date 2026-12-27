"""逐一核对预先登记的热效应假设。保留未命中和测量缺口，不筛掉不利结果。"""
from collections import Counter, defaultdict
import cmath
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import (KEYS, OUT, PF, breakdown, collect, current, digest, dump, inputs, loadflow,
                         neutral, read, read_csv, require, unique, write)
from heat_plan import TEST_CASES, incident
from operating import dispatch
from sequence import thermal_m
from thermal import mean_square

OBSERVED = {"initial_ka":"Ikss", "peak_ka":"ip", "steady_ka":"Ik", "ith_ka":"Ith",
            "angle_deg":"phii", "rx":"RtoX"}
PREDICTED = ("initial_ka", "steady_ka", "ith_ka", "ith_over_initial")


def repeated(rows, tests):
    """用补测批次自己的原始量、选项和窗口重建结果，逐行与主表比对。"""
    batches = collect(rows, tests)
    tables = {k:unique(read_csv(PF/(k+".csv")), v) for k, v in KEYS.items()}
    require(tuple(batches) == TEST_CASES, "热效应补测工况顺序有变化")
    expected = {}
    counts = Counter()
    for cid, (lf, *sc) in batches.items():
        case = tests[cid]
        d = neutral.network(cid[:3])
        groups, alive, branches = breakdown(d, case)
        plan = [k for k in neutral.faults(d, case) if k[1] == "3ph"]
        require([p["keys"] for p in sc] == plan, "补测故障位置不符")
        record, = [r for r in rows if r["event"] == "plan" and r["case"]["case_id"] == cid]
        require(record["keys"] == list(map(list,plan)) and record["run"] == "heat", "补测计划有变化")
        dispatch(d, case, rows, record, fault_types={"3ph"})
        generated = loadflow(cid, d, lf, groups, alive, branches, {})
        for p in sc:
            generated.append(current(cid, case, p, groups)[0])
            loc = p["keys"][0]
            expected[cid, loc] = (incident(d, case, loc), p)
        for name, row, ref, _ in generated:
            key = tuple(row[k] for k in KEYS[name].split())
            require({k:str(v) for k,v in row.items()} == tables[name][key], "与基准不同："+ref)
            counts[name] += 1
    return expected, counts


def measure(meta, reading, ports, paths, tests):
    cid, loc, name, port = (meta[k] for k in ("case_id","location","element","port"))
    cls, obj = reading["obj"]
    require(obj == name and meta["path"] == paths[name] and paths[name].endswith("\\"+name+"."+cls)
            and ("\\AIPF_"+tests[cid]["network"]+".IntPrj\\") in paths[name], "补测工程或对象错位")
    if port:
        item = ports[tests[cid]["network"], name, port]
        require(item["pf_class"] == cls and item["bus"] == loc and paths[item["cubicle"]] == meta["cubicle"]
                and meta["cubicle"].endswith("\\"+loc+".ElmTerm\\"+item["cubicle"]+".StaCubic"),
                "补测端口或间隔不符")
    else:
        require(cls == "ElmTerm" and loc == name and not meta["cubicle"], "故障母线身份有误")
    result = dict(pf_class=cls)
    missing = []
    require(len(reading["fields"]) == len(OBSERVED), "补测字段数不符")
    for key, var in OBSERVED.items():
        attr = "m:"+var+(":"+port if port else "")
        entry = reading["fields"][attr]
        if entry is None:
            result[key] = ""
            missing.append(attr)
            continue
        unit = {"rx":"", "angle_deg":"deg"}.get(key, "kA")
        value = entry["value"]
        require(entry["description"] and entry["unit"].strip() == unit and math.isfinite(value)
                and (unit != "kA" or value >= 0), "补测量或单位不符："+reading["ref"])
        result[key] = value
    result["ith_over_initial"] = (result["ith_ka"]/result["initial_ka"]
                                  if result["initial_ka"] and result["ith_ka"] != "" else "")
    result.update(missing=";".join(missing), measurement_ref=reading["ref"], port_ref=meta["ref"])
    return result, missing


def observations(rows, expected, tests):
    ports = unique(read_csv(OUT/"ports.csv"), "network element port")
    points = {}
    active = None
    for i, row in enumerate(rows):
        event = row["event"]
        if event == "inventory":
            paths = row["paths"]
        if event == "heat_ports":
            require(active is None, "上一故障的端口未核对")
            active = row["case_id"], row["location"]
            require(active not in points and row["ports"] == expected[active][0], "实测端口计划不符")
        if event != "sc_results":
            continue
        cid, loc = active
        requested, p = expected[active]
        require(p["events"]["sc_results"] == [row], "与当次求解不对应")
        requests = [dict(element=loc, port="", sources=[]), *requested]
        entries, missing = [], {}
        for j, item in enumerate(requests):
            meta, raw = rows[i+1+2*j:i+3+2*j]
            require(meta["event"] == "heat_channel" and raw["event"] == "heat_fields" and
                    (meta["case_id"], meta["location"]) == active and all(meta[k] == v for k,v in item.items()),
                    "端口测量顺序或来源不同")
            value, missing[item["element"]] = measure(meta, raw, ports, paths, tests)
            entries.append(dict(**item, **value))
        end = rows[i+1+2*len(requests)]
        require(end["event"] == "heat_read" and end["valid"] == 1 and end["missing"] == missing
                and (end["case_id"], end["location"]) == active, "补测未闭合")
        bus, *branches = entries
        require(all(bus[k] == row["row"][OBSERVED[k].lower()+"_ka"] for k in OBSERVED if k.endswith("_ka")),
                "母线电流与本次命令值不同")
        points[active] = (bus, branches)
        active = None
    finish, = [r for r in rows if r["event"]=="heat_complete"]
    count = sum(len(b) for a,b in points.values())
    require(active is None and list(points) == list(expected) and tuple(finish["cases"]) == TEST_CASES and
            finish["points"] == len(points) == 30 and finish["ports"] == count == 47 and
            all(count+len(points) == sum(r["event"]==e for r in rows) for e in ("heat_channel","heat_fields")) and
            sum(r["event"]=="heat_read" for r in rows) == len(points),
            "补测覆盖不全")
    return points


def compare_ports(points, plan):
    detailed, totals = [], []
    checks = defaultdict(Counter)
    for (cid,loc), (bus, branches) in points.items():
        routes = set()
        for obj in branches:
            r = plan[cid,loc,obj["element"],obj["port"]]
            routes.add(r["route"])
            require(r["sources"] == ";".join(obj["sources"]) and r["plan_line"] == len(detailed)+2,
                    "来路或端口次序与事前记录不符")
            evaluated = {}
            for key in PREDICTED:
                given, actual = r["predicted_"+key], obj[key]
                diff, verdict = "", "未预测"
                if given != "":
                    if actual == "":
                        verdict = "未评估"
                    else:
                        forecast = float(given)
                        diff = actual-forecast
                        limit = 1e-6*abs(forecast) if forecast else 1e-9
                        verdict = "相符" if abs(diff) <= limit else "不符"
                checks[key][verdict] += 1
                evaluated.update({"delta_"+key:diff, "check_"+key:verdict})
            detailed.append(dict(**r, **{k:v for k,v in obj.items() if k not in r}, **evaluated,
                                 bus_ref=bus["measurement_ref"]))
        route, = routes
        common = route == "共同等值"
        sums = {}
        for key in ("initial_ka", "peak_ka", "steady_ka", "ith_ka"):
            total = sum(x[key] for x in branches) if all(x[key] != "" for x in branches) else ""
            sums["bus_"+key] = bus[key]
            sums["sum_"+key] = total
            sums["sum_minus_bus_"+key] = total-bus[key] if total != "" else ""
        totals.append(dict(case_id=cid, location=loc, route=route, ports=len(branches), **sums,
                           common=common, bus_ref=bus["measurement_ref"],
                           branch_refs=";".join(x["measurement_ref"] for x in branches)))
    require(len(detailed) == len(plan) == 47, "端口数不同")
    return detailed, totals, dict(checks)


def mechanisms(points, plan, totals):
    """补测后另行核对：端口相量和、等比例分配、可分来路的峰值与交流项。"""
    def phasor(x):
        return cmath.rect(x["initial_ka"], math.radians(x["angle_deg"]))

    checks = []
    parts = unique(read_csv(OUT/"heat-parts.csv"),"case_id location fault_type source")
    thermal = unique(read_csv(OUT/"thermal.csv"),"case_id location fault_type")
    seq = unique(read_csv(OUT/"sequence.csv"),"case_id location fault_type")
    for ((cid,loc), (terminal, paths)), t in zip(points.items(),totals,strict=True):
        require(t["case_id"] == cid and t["location"] == loc, "补测汇总错位")
        key = cid,loc,"3ph"
        prior, z = thermal[key], seq[key]
        expected_rx = float(prior["pf_rx_model"])
        if prior["pf_rx_measured"]:
            require(float(prior["pf_rx_measured"]) == terminal["rx"], "前后两批母线峰值 R/X 不一致")
        angle = -math.degrees(math.atan2(float(z["z1_x_ohm"]),float(z["z1_r_ohm"])))
        require(terminal["initial_ka"]>0 and not terminal["missing"] and prior["branch_model"] == t["route"],
                "母线诊断量不全或分路口径不同")
        hz = neutral.network(cid[:3])["f_hz"]
        total = 0j
        for path in paths:
            choice = plan[cid,loc,path["element"],path["port"]]
            direct = choice["route"] != "共同等值"
            # 正方向统一指向故障母线。电动机按负荷方向报告，发电机按送出方向报告。
            sign = {"ElmAsm":-1, "ElmLne":-1, "ElmTr2":-1, "ElmTr3":-1, "ElmGenstat":1, "ElmSym":1}[path["pf_class"]]
            require(path["initial_ka"]>0 and path["missing"] == "m:RtoX:"+path["port"],
                    "端口可见性与本次封存样本不符")
            total += sign*phasor(path)
            initial, steady = path["initial_ka"], path["steady_ka"]
            fraction = initial/terminal["initial_ka"]
            k = path["peak_ka"]/math.sqrt(2)/initial
            rx, m, n, trial = "", "", "", ""
            ip, rx_model = "", ""
            if direct:
                source, = path["sources"]
                record = parts.get(key+(source,)) or parts[key+("equivalent",)]
                require(record["model"] == choice["model"] and record["initial_ka"] == choice["predicted_initial_ka"],
                        "来路模型与封存预测错位")
                ip = math.sqrt(2)*float(record["kappa"] or 1)*float(record["initial_ka"])
            if direct and choice["model"] != "另加变流器":
                require(1.02 < k < 2, "分路 κ 反推范围异常")
                rx = -math.log((k-1.02)/.98)/3
                rx_model = -math.log((float(record["kappa"])-1.02)/.98)/3
                m = thermal_m(k, hz, 1.)
                n = path["ith_over_initial"]**2-m
                trial = 0. if not steady else 1. if initial/steady < 1.25 else mean_square(initial/steady, 1.)
            checks.append(dict(case_id=cid,location=loc,element=path["element"],port=path["port"],
                               route=choice["route"],model=choice["model"],sign_into_bus=sign,
                               fraction_of_bus_initial=fraction,steady_minus_proportional_ka=steady-fraction*terminal["steady_ka"],
                               ith_minus_proportional_ka=path["ith_ka"]-fraction*terminal["ith_ka"],
                               kappa_from_peak=k,rx_inferred=rx,rx_model=rx_model,
                               rx_residual=rx-rx_model if rx != "" else "",ip_model_ka=ip,
                               ip_residual_ka=path["peak_ka"]-ip if ip != "" else "",
                               m_from_peak=m,n_inferred=n,n_trial=trial,
                               n_residual=n-trial if n != "" else "",plan_line=choice["plan_line"],
                               measurement_ref=path["measurement_ref"]))
        t.update(bus_deg=terminal["angle_deg"], impedance_prediction_deg=angle,
                 angle_residual_deg=math.remainder(terminal["angle_deg"]-angle,360),
                 bus_peak_rx=terminal["rx"], model_peak_rx=expected_rx, previous_rx_ref=prior["rx_ref"],
                 bus_rx_residual=terminal["rx"]-expected_rx, vector_sum_ka=abs(total),
                 vector_sum_deg=math.degrees(cmath.phase(total)),vector_error_ka=abs(total-phasor(terminal)))
    common = [x for x in checks if x["route"] == "共同等值"]
    separate = [t for t in totals if not t["common"] and t["ports"] > 1]
    n_rows = [x for x in checks if x["n_residual"] != ""]
    ip_rows = [x for x in checks if x["ip_residual_ka"] != ""]
    write(OUT/"feeder-physics.csv", checks)
    return dict(max_vector_error_ka=max(x["vector_error_ka"] for x in totals),
                max_abs_angle_deg=max(abs(x["angle_residual_deg"]) for x in totals),
                prior_bus_rx_equal=sum(bool(x["previous_rx_ref"]) for x in totals),
                max_abs_bus_rx=max(abs(x["bus_rx_residual"]) for x in totals),
                direct_ip=len(ip_rows), max_abs_ip_residual_ka=max(abs(x["ip_residual_ka"]) for x in ip_rows),
                max_abs_inferred_rx_residual=max(abs(x["rx_residual"]) for x in n_rows),
                common_ports=len(common), common_multiple_ports=sum(t["ports"] > 1 and t["common"] for t in totals),
                common_max_abs_ka={k:max(abs(x[k+"_minus_proportional_ka"]) for x in common) for k in ("steady","ith")},
                separate_multiple_ports=len(separate),
                separate_max_abs_sum_minus_bus_ka={k:max(abs(x["sum_minus_bus_"+k+"_ka"]) for x in separate)
                                                  for k in ("initial","steady","ith","peak")},
                direct_n=len(n_rows), max_abs_n_residual=max(abs(x["n_residual"]) for x in n_rows))


def run():
    tests = inputs()
    rows = read(7, "feeders")
    file = OUT/"heat-plan.csv"
    require(rows[0]["revision"] == "c35dc99f0aa1fc96b0834c2d311dd03523e675ae" and
            digest(file) == "40548a50f83ac77513574f68fb19736f08046e6caca0f5596c4aff938a0c531c",
            "须核对补测前封存的计划及执行版本")
    plan = unique((dict(x, plan_line=i) for i,x in enumerate(read_csv(file), 2)), "case_id location element port")
    expected, counts = repeated(rows, tests)
    points = observations(rows, expected, tests)
    items, totals, checks = compare_ports(points, plan)
    extra = mechanisms(points, plan, totals)
    write(OUT/"feeder-test.csv", items)
    write(OUT/"feeder-totals.csv", totals)
    summary = dict(revision=rows[0]["revision"], plan_sha256_lf=digest(file), cases=len(TEST_CASES),
                   repeated_rows=counts, points=len(totals), ports=len(items), checks=checks, additional_checks=extra,
                   missing=Counter(k for x in items for k in x["missing"].split(";") if k),
                   max_abs={k:max((abs(x["delta_"+k]) for x in items if x["delta_"+k] != ""),default=None)
                            for k in PREDICTED})
    dump(OUT/"feeder-test.json", summary)
    print(summary)


if __name__ == "__main__":
    run()
