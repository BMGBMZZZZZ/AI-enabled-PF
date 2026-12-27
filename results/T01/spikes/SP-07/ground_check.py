"""独立核对单相补测。先对照启动前的端口预测，另用实测相量核对母联合流和各相平衡。"""
from collections import Counter, defaultdict
import cmath
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import (KEYS, OUT, PF, SOURCES, breakdown, collect, current, digest, dump, inputs, loadflow,
                         neutral, read, read_csv, require, same, unique, write)
from ground import predictions, zero_ports
from ground_plan import CASES_TO_OBSERVE, attributes, connected
import mapping
from operating import dispatch
from sequence import bus_matrix, thermal_m

REVISION = "d5c35c21dfd714950eecb955fef448e64495c1de"
FROZEN = "b40f53da60adf5fc172ddeab096db434b250c3e57884d854e1b51c36e4ca1063"
PREDICTED = {"ia_ka": "Ikss:A", "ib_phase_ka": "Ikss:B", "ic_ka": "Ikss:C",
             "ip_a_ka": "ip:A", "ik_a_ka": "Ik:A", "ith_a_ka": "Ith:A"}
INITIAL = dict(zip("ABC", ("ia_ka", "ib_phase_ka", "ic_ka"), strict=True))
# 从 field-checks.csv 反查实际端口网络。属性和单位在换算前核对，空单位只用于无量纲比值。
ZERO_FIELDS = {
    "network":{"f_hz":("frnom","Hz")},
    "buses":{"un_kv":("uknom","kV")},
    "lines":{"km":("dline","km")},
    "line_types":{"r0":("rline0","Ohm/km"),"x0":("xline0","Ohm/km"),
                  "c0_nf":("cline0","uF/km"),"end_temp_c":("rtemp","degC")},
    "trafo_types":{"sn_mva":("strn","MVA"),"lv_kv":("utrn_l","kV"),"uk_pct":("uktr","%"),
                   "ukr_pct":("pcutr strn","kW;MVA"),"uk0_pct":("uk0tr","%"),"ukr0_pct":("ur0tr","%")},
    "ext_grids":{"sk_max_mva":("snss","MVA"),"rx_max":("rntxn",""),"x0x1_max":("x0tx1",""),
                 "r0x0_max":("r0tx0",""),"sk_min_mva":("snssmin","MVA"),"rx_min":("rntxnmin",""),
                 "x0x1_min":("x0tx1min",""),"r0x0_min":("r0tx0min","")},
}


def fault_context(rows, point, network, worker):
    """将一次求解绑定到最近的工程盘点、算例命令、故障对象及该批测量。"""
    solve = point["solve"]
    i = solve["line"]-1
    loc, _ = point["keys"]
    fault, opt = rows[i-3:i-1]
    inv = next((x for x in reversed(rows[:i]) if x["event"] in ("context","deactivated","inventory")),None)
    require(inv and inv["event"]=="inventory" and inv["reciprocal"] is True and inv["scenario"] is None
            and inv.get("network",network)==network and same(inv["pid"],worker), "配对故障缺同工程的对象盘点")
    paths = inv["paths"]
    prefix = "<REDACTED>\\AIPF_"+network+".IntPrj\\"
    require(all(paths[k].startswith(prefix) for k in ("case","grid")) and paths["case"].endswith(".IntCase")
            and paths["grid"].endswith(".ElmNet") and paths["sc"]==paths["case"]+"\\"+".".join(reversed(opt["command"]))
            and fault["event"]=="fault" and fault["path"]==paths[loc]==paths["grid"]+"\\"+loc+".ElmTerm",
            "配对故障的算例、命令或母线路径不同")
    result, = point["events"]["sc_results"]
    require(solve["line"]<result["line"] and all(same(x["pid"],worker) for x in rows[i-3:result["line"]])
            and same(point["options"]["Tk"]["readback"],1.)
            and all(name==loc and item["description"] and type(item["value"]) is float
                    and solve["line"]<int(ref.rsplit(":",1)[1])<result["line"]
                    for (cls,name,_),(item,ref) in point["measure"].items() if cls=="ElmTerm"),
            "配对故障的测量进程、持续时间或取量不同："+result["ref"])


def repeated(rows, tests):
    batches = collect(rows, tests)
    job, = [r for r in rows if r["event"]=="exit"]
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
            fault_context(rows,point,case["network"],job["worker"])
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
            and paths[n]==paths["grid"]+"\\"+n+"."+cls, "端口对象或工程有变化")
    if port:
        p = ports[network,n,port]
        require(p["pf_class"] == cls and p["bus"] == loc and p["cubicle"]==n+"_"+port
                and paths[p["cubicle"]] == meta["cubicle"]==paths[loc]+"\\"+p["cubicle"]+".StaCubic",
                "端口侧不符")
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
        require(field["description"] and field["unit"].strip() == unit and type(v) is float and math.isfinite(v)
                and (unit == "deg" or v >= 0), "电流或单位异常："+raw["ref"])
        data[tag] = v
    return data, missing


def observations(rows, tests, expected):
    ports = unique(read_csv(OUT/"ports.csv"), "network element port")
    job, = [r for r in rows if r["event"]=="exit"]
    points = {}
    active = network = None
    for i, r in enumerate(rows):
        if r["event"].startswith("ground_") or r["event"] in ("inventory","solve","sc_results"):
            require(same(r["pid"],job["worker"]), "单相补测跨工作进程："+r["ref"])
        if r["event"]=="deactivated":
            network = None
        if r["event"] == "inventory":
            require(network is active is None and r["scenario"] is None and r["reciprocal"] is True
                    and r["built"] is False, "单相补测工程或间隔核对不同")
            network = r["network"]
            paths = r["paths"]
        if r["event"] == "ground_ports":
            require(active is None, "上一故障尚未结束")
            active = cid,loc = r["case_id"], r["location"]
            point, plan = expected[active]
            require(active not in points and tests[cid]["network"]==network and r["ports"] == list(map(list, plan)) and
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
        # 只复核本版原件。缺失清单与实测同时改动时，仍需识别新增、遗漏或填零。
        absent = {n:["m:"+v+":"+p+":A" for v in ("Ik","Ith")] if p else [] for n,p in requests}
        require(end["event"] == "ground_read" and (end["case_id"],end["location"]) == active
                and type(end["valid"]) is int and end["valid"] == 1 and end["missing"] == missing == absent,
                "现场可见性或有效性不符")
        bus, *branches = measured
        require(not missing[loc] and all(same(bus[k],point["measure"]["ElmTerm",loc,"m:"+k][0]["value"])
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


def paired_faults(tests, models):
    """从主表原始批次核对同工况、同母线、同方式的三相与单相读数，不使用补测值代替。"""
    wanted = {(cid,b,kind,method,mode) for cid,b,_,method,mode in models for kind in ("1ph_g","3ph")}
    table = unique(read_csv(PF/"sc_results.csv"), KEYS["sc_results"])
    lines = {key:str(i) for i,key in enumerate(table,2)}
    origins = unique(read_csv(OUT/"provenance.csv"),"kind key")
    pairs = {}
    for number,stage in SOURCES:
        raw = read(number,stage)
        job, = [r for r in raw if r["event"]=="exit"]
        for cid, (_, *events) in collect(raw,tests).items():
            case = tests[cid]
            groups = neutral.islands(neutral.network(case["network"].split("_",1)[0]),case)
            for point in events:
                key = (cid,*point["keys"],case["sc_method"],case["sc_minmax"])
                if key not in wanted:
                    continue
                fault_context(raw,point,case["network"],job["worker"])
                (_, row, ref, _), phases = current(cid,case,point,groups)
                origin = origins.get(("短路","|".join(key)))
                require(all(type(row[c]) is float and row[c]>0 for c in ("ikss_ka","ip_ka","ith_ka")),
                        "配对故障缺非零初始、峰值或热等效电流："+ref)
                require(key not in pairs and {k:str(v) for k,v in row.items()}==table.get(key) and origin
                        and (origin["result_ref"],origin["output_line"])==(ref,lines[key]) and row["confidence"]=="B"
                        and (not phases or phases["A"]==row["ikss_ka"]>0 and phases["B"]==phases["C"]==0),
                        "单相与三相配对的主表、选相或原始行不符")
                pairs[key] = row,ref
    require(set(pairs)==wanted and len(pairs)==80, "单相与三相配对不完整")
    return pairs


def zero_networks(names):
    """只替换零序分流所需的数值。原始中立文件、正序分流和已登记的预测均不动。"""
    original = read_csv(OUT/"field-checks.csv")
    field_lines = unique((dict(r,line=i) for i,r in enumerate(original,2)), "network section name field")
    opened = mapping.by_project(mapping.REOPEN)
    networks, refs = {}, {}
    for net in sorted(names):
        d = neutral.network(net.split("_",1)[0])
        rows = opened[net]
        inv, = [r for r in rows if r["event"]=="inventory"]
        grid, = [r for r in rows if r["event"]=="grid_identity"]
        observed, summary = mapping.field_rows(d,rows,inv,mapping.read_values(rows))
        require(inv["network"]==summary["network"]==net and inv["built"] is False and inv["reciprocal"] is True
                and inv["scenario"] is None and inv["paths"]["grid"]==grid["target"] and grid["unique"] is True
                and same(grid["matches_project_folder_active"],[1,1,1])
                and inv["paths"]["case"]==rows[0]["case_path"] and grid["line"]<inv["line"]<summary["line"]
                and all(same(r["pid"],inv["pid"]) for r in rows)
                and all(inv["line"]<r["line"]<summary["line"] for r in rows
                        if r["event"] in ("stored","comparison","annotation")),
                "零序参数未对应同一重开工程及回读区间")
        values = unique(observed,"section name field")
        sources = []
        for section,name,obj in [("network",net,d),*mapping.objects(d)]:
            for k,(attrs,units) in ZERO_FIELDS.get(section,{}).items():
                item = values[section,name,k]
                saved = field_lines.get((net,section,name,k))
                cls = "ElmNet" if section=="network" else mapping.CLASSES[section]
                require(saved and saved==dict(item,line=saved["line"]) and item["result"]=="相符"
                        and item["stored_ref"] and (item["pf_class"],item["attributes"],item["units"])==(cls,attrs,units),
                        "零序复核的回读及换算依据不同："+net+"."+name+"."+k)
                v = json.loads(item["actual"])
                require(type(v) is float and math.isfinite(v), "零序回读类型不同："+item["ref"])
                obj[k] = v
                sources.append(saved["line"])
        networks[net] = d
        refs[net] = sorted(sources)
    return networks, refs


def zero_fractions(d, case, loc):
    area, = [g for g in neutral.islands(d,case) if loc in g["buses"]]
    un = {x["name"]:x["un_kv"] for x in d["buses"]}
    idx,z0,_ = bus_matrix(d,case,area,zero=True)
    parts,_ = zero_ports(d,case,area,idx,z0,loc,un)
    return parts


def radial_zero(d, case, loc):
    """用 Ω、S 从末端向故障点逐段合并。与节点矩阵法共用输入和物理假设，单独检验分流计算。"""
    off, switched = neutral.state(d,case)
    opened = {(q["element"],q["bus"]) for q in d["switches"]
              if q["kind"]!="bus_bus" and not switched[q["name"]]}
    u = {x["name"]:x["un_kv"] for x in d["buses"]}
    mode = case["sc_minmax"]
    minimum = mode=="min"
    shunt, edges = defaultdict(dict), defaultdict(list)
    for x in d["ext_grids"]:
        n,b = x["name"],x["bus"]
        if n in off or (n,b) in opened:
            continue
        require(u[b]>1, "仅校核中压及以上外网的零序阻抗")
        z1 = (1. if minimum else 1.10)*u[b]**2/x["sk_"+mode+"_mva"]
        x0 = z1*x["x0x1_"+mode]/math.sqrt(1+x["rx_"+mode]**2)
        shunt[b][n] = 1/complex(x0*x["r0x0_"+mode],x0)
    for x in d["trafos"]:
        n,a,b = x["name"],x["hv"],x["lv"]
        if n in off or (n,a) in opened or (n,b) in opened:
            continue
        t = d["trafo_types"][x["type"]]
        require((t["vector"],t["lv_neutral"])==("Dyn11","solid"), "径向零序复核只含 Dyn11 低压侧直接接地")
        xt = math.sqrt(t["uk_pct"]**2-t["ukr_pct"]**2)/100
        kt = 1. if minimum else .95*1.10/(1+.6*xt)
        r = t["ukr0_pct"]
        z = complex(r,math.sqrt(t["uk0_pct"]**2-r*r))*kt*t["lv_kv"]**2/(100*t["sn_mva"])
        shunt[b][n] = 1/z
    for x in d["lines"]:
        n,a,b = x["name"],x["frm"],x["to"]
        if n in off:
            continue
        t = d["line_types"][x["type"]]
        r = t["r0"]*(1+.004*(t["end_temp_c"]-20) if minimum else 1.)
        z = complex(r,t["x0"])*x["km"]
        h = 1j*math.pi*d["f_hz"]*t["c0_nf"]*x["km"]*1e-9
        for near,far in ((a,b),(b,a)):
            if (n,near) not in opened:
                edges[near].append((n,None if (n,far) in opened else far,z,h))
    for q in d["switches"]:
        if q["kind"]=="bus_bus" and switched[q["name"]]:
            a,b = q["bus"],q["element"]
            edges[a].append((q["name"],b,0j,0j))
            edges[b].append((q["name"],a,0j,0j))

    visited = set()
    def branch(bus, parent):
        require(bus not in visited, "零序回路含环，无法用径向合并复核")
        visited.add(bus)
        parts = shunt[bus].copy()
        for n,far,z,h in edges[bus]:
            if n==parent:
                continue
            # 远端开路只保留远端半电容；闭合母联的 z、h 都为零。
            load = h+(sum(branch(far,n).values()) if far is not None else 0j)
            parts[n] = h+load/(1+z*load)
        return parts

    parts = branch(loc,None)
    y = sum(parts.values())
    require(y and math.isfinite(abs(y)), "故障点未取得有效零序导纳")
    return {n:v/y for n,v in parts.items()}


def verify_fractions(case, loc, ports, reopened, fractions):
    """独立单路时 a 应为 1 或 0。两套输入分别比较零序复数比例，保留消元误差。"""
    nominal = neutral.network(case["network"].split("_",1)[0])
    first = radial_zero(nominal,case,loc)
    second = radial_zero(reopened,case,loc)
    names = {p["element"] for p in ports}
    require(first.keys()==second.keys() and first.keys()<=names and fractions.keys()<=names
            and all(p["element"] in fractions for p in ports if p["route"]!="无馈入"),
            "径向复核的故障侧端口不同")
    da = db = dr = 0.
    for p in ports:
        n = p["element"]
        a = complex(p["a_real"],p["a_imag"])
        b = complex(p["b_real"],p["b_imag"])
        da = max(da,abs(a-int(p["route"]=="正序来路")))
        db = max(db,abs(b-first.get(n,0j)))
        dr = max(dr,abs(fractions.get(n,0j)-second.get(n,0j)))
    require(max(da,db,dr)<1e-9, "单路正序或径向零序分流与矩阵核对不同")
    return dict(positive_fraction_error=da,zero_fraction_error=db,reopened_zero_fraction_error=dr)


def absent_routes(ports, measured, bus, line):
    """反证：若把初始电流的全部不平衡归给唯一零值端口，峰值是否可能符合分路式？"""
    blank = [p for p in ports if p["route"]=="无馈入"]
    if not blank or not measured:
        return None
    require(len(blank)==1 and len(ports)==len(measured)==2, "无馈入端口的对照范围变化")
    p, = blank
    x = measured[p["element"],p["port"]]
    other, = [v for v in measured.values() if v is not x]
    require(all(x["Ikss:"+ph]==0 for ph in "ABC") and other["Ikss:A"]>0, "零值端口的分相实测变化")
    # 即使不使用相角，差矢量模也不小于两模之差的绝对值。
    lower = abs(bus["Ikss:A"]-other["Ikss:A"])
    peak_lower = math.sqrt(2)*1.02*lower
    return dict(transfer_line=line,element=p["element"],port=p["port"],initial_ka=x["Ikss:A"],
                peak_ka=x["ip:A"],bus_minus_other_peak_ka=bus["ip:A"]-other["ip:A"],
                necessary_initial_min_ka=lower,necessary_peak_min_ka=peak_lower,
                below_minimum=x["ip:A"]<peak_lower,zero_ref=x["measurement_ref"],
                other_ref=other["measurement_ref"],bus_ref=bus["measurement_ref"])


def transfer(tests, observed):
    """事后核查：单一路径时，三相实测比值乘以单相主来路的条件电流。未改原预测。"""
    models, paths, expected = predictions(tests)
    require(read_csv(OUT/"ground-paths.csv")==[{k:str(v) for k,v in r.items()} for r in paths],
            "单相分流系数与原序网络不同")
    require(read_csv(OUT/"ground-plan.csv")==[{k:str(v) for k,v in r.items()} for r in expected],
            "重算分流与冻结的端口预测不符")
    ground = read_csv(OUT/"ground.csv")
    heat = unique(read_csv(OUT/"heat-points.csv"),"case_id location fault_type")
    pairs = paired_faults(tests,models)
    npositive = Counter(r["ground_line"] for r in paths if r["route"]=="正序来路")
    networks, refs = zero_networks({tests[key[0]]["network"] for i,key in enumerate(models,2) if npositive[i]==1})
    records, zeros, absent = [], [], []
    counts = Counter()
    for line, ((key,m),result) in enumerate(zip(models.items(),ground,strict=True),2):
        cid,loc,_,method,mode = key
        one,ref1 = pairs[key]
        three,ref3 = pairs[cid,loc,"3ph",method,mode]
        h = heat[cid,loc,"3ph"]
        require(all(result[k]==str(v) for k,v in m.items()) and result["result_ref"]==ref1
                and all(float(result["pf_"+k])==one[col] for k,col in
                        (("ka","ikss_ka"),("ip_ka","ip_ka"),("ith_ka","ith_ka"),("ik_ka","ik_ka")))
                and float(result["peak_delta_ka"])==one["ip_ka"]-m["model_ip_ka"]
                and float(result["ith_delta_ka"])==one["ith_ka"]-m["model_ith_ka"]
                and h["minmax"]==mode and h["result_ref"]==ref3 and float(h["pf_ka"])==three["ith_ka"]
                and float(h["pf_ik_ka"])==three["ik_ka"] and float(h["tk_s"])==1 and int(h["hz"])==m["hz"],
                "同点单相与三相的故障量、频率或来源不同")
        start = m["first_port_line"]
        ports = [dict(r,path_line=i) for i,r in enumerate(paths[start-2:start-2+m["ports"]],start)]
        positive = [r for r in ports if r["route"]=="正序来路"]
        route = "共同等值" if not m["split"] else "独立单路" if len(positive)==1 else "分路相加"
        require(all(p["ground_line"]==line for p in ports) and h["route"]==route and
                len(positive)=={"共同等值":0,"独立单路":1,"分路相加":2}[route],
                "同点单相与三相的来路分类不同")
        counts[route] += 1
        if route!="独立单路":
            continue
        require(h["model"]=="交流项取一" and h["parts"]=="1", "独立单路的热效应条件不同")
        measured = {(r["element"],r["port"]):r for r in observed[cid,loc][1]} if (cid,loc) in observed else {}
        require(not measured or measured.keys()=={(r["element"],r["port"]) for r in ports},
                "单相配对的实测端口范围不同")
        if measured:
            check = absent_routes(ports,measured,observed[cid,loc][0],len(records)+2)
            if check:
                absent.append(check)
        case = tests[cid]
        reopened = zero_fractions(networks[case["network"]],case,loc)
        checks = verify_fractions(case,loc,ports,networks[case["network"]],reopened)

        def port_currents(p):
            a = complex(p["a_real"],p["a_imag"])
            b = complex(p["b_real"],p["b_imag"])
            return [abs((2*a+v)/3)*one["ikss_ka"] for v in (b,reopened[p["element"]])]

        p, = positive
        actual = measured.get((p["element"],p["port"]))
        ia,iar = port_currents(p)
        kp,kt = (three[k]/three["ikss_ka"] for k in ("ip_ka","ith_ka"))
        dp,dt = one["ip_ka"]-kp*ia, one["ith_ka"]-kt*ia
        dpr,dtr = one["ip_ka"]-kp*iar, one["ith_ka"]-kt*iar
        original = (abs(one["ip_ka"]-m["model_ip_ka"])>one["ip_ka"]*1e-6 or
                    abs(one["ith_ka"]-m["model_ith_ka"])>one["ith_ka"]*1e-6)
        records.append(dict(case_id=cid,location=loc,minmax=mode,element=p["element"],port=p["port"],
                            ground_line=line,path_line=p["path_line"],original_outside_1e_6=original,
                            single_ka=one["ikss_ka"],conditional_ia_ka=ia,three_ka=three["ikss_ka"],
                            three_ip_ratio=kp,three_ith_ratio=kt,conditional_peak_ka=kp*ia,conditional_ith_ka=kt*ia,
                            peak_remaining_ka=dp,ith_remaining_ka=dt,measured_port_ka=actual["Ikss:A"] if actual else None,
                            port_delta_ka=actual["Ikss:A"]-ia if actual else None,
                            port_peak_delta_ka=actual["ip:A"]-kp*ia if actual else None,
                            reopened_ia_ka=iar,reopened_peak_remaining_ka=dpr,reopened_ith_remaining_ka=dtr,
                            single_ref=ref1,three_ref=ref3,port_ref=actual["measurement_ref"] if actual else None,
                            **checks))
        for z in ports:
            if z["route"]!="仅零序":
                continue
            iz,izr = port_currents(z)
            actual = measured.get((z["element"],z["port"]))
            # 逐路假设该路单独解释全部余量。反推值不写回模型；用另一个量检查同一假设。
            k = dp/(math.sqrt(2)*iz)
            plausible = 1.02<=k<=2 and dt>=iz
            residual = dt-iz*math.sqrt(1+thermal_m(k,m["hz"],1.)) if plausible and k<=1.99 else None
            kr = dpr/(math.sqrt(2)*izr)
            possible = 1.02<=kr<=2 and dtr>=izr
            second = dtr-izr*math.sqrt(1+thermal_m(kr,m["hz"],1.)) if possible and kr<=1.99 else None
            zeros.append(dict(case_id=cid,location=loc,minmax=mode,element=z["element"],port=z["port"],
                              path_line=z["path_line"],transfer_line=len(records)+1,conditional_ia_ka=iz,
                              peak_remaining_ka=dp,ith_remaining_ka=dt,required_kappa=k,required_ith_ratio=dt/iz,
                              within_bounds=plausible,ith_remaining_after_peak_ka=residual,
                              reopened_ia_ka=izr,reopened_required_kappa=kr,reopened_required_ith_ratio=dtr/izr,
                              reopened_within_bounds=possible,reopened_ith_remaining_after_peak_ka=second,
                              measured_port_ka=actual["Ikss:A"] if actual else None,
                              measured_port_peak_ka=actual["ip:A"] if actual else None,
                              port_ref=actual["measurement_ref"] if actual else None))
    seen = [r for r in records if r["port_ref"]]
    other = [r for r in records if not r["original_outside_1e_6"]]
    zero_seen = [r for r in zeros if r["port_ref"]]
    require(counts=={"共同等值":10,"独立单路":24,"分路相加":6} and len(records)==24 and len(seen)==11 and
            len(zeros)==9 and len(zero_seen)==7 and len(absent)==2, "单路对照的端口或实测覆盖不同")
    summary = dict(post_hoc=True,paired_points=len(models),routes=dict(counts),observed_positive=len(seen),
                   max_port_delta_ka=max(abs(r["port_delta_ka"]) for r in seen),
                   max_port_peak_delta_ka=max(abs(r["port_peak_delta_ka"]) for r in seen),
                   original_within_1e_6=len(other),original_outside_lines=[i for i,r in enumerate(records,2)
                                                                        if r["original_outside_1e_6"]],
                   other_max_peak_remaining_ka=max(abs(r["peak_remaining_ka"]) for r in other),
                   other_max_ith_remaining_ka=max(abs(r["ith_remaining_ka"]) for r in other),
                   zero_sequence_only=len(zeros),observed_zero_sequence=len(zero_seen),
                   zero_measured_peaks=sum(r["measured_port_peak_ka"]==0 for r in zero_seen),
                   within_bounds_lines=[i for i,r in enumerate(zeros,2) if r["within_bounds"]],
                   reopened_within_bounds_lines=[i for i,r in enumerate(zeros,2) if r["reopened_within_bounds"]],
                   max_peak_shift_ka=max(abs(r["reopened_peak_remaining_ka"]-r["peak_remaining_ka"]) for r in records),
                   max_ith_shift_ka=max(abs(r["reopened_ith_remaining_ka"]-r["ith_remaining_ka"]) for r in records),
                   zero_port_max_delta_ka=max(abs(r["measured_port_ka"]-r["conditional_ia_ka"]) for r in zero_seen),
                   zero_port_reopened_max_delta_ka=max(abs(r["measured_port_ka"]-r["reopened_ia_ka"]) for r in zero_seen),
                   absent_routes=absent,
                   radial_checks=dict(points=len(records),fields=sum(map(len,refs.values())),
                                       **{k:max(r[k] for r in records) for k in records[0] if k.endswith("_fraction_error")}),
                   zero_network_field_lines=refs)
    return records,zeros,summary


def run():
    rows = read(7, "ground")
    file = OUT/"ground-plan.csv"
    require(rows[0]["revision"] == REVISION and digest(file) == FROZEN, "启动版本或预报摘要不符")
    plan = unique((dict(r,plan_line=i) for i,r in enumerate(read_csv(file),2)), "case_id location element port")
    tests = inputs()
    expected, counts = repeated(rows, tests)
    points = observations(rows, tests, expected)
    records, zeros, paired = transfer(tests,points)
    checks, all_values, error = compare(points, plan)
    extra = vectors(points, plan)
    summary = dict(revision=REVISION, plan_sha256_lf=FROZEN, cases=len(CASES_TO_OBSERVE),
                   points=len(points), ports=len(plan), repeated_rows=counts, predictions=all_values.total(),
                   verdicts=all_values, checks=checks, max_abs_ka=error, vectors=extra,transfer=paired)
    write(OUT/"ground-transfer.csv", records)
    write(OUT/"ground-zero.csv", zeros)
    dump(OUT/"ground-test.json", summary)
    print(summary)


if __name__ == "__main__":
    run()
