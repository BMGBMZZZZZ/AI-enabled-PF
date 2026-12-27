"""从平衡潮流的端口量复查功率、损耗、负载率和开路状态。开路端条件复算只针对主表。"""
from collections import Counter, defaultdict
import json
import math
import sys

from consolidate import CLASSES, ENDS, OUT, PF, base_voltages, breakdown, neutral, read_csv, require, same, single, unique
import mapping

SQ3 = math.sqrt(3)
SIDES = ("from", "to", "third")
RATED = {
    "line_types": {"i_rated_ka": ("sline InomAir", "kA")},
    "trafo_types": {"sn_mva": ("strn", "MVA"), "hv_kv": ("utrn_h", "kV"), "lv_kv": ("utrn_l", "kV")},
    "trafo3w_types": {**{"sn_"+s+"v_mva": ("strn3_"+s, "MVA") for s in "hml"},
                      **{s+"v_kv": ("utrn3_"+s, "kV") for s in "hml"}},
}


def rating_field(fields, stored, compared, net, section, name, key, expected, attrs, unit):
    """由重开记录反查类型引用或额定量，核对中立输入、原始值和映射表的两个出处。"""
    cls = mapping.CLASSES[section]
    samples = [stored.get((cls,name,a)) for a in attrs.split()]
    where = net+"."+name+"."+key
    require(all(samples), "支路铭牌或类型引用未检出："+where)
    raw = [s["value"] for s in samples]
    units = [s["unit"] for s in samples]
    if key == "type":
        require(raw == [[unit,expected]] and unit in units[0].split(","), "支路类型引用与输入不同："+where)
        value = expected
    else:
        require(all(u.strip() == unit for u in units) and all(type(v) is float and v > 0 for v in raw),
                "额定量单位、类型或正值不符："+where)
        require(len(raw) == 1 or same(raw[0],raw[1]), "线路两项额定电流不同："+where)
        value = raw[0]
        require(same(value,single(expected)), "重开铭牌与输入单精度值不同："+where)
    f = fields.get((net,section,name,key))
    event = compared.get((section,name,key))
    refs = ";".join(dict.fromkeys(x["ref"] for x in samples))
    require(f and event and event["network"] == net and event["matches"] is True and f["result"] == "相符"
            and f["pf_class"] == event["cls"] == cls and f["attributes"] == event["attributes"] == attrs
            and f["stored_ref"] == refs and f["ref"] == event["ref"] and event["units"] == units
            and f["units"] == ";".join(u.strip() for u in units)
            and all(same(v,event[k]) and f[k] == mapping.compact(v) for k,v in
                    (("expected",expected), ("raw",raw), ("actual",value))),
            "铭牌或类型对应表与重开原文不同："+where)
    return value, f


def rated_currents(section, values):
    if section == "lines":
        return [values["i_rated_ka"]]*2
    return [values["sn_mva" if section == "trafos" else "sn_"+s+"_mva"]/(SQ3*values[s+"_kv"])
            for s in neutral.ENDPOINTS[section]]


def ratings(fields):
    """同一网络共享一组正式重开记录。每个实例单查 typ_id，线路另查并联数。"""
    devices, types, quantities = {}, Counter(), 0
    for net, events in mapping.by_project(mapping.REOPEN).items():
        network = neutral.network(net.split("_")[0])
        stored = mapping.read_values(events)
        compared = unique((r for r in events if r["event"] == "comparison"), "section name field")
        for section, family in zip(neutral.ENDPOINTS, neutral.TYPES, strict=True):
            cls, typ = mapping.CLASSES[section], mapping.CLASSES[family]
            specs = {}
            for name, data in network[family].items():
                values, lines, refs = {}, [], []
                for key,(attrs,unit) in RATED[family].items():
                    values[key], f = rating_field(fields, stored, compared, net, family, name, key, data[key], attrs, unit)
                    lines.append(str(f["line"]))
                    refs.append(f["stored_ref"])
                specs[name] = dict(rated=rated_currents(section,values), original=rated_currents(section,data),
                                   rating_lines=";".join(lines), rating_refs=";".join(refs))
                types[typ] += 1
                quantities += len(values)
            require(set(specs) == {x["type"] for x in network[section]}, "支路类型使用范围不同："+net)
            for x in network[section]:
                name = x["name"]
                kind, f = rating_field(fields, stored, compared, net, section, name, "type", x["type"], "typ_id", typ)
                parallel = ""
                if section == "lines":
                    n = stored.get((cls,name,"nlnum"))
                    require(n and same(n["value"],1) and not n["unit"].strip(), "线路并联数不符："+net+"."+name)
                    parallel = n["ref"]
                devices[net,name] = dict(pf_class=cls, type_class=typ, type_name=kind, type_line=f["line"],
                                         type_ref=f["stored_ref"], nlnum_ref=parallel, **specs[kind])
    return devices, dict(instances=len(devices), single_circuit_lines=sum(bool(x["nlnum_ref"]) for x in devices.values()),
                         types=types, rating_fields=quantities)


def loading_row(device, event, sample, current, ledger_line, pf_line):
    """给定实测电流，比较两套额定量的结果。i_ka 的取端按结果表定义另查。"""
    row = event["row"]
    ports = ENDS[row["class"]]
    rated, original = device["rated"], device["original"]
    pct = [100*i/base for i,base in zip(current,rated,strict=True)]
    neutral_pct = [100*i/base for i,base in zip(current,original,strict=True)]
    maximum = max(pct)
    i_side = current.index(max(current)) if row["class"] == "line" else 0
    top = pct.index(maximum)
    actual = row["loading_pct"]
    require(device["pf_class"] == event["pf_class"] and same(row["i_ka"],current[i_side])
            and same(actual,sample["fields"]["c:loading"]["value"]), "支路电流选端或负载率不同："+event["ref"])
    require(abs(actual-maximum) <= 8*sys.float_info.epsilon*max(actual,maximum),
            "负载率与重开铭牌逐端复算不同："+event["ref"])
    require(pct.count(maximum) == neutral_pct.count(max(neutral_pct)) == 1
            and top == neutral_pct.index(max(neutral_pct)) and (actual > 100) == (maximum > 100) == (max(neutral_pct) > 100),
            "最大负载率端并列或额定量来源影响判定："+event["ref"])
    ends = {}
    for i,side in enumerate(SIDES):
        for field,items in (("port",ports), ("i_ka",current), ("rated_ka",rated), ("loading_pct",pct)):
            ends[side+"_"+field] = items[i] if i < len(items) else ""
    return dict(case_id=row["case_id"], element=row["element"], pf_line=pf_line, ledger_line=ledger_line,
                pf_class=device["pf_class"], type_class=device["type_class"], type_name=device["type_name"],
                i_port=ports[i_side], i_ka=row["i_ka"], loading_port=ports[top], loading_pct=actual,
                different_ports=top != i_side, over_100=actual > 100, screen_line="", **ends,
                max_reopened_pct=maximum, pf_minus_reopened_pct=actual-maximum,
                max_input_pct=max(neutral_pct), pf_minus_input_pct=actual-max(neutral_pct),
                **{k:device[k] for k in ("type_line","rating_lines","type_ref","nlnum_ref","rating_refs")},
                measurement_ref=sample["ref"], result_ref=event["ref"])


def summarize_loading(rows):
    def worst(key):
        r = max(rows,key=lambda x:abs(x[key]))
        return dict(abs_pct=abs(r[key]), measurement_ref=r["measurement_ref"])
    return dict(rows=len(rows), ports=sum(2+bool(x["third_port"]) for x in rows),
                max_by_port=Counter(x["pf_class"]+"."+x["loading_port"] for x in rows),
                different_ports=[x["measurement_ref"] for x in rows if x["different_ports"]],
                over_100=sum(x["over_100"] for x in rows), max_abs_reopened=worst("pf_minus_reopened_pct"),
                max_abs_input=worst("pf_minus_input_pct"))


def check_overloads(rows):
    screen = unique((dict(r,line=i) for i,r in enumerate(read_csv(OUT/"screen-check.csv"),2) if r["unit"] == "%"),
                    "case_id object")
    for r in rows:
        if r["over_100"]:
            x = screen.pop((r["case_id"],r["element"]),None)
            require(x and x["direction"] == "高" and x["ref"] == r["result_ref"] and float(x["limit"]) == 100
                    and float(x["value"]) == r["loading_pct"], "逐端过载与运行筛查不同："+r["result_ref"])
            r["screen_line"] = x["line"]
    require(not screen, "运行筛查中有额外支路")


def parameters(point, network, name, kind, fields):
    """并列中立输入与本工程重开值；后者先反查原始 stored 事件及量纲。"""
    line = kind == "line"
    section, types = ("lines", "line_types") if line else ("trafos", "trafo_types")
    element, = [x for x in network[section] if x["name"] == name]
    spec = network[types][element["type"]]
    instance = "km" if line else "tap_pos"
    names = "r1 x1 c1_nf" if line else "sn_mva hv_kv lv_kv uk_pct ukr_pct pfe_kw i0_pct tap_step_pct"
    if not line:
        require(spec["tap_side"] == "hv" and spec["vector"] == "Dyn11", "本批开路变压器接线不同")
    original, reopened, lines = {}, {}, []
    for key in [instance, *names.split()]:
        part, obj, data = (section, name, element) if key == instance else (types, element["type"], spec)
        f = fields[network["id"], part, obj, key]
        values = []
        for ref, attr, unit in zip(f["stored_ref"].split(";"), f["attributes"].split(), f["units"].split(";"),
                                  strict=True):
            raw = point["events"][int(ref.rsplit(":", 1)[1])-1]
            item = raw.get("fields", {}).get(attr)
            require(raw["ref"] == ref and raw["event"] == "stored" and raw["obj"] == [f["pf_class"], obj]
                    and raw["line"] < point["state"]["line"] and item and item["unit"].strip() == unit,
                    "开路支路参数与重开原文不同："+ref)
            values.append(item["value"])
        actual = values[0]
        if key == "c1_nf":
            actual *= 1000
        elif key == "ukr_pct":
            actual /= 10*values[1]
        require(f["result"] == "相符" and same(json.loads(f["expected"]), data[key])
                and same(json.loads(f["raw"]), values) and same(json.loads(f["actual"]), actual),
                "开路支路参数换算或来源不同："+obj+"."+key)
        original[key], reopened[key] = data[key], actual
        lines.append(str(f["line"]))
    return (("中立输入", original), ("重开回读", reopened)), ";".join(lines)


def two_port(kind, t, hz, un, u1, s2):
    """1 MVA 基准，按理想变比折至同一相角基准。两端电流均指向元件。"""
    if kind == "line":
        v1 = v2 = un
        z = complex(t["r1"], t["x1"])*t["km"]/un**2
        y = 2j*math.pi*hz*t["c1_nf"]*1e-9*t["km"]*un**2
        b, c = z, y*(1+z*y/4)              # π 型：并联支路各一半
    else:
        require(kind == "transformer", "本批开路模型仅含线路和双绕组变压器")
        v1 = t["hv_kv"]*(1+t["tap_pos"]*t["tap_step_pct"]/100)
        v2 = t["lv_kv"]
        r, g = t["ukr_pct"]/100, t["pfe_kw"]/1000
        z = complex(r, math.sqrt((t["uk_pct"]/100)**2-r*r))/t["sn_mva"]
        y = complex(g, -math.sqrt((t["i0_pct"]*t["sn_mva"]/100)**2-g*g))
        b, c = z*(1+z*y/4), y              # T 型：串联阻抗各一半
    a = 1+z*y/2
    e = (u1/v1)/a
    # U2 = E + (B/A)·conj(S2/U2)。取 S2→0 时连续趋于空载电压 E 的根。
    d = b/a*s2.conjugate()/abs(e)**2
    u2 = e*complex((1+math.sqrt(1+4*(d.real-d.imag**2)))/2, d.imag)
    i2 = (s2/u2).conjugate()
    i1 = c*u2-a*i2
    require(abs(a*u2-b*i2-u1/v1) <= 8*sys.float_info.epsilon*abs(u1/v1) and
            abs(a*a-b*c-1) <= 8*sys.float_info.epsilon, "开路端链式方程复核失败")
    s1 = (u1/v1)*i1.conjugate()
    return dict(ideal_u2_kv=abs(e)*v2, ideal_i1_ka=abs(c*e)/(SQ3*v1),
                conditioned_u2_kv=abs(u2)*v2, conditioned_i2_ka=abs(i2)/(SQ3*v2),
                conditioned_i1_ka=abs(i1)/(SQ3*v1), conditioned_p1_mw=s1.real, conditioned_q1_mvar=s1.imag)


def open_rows(point, ledger_line, network, readings, event, switch, buses, currents, fields, pf_line):
    """将实测末端功率作为边界条件。末端电流只留作对照，不参与电压求解。"""
    row = event["row"]
    cid, name, kind = row["case_id"], row["element"], row["class"]
    start, end = [buses[row[k+"_bus"]] for k in SIDES[:2]]
    u1, u_bus = start["row"]["u_kv"], end["row"]["u_kv"]
    s1 = complex(row["p_from_mw"], row["q_from_mvar"])
    s2 = complex(row["p_to_mw"], row["q_to_mvar"])
    i1, i2 = currents
    require(i2 > 0 and abs(s2) > 0, "本批开路端的非零残余缺失："+readings["ref"])
    implied = abs(s2)/(SQ3*i2)
    models, lines = parameters(point, network, name, kind, fields)
    for source, t in models:
        model = two_port(kind, t, network["f_hz"], start["row"]["un_kv"], u1, s2)
        delta_s1 = s1-complex(model["conditioned_p1_mw"], model["conditioned_q1_mvar"])
        yield dict(case_id=cid, element=name, switch=switch, open_port=ENDS[kind][1],
                   from_bus=row["from_bus"], to_bus=row["to_bus"], parameter_source=source, parameter_lines=lines,
                   u1_kv=u1, to_bus_kv=u_bus, p1_mw=s1.real, q1_mvar=s1.imag, i1_ka=i1,
                   p2_mw=s2.real, q2_mvar=s2.imag, i2_ka=i2,
                   implied_u2_kv=implied, **model, implied_minus_bus_kv=implied-u_bus,
                   implied_minus_model_kv=implied-model["conditioned_u2_kv"],
                   i1_minus_ideal_ka=i1-model["ideal_i1_ka"], i1_minus_conditioned_ka=i1-model["conditioned_i1_ka"],
                   i2_minus_conditioned_ka=i2-model["conditioned_i2_ka"], abs_s1_minus_conditioned_mva=abs(delta_s1),
                   ledger_line=ledger_line, pf_line=pf_line,
                   state_ref=point["state"]["ref"], from_bus_ref=start["ref"], to_bus_ref=end["ref"],
                   measurement_ref=readings["ref"], result_ref=event["ref"])


def check_state(point, network, case, summary):
    """仅核对进入工况时的开关、支路投退和输入档位。调节后的计算档单查 SP-11。"""
    state = point["state"]
    off, positions = neutral.state(network, case)
    start = int(point["row"]["inventory_ref"].rsplit(":",1)[1])
    setup = point["events"][start:point["opts"]["line"]-1]
    changes = [r for r in setup if r["event"] == "write"]
    for r in changes:
        cls = r["obj"][0]
        if cls in CLASSES.values() or cls in ("TypLne","TypTr2","TypTr3"):
            require(r["key"] not in ("typ_id","nlnum","sline","InomAir") and
                    not r["key"].startswith(("strn","utrn")), "盘点后支路类型或铭牌发生变化："+r["ref"])
    if not state:
        require(point["run"] in ((3,""), (4,""), (7,"partition")) and not positions,
                "缺少支路开关及投退快照："+point["row"]["solve_ref"])
        summary["unavailable"].append(point["row"]["solve_ref"])
        if point["run"][0] == 4:
            top = [x for x in setup if x["event"] == "topology" and x["case_id"] == case["case_id"]]
            require(len(top) == 1 and same(top[0]["outserv"],{x["name"]:int(x["name"] in off) for x in network["lines"]}),
                    "早期线路投退与工况不同："+point["row"]["solve_ref"])
            summary["line_states"].append(top[0]["ref"])
        switching = [x for x in changes if x["key"] == "outserv"]
        require(len(switching) == len(off) and {x["obj"][1] for x in switching} == off
                and all(x["obj"][0] == "ElmLne" and same(x["readback"],1) for x in switching),
                "早期停运写入与工况不同："+point["row"]["solve_ref"])
        summary["early_outages"].extend(x["ref"] for x in switching)
        return {}
    require(state["network"] == network["id"] and state["label"] == case["case_id"]+"-applied",
            "支路运行状态与工况不同："+state["ref"])
    require(not any(x["line"] > state["line"] and x["key"] in ("outserv","on_off","nntap","n3tap_h")
                    for x in changes), "应用快照后开关、投退或输入档位变化："+state["ref"])
    summary["available"] += 1
    values = state["values"]
    for name, closed in positions.items():
        require(same(values[name]["on_off"], int(closed)), "开关与当次快照不同："+state["ref"]+"."+name)
    summary["switches"] += len(positions)
    for section in neutral.ENDPOINTS:
        for item in network[section]:
            name = item["name"]
            require(same(values[name]["outserv"], int(name in off)), "支路投退与当次快照不同："+state["ref"]+"."+name)
            summary["outserv"] += 1
            if section != "lines":
                key = "nntap" if section == "trafos" else "n3tap_h"
                require(same(values[name][key], item["tap_pos"]), "输入档位与当次快照不同："+state["ref"]+"."+name)
                summary["tap"] += 1
    return {(x["element"], x["bus"]):x["name"] for x in network["switches"]
            if x["kind"] in ("line", "trafo") and not positions[x["name"]]}


def group(ids):
    by_id = defaultdict(list)
    for bus,ident in ids.items():
        require(type(ident) is int and ident > 0, "岛号必须是正整数")
        by_id[ident].append(bus)
    return sorted(sorted(names) for names in by_id.values())


def check_topology(point, network, case, label, groups, alive, branches, summary):
    """分开核实失电、停运、开关断开。分区只按成员集对照，不要求两种编号相同。"""
    records = defaultdict(list)
    for x in point["block"]:
        if x["event"] in ("dead_bus","dead_branch","partition","island","energized"):
            require(x["case_id"] == label, "拓扑记录与求解标签不同："+x["ref"])
            records[x["event"]].append(x)
    off, _ = neutral.state(network,case)
    all_branches = {x["name"] for s in neutral.ENDPOINTS for x in network[s]}
    dead = {b["name"] for b in network["buses"]}-alive
    ref = point["row"]["solve_ref"]
    require(len(records["dead_bus"]) == len(dead) and {x["bus"] for x in records["dead_bus"]} == dead,
            "失电标记与独立拓扑不同："+ref)
    require(len(records["dead_branch"]) == len(all_branches)-len(branches)
            and {x["element"] for x in records["dead_branch"]} == all_branches-set(branches)
            and all(x["element"] in off and same(x["outserv"],1) for x in records["dead_branch"]),
            "停运支路标记与独立拓扑不同："+ref)
    expected = sorted(g["buses"] for g in groups if g["reference"])
    if point["run"][0] >= 5:
        parts, ids = records["partition"], records["island"]
        require(not records["energized"] and len(parts) == 1 and parts[0]["matches"] is True
                and parts[0]["observed"] == parts[0]["expected"] == expected and len(ids) == len(alive)
                and all(group({r["bus"]:r[k] for r in ids}) == expected for k in ("value","region")),
                "实测岛号、分区与独立拓扑不同："+ref)
    else:
        live = records["energized"]
        require(not (records["island"] or records["partition"]) and len(live) == len(alive|dead)
                and same({r["bus"]:r["status"] for r in live},{n:int(n in alive) for n in alive|dead}),
                "早期带电标记与独立拓扑不同："+ref)
    summary.update(live_buses=len(alive), live_islands=len(expected), **{k:len(records[k]) for k in
                   ("dead_bus","dead_branch","partition","island","energized")})


def audit(points):
    """每个测量组和支路行只匹配一次。按实际开关状态分开统计母线相连端与开路端。"""
    def numbered(path, keys):
        return unique((dict(r, line=i) for i,r in enumerate(read_csv(path), 2)), keys)

    fields = numbered(OUT/"field-checks.csv", "network section name field")
    primary = numbered(PF/"lf_branch.csv", "case_id element")
    devices, nameplates = ratings(fields)
    by_role, opened, results = {}, [], []
    classes, primary_seen, topology = Counter(), set(), Counter()
    snapshots = dict(available=0, switches=0, outserv=0, tap=0, unavailable=[], line_states=[], early_outages=[])
    loading, by_use, used = [], defaultdict(list), set()
    for ledger_line, point, case, label in points:
        r, block = point["row"], point["block"]
        stats = by_role.setdefault(r["role"], dict(solves=0, branches=0, connected=0, open=0,
                                                  max_abs_s_minus_ui_mva=0., max_ref="", max_port=""))
        stats["solves"] += 1
        network = neutral.network(case["network"].split("_")[0])
        groups, alive, branches = breakdown(network, case)
        bases = base_voltages(network)
        disconnected = check_state(point, network, case, snapshots)
        check_topology(point, network, case, label, groups, alive, branches, topology)
        buses, seen, measured = {}, set(), 0
        for i,event in enumerate(block):
            if event["event"] == "measurement" and event["obj"][0] in CLASSES.values():
                measured += 1
            if event["event"] not in ("lf_bus", "lf_branch"):
                continue
            row, ref, sample = event["row"], event["ref"], block[i-1]
            require(i > 0 and sample["event"] == "measurement", "潮流行未紧跟测量："+ref)
            require(row["case_id"] == label, "潮流行与求解标签不同："+ref)
            values = {k:v["value"] for k,v in sample["fields"].items() if v is not None}
            if event["event"] == "lf_bus":
                bus = row["bus"]
                require(bus in alive and bus not in buses and sample["obj"] == ["ElmTerm", bus]
                        and set(values) == {"m:u", "m:phiu"} and same(row["angle_deg"], values["m:phiu"])
                        and same(row["un_kv"], bases[bus]) and same(row["u_pu"], values["m:u"])
                        and row["u_pu"] > 0 and same(row["u_kv"], bases[bus]*row["u_pu"]),
                        "支路对应的母线电压或相角不同："+ref)
                buses[bus] = event
                continue
            name = row["element"]
            require(name in branches and name not in seen, "支路不在本次拓扑内或重复："+ref)
            kind, terminals = branches[name]
            ports, cls = ENDS[kind], CLASSES[kind]
            require(sample["obj"] == [cls, name] and event["pf_class"] == cls and row["class"] == kind
                    and (event.get("ports") == list(ports) if point["run"][0] >= 5 else "ports" not in event)
                    and (len(ports) == 3 or row["third_bus"] == row["p_third_mw"] == row["q_third_mvar"] == "")
                    and all(row[k+"_bus"] == b and b in buses for k,b in zip(SIDES, terminals)),
                    "支路测量侧或母线不同："+ref)
            expected = {"m:"+k+":"+port for k in ("P","Q","I") for port in ports} | {"c:Ploss","c:loading"}
            require(set(values) == expected, "支路实测通道不完整或有多余项："+sample["ref"])
            if r["role"] == "主表":
                key = label, name
                require(key in primary and key not in primary_seen and
                        {k:str(v) for k,v in row.items()} == {k:v for k,v in primary[key].items() if k != "line"},
                        "支路原始结果与主表不同："+ref)
                primary_seen.add(key)
            seen.add(name)
            classes[cls] += 1
            stats["branches"] += 1
            power, current = [], []
            for side, port, bus in zip(SIDES[:len(ports)], ports, terminals, strict=True):
                p, q, amp = [values["m:"+k+":"+port] for k in ("P","Q","I")]
                require(same([p,q], [row["p_"+side+"_mw"],row["q_"+side+"_mvar"]]) and amp >= 0,
                        "支路端口功率或电流不同："+ref)
                power.append(p)
                current.append(amp)
                switch = disconnected.get((name, bus))
                if switch:
                    require(side == "to" and len(ports) == 2, "本批单端开路位置不同："+ref)
                    stats["open"] += 1
                    opened.append(dict(ledger_line=ledger_line, switch=switch, measurement_ref=sample["ref"]))
                    if r["role"] == "主表":
                        results.extend(open_rows(point, ledger_line, network, sample, event, switch, buses, current,
                                                 fields, primary[label, name]["line"]))
                    continue
                apparent = math.hypot(p,q)
                ui = SQ3*buses[bus]["row"]["u_kv"]*amp
                delta = abs(apparent-ui)
                # 同侧平衡三相恒等式，仅作二进制双精度运算自检，不用于跨软件比较。
                require(delta <= 8*sys.float_info.epsilon*max(apparent,ui), "相连端功率与电压电流不同："+ref)
                stats["connected"] += 1
                if delta > stats["max_abs_s_minus_ui_mva"]:
                    stats.update(max_abs_s_minus_ui_mva=delta, max_ref=sample["ref"], max_port=port)
            require(same(sum(power), values["c:Ploss"]) and same(row["loss_mw"], sum(power)),
                    "各端有功和、损耗读数与结果行不同："+ref)
            main = r["role"] == "主表"
            device = devices[network["id"],name]
            checked = loading_row(device, event, sample, current, ledger_line, primary[label,name]["line"] if main else "")
            by_use[r["role"]].append(checked)
            if main:
                used.add((network["id"],name))
                loading.append(checked)
        require(seen == set(branches) and len(seen) == measured and set(buses) == alive,
                "支路测量及拓扑覆盖不同："+r["solve_ref"])
    counts = {k:sum(x[k] for x in by_role.values()) for k in ("solves","branches","connected","open")}
    require(counts["connected"]+counts["open"] == 2*counts["branches"]+classes["ElmTr3"]
            and len(opened) == counts["open"] and primary_seen == set(primary)
            and snapshots["available"]+len(snapshots["unavailable"]) == counts["solves"]
            and len(results) == 2*by_role["主表"]["open"], "支路端口统计不符")
    loading.sort(key=lambda x:x["pf_line"])
    require(used == set(devices) and [x["pf_line"] for x in loading] == list(range(2,len(primary)+2)),
            "铭牌或负载率主表覆盖不同")
    check_overloads(loading)
    checks = {k:summarize_loading(v) for k,v in by_use.items()}
    require(all(v["rows"] == by_role[k]["branches"] and v["ports"] == by_role[k]["connected"]+by_role[k]["open"]
                for k,v in checks.items()), "负载率核对条数与支路数不同")
    return results, loading, dict(**counts, exact_ploss=counts["branches"], by_class=classes, by_role=by_role,
                                  open_refs=opened, setup_snapshots=snapshots, topology=topology,
                                  nameplates=nameplates, loading_by_role=checks)
