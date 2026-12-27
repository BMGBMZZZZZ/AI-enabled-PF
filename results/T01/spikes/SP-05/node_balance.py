"""N05 完整法的事后核查。保留实测零值，另由未故障节点的电流平衡反推等效电压。"""
import cmath
import math

from neutral import METADATA, SECTIONS, TYPES, require
from records import matches, same, unique


def parameters(extra, d, lf):
    """核对同一进程中重开的线路、负荷、间隔及运行状态。只用有单位和原文的值。"""
    inventory, = [x for x in extra if x["event"]=="inventory"]
    grid, = [x for x in extra if x["event"]=="grid_identity"]
    created, summary = [x for x in extra if x["event"]=="grid_inventory"]
    verified, = [x for x in extra if x["event"]=="grid_verified"]
    context, = [x for x in extra if x["event"]=="context"]
    audit, = [x for x in extra if x["event"]=="readback_summary"]
    initial, applied, final = [x for x in extra if x["event"]=="state"]
    change, = [x for x in extra if x["event"]=="changes"]
    restored, = [x for x in extra if x["event"]=="restored_state"]
    solves = [x["line"] for x in extra if x["event"]=="solve"]
    state, paths = applied["values"], inventory["paths"]
    project = "\\AIPF_"+d["id"]+".IntPrj\\"
    counts = dict(ElmTerm=len(d["buses"]),ElmLne=len(d["lines"]),ElmLod=len(d["loads"]),
                  ElmGenstat=len(d["converters"]))
    ports = 2*counts["ElmLne"]+counts["ElmLod"]+counts["ElmGenstat"]
    require(same(inventory["relevant"],counts) and same(inventory["elements"],sum(counts.values()))
            and same(inventory["types"],len(d["line_types"])) and same(inventory["cubicles"],ports)
            and created["role"]=="created" and created["path"]==grid["target"]==verified["target"]
            and same(created["classes"],dict(counts,StaCubic=ports)) and same(created["calc_relevant"],1)
            and created["listed"] is True and verified["before_elements"] is False
            and summary["role"]=="summary" and summary["parent_path"]==paths["case"]
            and same(summary["refs_to_created"],[True]) and same(summary["calc_relevant"],0)
            and grid["line"]<created["line"]<summary["line"]<verified["line"]<inventory["line"],
            "节点复算的电网对象数或摘要引用不同")
    require(inventory["network"]==d["id"] and inventory["reciprocal"] is True and grid["unique"] is True
            and context["project"]==["IntPrj","AIPF_"+d["id"]] and context["case_path"]==paths["case"]
            and project in paths["case"] and context["case"][0]=="IntCase"
            and paths["case"].endswith("\\"+context["case"][1]+".IntCase")
            and context["scenario"] is inventory["scenario"] is None and paths["grid"]==grid["target"]
            and same(grid["matches_project_folder_active"],[1,1,1]) and project in grid["target"]
            and len(paths)==len(set(paths.values())) and inventory["built"] is False
            and context["line"]<grid["line"]<inventory["line"]<audit["line"]<initial["line"]
            and all(same(r["pid"],context["pid"]) for r in extra[context["line"]-1:restored["line"]])
            and audit["network"]==d["id"] and audit["relative_tolerance"]==1e-6
            and initial["line"]<change["line"]<applied["line"]<min(solves)<max(solves)<final["line"]<restored["line"]
            and change["mode"]=="direct" and change["plan"]==[] and change["case_id"]==restored["case_id"]=="N05-C01"
            and same(restored["changed"],0) and restored["verified"] is True
            and [r["label"] for r in (initial,applied,final)]==["N05-C01-"+s for s in ("initial","applied","restored")]
            and all(r["network"]==d["id"] and r["scenario"] is None and same(initial["values"],r["values"])
                    for r in (initial,applied,final)), "节点复算的工程或运行方式不同")
    comparisons = unique((x for x in extra if x["event"]=="comparison"),"section name field")
    notes = unique((x for x in extra if x["event"]=="annotation"),"section name field")
    requested = {("network",d["id"],k) for k in METADATA}
    requested.update((s,v["name"],k) for s in SECTIONS for v in d[s] for k in v)
    requested.update((s,n,k) for s in TYPES for n,v in d[s].items() for k in v)
    require(requested==comparisons.keys()|notes.keys() and not comparisons.keys() & notes.keys()
            and same([audit["checked"],audit["fields"]],[len(comparisons),len(requested)])
            and sorted(audit["annotations"])==sorted(map(list,notes))
            and all(inventory["line"]<x["line"]<audit["line"] for x in (*comparisons.values(),*notes.values())),
            "节点复算的回读覆盖或顺序不同")
    stored = {}
    for r in extra:
        if r["event"]=="stored":
            for attr, field in r["fields"].items():
                key = (*r["obj"],attr)
                require(key not in stored and inventory["line"]<r["line"]<audit["line"]<initial["line"],
                        "重开字段重复或回读顺序不同")
                stored[key] = r,field
    refs = dict(context=context["ref"],grid=grid["ref"],created=created["ref"],summary=summary["ref"],
                verified=verified["ref"],inventory=inventory["ref"],audit=audit["ref"],initial=initial["ref"],
                applied=applied["ref"],final=final["ref"],restored=restored["ref"])

    def field(cls, name, attr, unit):
        item = stored.get((cls,name,attr))
        require(item and item[1] and item[1]["description"] and item[1]["unit"].strip()==unit,
                "节点复算的回读对象、属性或单位不同："+name+"."+attr)
        r, channel = item
        refs[name+"."+attr] = r["ref"]
        return channel["value"]

    def number(section, name, key, cls, attr, unit, expected, factor=1):
        c = comparisons.get((section,name,key))
        obj = grid["target"].rsplit("\\",1)[1].removesuffix(".ElmNet") if section=="network" else name
        value = field(cls,obj,attr,unit)
        require(type(value) is float and c and stored[cls,obj,attr][0]["line"]<c["line"]
                and c["network"]==d["id"] and c["cls"]==cls and c["attributes"]==attr
                and c["units"]==[unit] and same(c["raw"],[value]) and same(c["actual"],value*factor)
                and same(c["expected"],expected) and matches(c["actual"],float(expected)),
                "节点复算的重开值与换算记录不同："+name+"."+attr)
        return value*factor

    def connection(cls, name, attr, bus):
        cub = name+"_"+attr
        require(field(cls,name,attr,"StaCubic")==["StaCubic",cub] and
                paths[name]==grid["target"]+"\\"+name+"."+cls and
                paths[cub]==paths[bus]+"\\"+cub+".StaCubic" and same(field(cls,name,"outserv",""),0)
                and same(state[name]["outserv"],0),
                "节点复算的接线或投退不同："+name+"."+attr)

    hz = number("network",d["id"],"f_hz","ElmNet","frnom","Hz",d["f_hz"])
    for b in d["buses"]:
        n = b["name"]
        un = number("buses",n,"un_kv","ElmTerm","uknom","kV",b["un_kv"])
        v = lf[n]["row"]
        require(paths[n]==grid["target"]+"\\"+n+".ElmTerm" and same(field("ElmTerm",n,"outserv",""),0)
                and v["case_id"]==change["case_id"] and same(v["un_kv"],un)
                and same(v["u_kv"],un*v["u_pu"]) and v["u_kv"]>0, "节点复算的潮流电压基准或投退不同")
    for x in d["converters"]:
        n = x["name"]
        connection("ElmGenstat",n,"bus1",x["bus"])
        require(same(state[n]["ip_ctrl"],int(x["reference"])) and same(field("ElmGenstat",n,"iNoShcContr",""),0)
                and (state[n]["bustp"],state[n]["av_mode"])==(("SL","constv") if x["reference"] else ("PQ","constq"))
                and all(same(field("ElmGenstat",n,attr,unit),state[n][attr]) for attr,unit in
                        (("ip_ctrl",""),("bustp",""),("av_mode",""),("usetp","p.u."),("pgini","MW"),
                         ("qgini","Mvar"),("phiini","deg"))),
                "重开电源与运行快照不同："+n)
        settings = (("u_set_pu","usetp","p.u."),) if x["reference"] else (
            ("p_mw","pgini","MW"),("q_mvar","qgini","Mvar"))
        for key,attr,unit in settings:
            number("converters",n,key,"ElmGenstat",attr,unit,x[key])
        for attr,unit in (("sgn","MVA"),("imax","p.u."),("Kfactor",""),("iShcModel","")):
            v = field("ElmGenstat",n,attr,unit)
            probes = [r["fields"][attr] for r in extra if r["event"]=="converter_probe" and r["obj"][1]==n]
            require(len(probes)==3 and all(same(m["value"],v) for m in probes),
                    "完整法电源探针与重开设置不同："+n+"."+attr)
    loads, lengths, types = {}, {}, {}
    for x in d["loads"]:
        n = x["name"]
        connection("ElmLod",n,"bus1",x["bus"])
        p = number("loads",n,"p_mw","ElmLod","plini","MW",x["p_mw"])
        q = number("loads",n,"q_mvar","ElmLod","qlini","Mvar",x["q_mvar"])
        require(same(field("ElmLod",n,"scale0",""),1.) and field("ElmLod",n,"typ_id","TypLod,TypLodind,TypLodwecc") is None and
                same([state[n][k] for k in ("plini","qlini","scale0")],[p,q,1.]), "重开负荷与运行快照不同")
        loads[n] = complex(p,q)
    for x in d["lines"]:
        n, t = x["name"], x["type"]
        connection("ElmLne",n,"bus1",x["frm"])
        connection("ElmLne",n,"bus2",x["to"])
        require(field("ElmLne",n,"typ_id","TypLne,TypTow,TypGeo,TypCabsys")==["TypLne",t]
                and project in paths[t] and paths[t].endswith("\\"+t+".TypLne")
                and same(field("ElmLne",n,"nlnum",""),1) and same(field("TypLne",t,"frnom","Hz"),hz),
                "线路类型、并联数或频率不同")
        lengths[n] = number("lines",n,"km","ElmLne","dline","km",x["km"])
        types[t] = {k:number("line_types",t,k,"TypLne",attr,unit,d["line_types"][t][k],factor)
                    for k,attr,unit,factor in (("r1","rline","Ohm/km",1),("x1","xline","Ohm/km",1),
                                               ("c1_nf","cline","uF/km",1000))}
    return (hz,loads,lengths,types), refs


def admittance(d, lf, params):
    """相电压 kV，三相负荷 MVA，正序线路 π 型。电源电流直接取实测，导纳中不再扣发电。"""
    hz, loads, lengths, types = params
    y = {(b,k):0j for b in lf for k in lf}
    for x in d["loads"]:
        b = x["bus"]
        y[b,b] += loads[x["name"]].conjugate()/lf[b]["row"]["u_kv"]**2
    for x in d["lines"]:
        a,b,t,km = x["frm"],x["to"],types[x["type"]],lengths[x["name"]]
        series = 1/(km*complex(t["r1"],t["x1"]))
        half = 1j*math.pi*hz*t["c1_nf"]*1e-9*km
        for i,j in ((a,b),(b,a)):
            y[i,i] += series+half
            y[i,j] -= series
    return y


def invert_zero(y, f, w, src):
    """只用非故障节点的方程；本网络每处故障恰有一个电压读数非零的相邻母线。"""
    def balance(v):
        return {b:src[b]-sum(y[b,k]*v[k] for k in w) for b in w}

    raw = balance(w)
    neighbors = [b for b in w if b!=f and w[b] and y[b,f]]
    leaves = [b for b in w if b!=f and not w[b]]
    require(w[f]==0 and len(neighbors)==1 and all(not src[b] and y[b,f] and
            not any(y[b,k] for k in w if k not in (b,f)) for b in leaves), "零电压或邻接关系超出反推范围")
    adj, = neighbors
    v = w.copy()
    v[f] = raw[adj]/y[adj,f]
    roles = {b:"非故障点核对" for b in w}
    roles[f],roles[adj] = "故障电流核对","邻点反推"
    for b in leaves:
        v[b] = -y[b,f]*v[f]/y[b,b]
        roles[b] = "无源末端反推"
    return raw, v, balance(v), roles, adj


def local_sources(rows, f, adj, v, currents, basis):
    """用每一台异母线电源单独定公共角；同母线电流不参与定角或反推故障点电压。"""
    result = []
    for r in rows:
        if r["fault"]!=f or not r["same_bus"]:
            continue
        coeff = complex(r["lf_p_mw"],-r["lf_q_mvar"])/r["lf_kv"]**2
        for ref in rows:
            if ref["fault"]!=f or ref["same_bus"]:
                continue
            angle = ref["aligned_deg"]-r["lf_angle_deg"]
            j = cmath.rect(r["command_ka"],math.radians(angle))
            diff = currents[f,r["source"]]-j
            require(coeff and v and ref["bus"]==adj, "反推缺电压项或定角电源不在所用邻点")
            result.append(dict(case_id=r["case_id"],confidence="C",formal_use=False,parameters=basis,
                               fault=f,source=r["source"],angle_source=ref["source"],command_deg=angle,
                               measured_zero_error_ka=abs(diff),conditional_error_ka=abs(diff-coeff*v),
                               from_current_phase_kv=abs(diff/coeff),from_neighbor_phase_kv=abs(v),
                               from_current_deg=math.degrees(cmath.phase(diff/coeff)),
                               from_neighbor_deg=math.degrees(cmath.phase(v)),
                               voltage_vector_difference_kv=abs(diff/coeff-v),current_ref=r["current_ref"],
                               angle_ref=ref["current_ref"],neighbor=adj,voltage_ref=ref["voltage_ref"],
                               zero_voltage_ref=r["voltage_ref"],lf_bus_ref=r["lf_bus_ref"],
                               lf_source_ref=r["lf_source_ref"]))
    return result


def node_balance(extra, d, lf, voltages, w_bus, currents, rows):
    stored, refs = parameters(extra,d,lf)
    original = (d["f_hz"],{x["name"]:complex(x["p_mw"],x["q_mvar"]) for x in d["loads"]},
                {x["name"]:x["km"] for x in d["lines"]},d["line_types"])
    faults = unique((x for x in extra if x["event"]=="sc_observation"),"label")
    nodes, sources = [], []
    summary = dict(confidence="C",formal_use=False,post_hoc=True)
    for basis, params in (("中立输入",original),("重开回读",stored)):
        y = admittance(d,lf,params)
        for f in lf:
            w = {b:w_bus[f,b] for b in lf}
            src = {b:sum((currents[f,x["name"]] for x in d["converters"] if x["bus"]==b),0j) for b in lf}
            raw, v, trial, roles, adj = invert_zero(y,f,w,src)
            sources.extend(local_sources(rows,f,adj,v[f],currents,basis))
            point = faults["N05-C01|"+f+"|3ph|complete",]
            observed = point["fault"]["m:Ikss"]
            for b in lf:
                node = dict(case_id="N05-C01",confidence="C",formal_use=False,parameters=basis,fault=f,bus=b,
                            equation=roles[b],neighbor=adj,measured_pu=voltages[f,b]["fields"]["m:u"]["value"],
                            measured_phase_kv=abs(w[b]),inferred_phase_kv=abs(v[b]) if not w[b] else None,
                            inferred_pu=abs(v[b])*math.sqrt(3)/lf[b]["row"]["un_kv"] if not w[b] else None,
                            inferred_deg=math.degrees(cmath.phase(v[b])) if not w[b] and v[b] else None,
                            raw_net_real_ka=raw[b].real,raw_net_imag_ka=raw[b].imag,
                            conditional_net_real_ka=trial[b].real,conditional_net_imag_ka=trial[b].imag,
                            measured_fault_ka=observed if b==f else None,raw_net_ka=abs(raw[b]),
                            conditional_net_ka=abs(trial[b]),raw_error_ka=abs(raw[b])-observed if b==f else abs(raw[b]),
                            conditional_error_ka=abs(trial[b])-observed if b==f else abs(trial[b]),
                            voltage_ref=voltages[f,b]["ref"],lf_ref=lf[b]["ref"],fault_ref=point["ref"],
                            current_refs=";".join(r["current_ref"] for r in rows if r["fault"]==f and r["bus"]==b))
                nodes.append(node)
        part = [r for r in nodes if r["parameters"]==basis]
        local = [r for r in sources if r["parameters"]==basis]
        check = [r for r in part if r["fault"]==r["bus"]]
        unseen = [r for r in part if r["equation"]=="非故障点核对"]
        require(len(part)==9 and len(check)==3 and len(unseen)==2 and len(local)==4
                and sum(not r["measured_phase_kv"] for r in part)==4 and
                all(abs(r["conditional_error_ka"])<abs(r["raw_error_ka"]) for r in check) and
                all(r["conditional_error_ka"]<r["measured_zero_error_ka"] for r in local),
                "反推量未解释故障电流或同母线电源差额")
        summary[basis] = dict(measured_zeros=sum(not r["measured_phase_kv"] for r in part),
                              raw_nonfault_max_ka=max(r["raw_error_ka"] for r in part if r["bus"]!=r["fault"]),
                              raw_fault_max_abs_ka=max(abs(r["raw_error_ka"]) for r in check),
                              inferred_fault_range_pu=[fn(r["inferred_pu"] for r in check) for fn in (min,max)],
                              conditional_fault_max_abs_ka=max(abs(r["conditional_error_ka"]) for r in check),
                              unused_nonfault_max_ka=max(r["conditional_error_ka"] for r in unseen),
                              source_pairs=len(local),source_raw_max_ka=max(r["measured_zero_error_ka"] for r in local),
                              source_conditional_max_ka=max(r["conditional_error_ka"] for r in local),
                              voltage_vector_max_kv=max(r["voltage_vector_difference_kv"] for r in local))
    summary["parameter_refs"] = refs
    return nodes, sources, summary
