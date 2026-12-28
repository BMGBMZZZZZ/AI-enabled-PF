"""用原始电源读数、支路各端和输入负荷逐岛复算功率。另列非对称故障容量口径。"""
from collections import Counter
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import (CASES, IDS, KEYS, OUT, PF, SOURCES, collect, dump, inputs, matches, neutral,
                         read, read_csv, require, unique, value, write)

SOURCE_CLASSES = {"ext_grids":"ElmXnet","sync_gens":"ElmSym","converters":"ElmGenstat"}


def dispatch(d,case,records,plan,*,fault_types=None):
    """按工况表重建运行方式；早期 N01 仅存线路状态，另核对 SP-04 的两次切换。"""
    cid = case["case_id"]
    off,sw = neutral.state(d,case)
    require(plan["case"]==case and not plan["complete"],"现场工况与工况表不同："+cid)
    if cid in IDS:
        require(not plan["keys"] and not sw and float(case["load_scale"])==1,"分岛补测计划不同")
        primary = read(4)
        top, = [r for r in primary if r["event"]=="topology" and r["case_id"]==cid]
        require(top["outserv"]=={r["name"]:int(r["name"] in off) for r in d["lines"]},"早期拓扑记录错误")
        return top["ref"]
    require(plan["keys"]==[list(k) for k in neutral.faults(d,case)
                           if fault_types is None or k[1] in fault_types],"原文故障计划不符")
    start,applied,end = [next(x for x in records if x["event"]=="state" and x["label"]==cid+"-"+k)
                         for k in ("initial","applied","restored")]
    require(start["values"]==end["values"] and start["line"]<applied["line"]<plan["line"]<end["line"]
            and all(r["scenario"] is None and r["network"]==d["id"] for r in (start,applied,end)),
            "运行方式未恢复："+cid)
    groups = neutral.islands(d,case)
    top, = [x for x in records if x["event"]=="topology" and x["case_id"]==cid]
    require(top["groups"]==groups,"分岛或参考机不符")
    state = applied["values"]
    for s in neutral.SECTIONS[1:]:
        for x in d[s]:
            name = x["name"]
            fields = state[name]
            if s=="switches":
                require(fields["on_off"]==int(sw[name]),"开关不符："+name)
                continue
            require(fields["outserv"]==int(name in off),"投退不符："+name)
            if s=="loads":
                require(all(matches(fields[k],float(v)) for k,v in
                            (("plini",x["p_mw"]),("qlini",x["q_mvar"]),("scale0",case["load_scale"]))),
                        "负荷缩放或设定不符")
            if s in ("trafos","trafos3w"):
                require(not fields["ntrcn"] and fields["nntap" if s=="trafos" else "n3tap_h"]==x["tap_pos"],
                        "档位或调节模式不符")
            if s in SOURCE_CLASSES:
                ref = s=="ext_grids" or name==case["reference_source"]
                mode = "SL" if ref else ("PV" if s=="sync_gens" else "PQ")
                require(fields["bustp"]==mode and (mode=="PQ" or matches(fields["usetp"],float(x["u_set_pu"]))),
                        "电源控制模式或设定不符："+name)
                if ref:
                    require(fields["phiini"]==0,"相角不符")
                elif x["p_mw"] is not None:
                    require(matches(fields["pgini"],x["p_mw"]*float(case["gen_scale"])),"有功调度不符")
                    if mode=="PQ":
                        require(matches(fields["qgini"],float(x["q_mvar"])),"无功调度不符")
    for key,spec in d["line_types"].items():
        require(state[key]["rtemp"]==spec["end_temp_c"],"运行时末温不符")
    return applied["ref"]


def balance(d,case,batch,refs):
    cid = case["case_id"]
    groups = [g for g in neutral.islands(d,case) if g["reference"]]
    off,sw = neutral.state(d,case)
    point = batch[0]
    record, = point["events"]["sources_lf"]
    readings = record["values"]
    sources = {x["name"]:(SOURCE_CLASSES[s],x) for s in SOURCE_CLASSES for x in d[s]}
    require(set(readings)=={n for g in groups for n in g["external"]+g["synchronous"]+g["converters"]},
            "电源量测不完整："+cid)
    buses = {x["row"]["bus"]:x["row"] for x in point["events"]["lf_bus"]}
    branches = point["events"]["lf_branch"]
    open_ends = {(x["element"],x["bus"]) for x in d["switches"] if x["kind"]!="bus_bus" and not sw[x["name"]]}
    rows,measurements = [],[]
    for group in groups:
        names = group["buses"]
        island, = {buses[b]["island"] for b in names}
        ref, = group["reference"]
        supply = 0j
        nodal = {b:0j for b in names}
        for n in group["external"]+group["synchronous"]+group["converters"]:
            cls,x = sources[n]
            meter = readings[n]
            p,q,i = [value(point,cls,n,"m:"+k+":bus1",u) for k,u in (("P","MW"),("Q","Mvar"),("I","kA"))]
            require((p,q,i,n==ref)==tuple(meter[k] for k in ("p_mw","q_mvar","i_ka","reference")),
                    "电源原始值或标识不符："+n)
            supply += complex(p,q)
            nodal[x["bus"]] += complex(p,q)
            apparent = math.hypot(p,q)
            measurements.append(dict(case_id=cid,island=island,source=n,pf_class=cls,bus=x["bus"],reference=n==ref,
                                     p_mw=p,q_mvar=q,i_ka=i,s_mva=apparent,rated_mva=x.get("sn_mva",""),
                                     s_minus_ui_mva=apparent-math.sqrt(3)*buses[x["bus"]]["u_kv"]*i,
                                     measurement_ref=point["measure"][cls,n,"m:P:bus1"][1]))
        scale = float(case["load_scale"])
        load,motor,capacitor = 0j,0j,0.
        for x in d["loads"]+d["motors"]:
            if x["name"] not in group["loads"]:
                continue
            if "p_el_mw" in x:
                demand = complex(x["p_el_mw"],x["q_mvar"])
                motor += demand
            else:
                demand = complex(x["p_mw"],x["q_mvar"])*scale
                load += demand
            nodal[x["bus"]] -= demand
        for x in d["shunts"]:
            if x["name"] not in off and x["bus"] in names:
                q = x["q_mvar_rated"]*(buses[x["bus"]]["u_kv"]/x["un_kv"])**2
                capacitor += q
                nodal[x["bus"]] += 1j*q
        net = 0j
        branch_refs = []
        for raw in branches:
            br = raw["row"]
            # 开路端与名义母线分离，整个支路归入仍连接的岛。包括另一端的数值残余。
            ends = [s for s in ("from","to","third") if br[s+"_bus"]]
            connected = {br[s+"_bus"] for s in ends if (br["element"],br[s+"_bus"]) not in open_ends}
            require(connected and (not connected.intersection(names) or connected.issubset(names)),"支路跨岛")
            if connected.issubset(names):
                branch_refs.append(raw["ref"])
                for s in ends:
                    power = complex(br["p_"+s+"_mw"],br["q_"+s+"_mvar"])
                    net += power
                    bus = br[s+"_bus"]
                    if bus not in connected:
                        bus, = connected
                    nodal[bus] -= power
        # 合母联没有单独的功率通道，合并同一电位的两母线后检查节点平衡。
        for x in d["switches"]:
            if x["kind"]=="bus_bus" and sw[x["name"]] and x["bus"] in names:
                a,b = x["bus"],x["element"]
                nodal[a+"+"+b] = nodal.pop(a)+nodal.pop(b)
        residual = supply+1j*capacitor-load-motor-net
        require(math.isfinite(abs(residual)) and abs(sum(nodal.values())-residual)<1e-12,"节点功率合计与分岛不同")
        maximum = max(nodal,key=lambda b:abs(nodal[b]))
        rows.append(dict(case_id=cid,island=island,buses=";".join(names),reference=ref,
                         source_p_mw=supply.real,source_q_mvar=supply.imag,load_p_mw=load.real,load_q_mvar=load.imag,
                         motor_p_mw=motor.real,motor_q_mvar=motor.imag,capacitor_mvar=capacitor,
                         loss_mw=net.real,branch_q_mvar=net.imag,p_residual_kw=1000*residual.real,
                         q_residual_kvar=1000*residual.imag,residual_kva=1000*abs(residual),
                         largest_node=maximum,largest_node_kva=1000*abs(nodal[maximum]),
                         state_ref=refs,source_ref=record["ref"],first_branch_ref=branch_refs[0] if branch_refs else ""))
    return rows,measurements


def operating():
    tests = inputs()
    totals,measured = [],[]
    cases = set()
    limits = unique(read_csv(OUT/"generator-limits.csv"),"case_id source")
    for n,s in [*SOURCES[1:],(7,"partition")]:
        records = read(n,s)
        plan = unique((dict(x,case_id=x["case"]["case_id"]) for x in records if x["event"]=="plan"),"case_id")
        for cid,points in collect(records,tests).items():
            require(cid not in cases,"重复潮流工况")
            cases.add(cid)
            case = tests[cid]
            data = neutral.network(case["network"].split("_")[0])
            reference = dispatch(data,case,records,plan[cid,])
            groups,sources = balance(data,case,points,reference)
            totals.extend(groups)
            measured.extend(sources)
    require(cases==set(tests),"未复算全部工况")
    indexed = unique(measured,"case_id source")
    for key,limit in limits.items():
        require(all(indexed[key][k]==float(limit[k]) for k in ("p_mw","q_mvar")),"补测出力不符")
    above, = [key for key,x in limits.items() if x["exceeds"]=="True"]
    cid,name = above
    row, = [x for x in totals if x["case_id"]==cid and x["reference"]==name]
    equipment = limits[above]
    fixed = sum(x["p_mw"] for x in measured if x["case_id"]==cid and x["island"]==row["island"] and not x["reference"])
    estimate = row["load_p_mw"]+row["motor_p_mw"]+row["loss_mw"]-fixed
    actual,maximum = float(equipment["p_mw"]),float(equipment["pmax_mw"])
    require(estimate>maximum and actual>maximum and row["load_p_mw"]-fixed>maximum,"越限不能由原调度解释")
    write(OUT/"island-balance.csv",totals)
    write(OUT/"source-power.csv",measured)
    return dict(cases=len(cases),live_islands=len(totals),source_rows=len(measured),
                largest_island_residual=max(totals,key=lambda x:x["residual_kva"]),
                largest_node_kva=max(x["largest_node_kva"] for x in totals),
                largest_abs_s_minus_ui_mva=max(abs(x["s_minus_ui_mva"]) for x in measured),
                overlimit=dict(**row,fixed_mw=fixed,reference_pmax_mw=maximum,estimated_reference_mw=estimate,
                               measured_reference_mw=actual,excess_mw=actual-maximum,
                               excess_without_losses_mw=row["load_p_mw"]-fixed-maximum,
                               rating_ref=equipment["ref"]))


def capacity():
    tests = inputs()
    refs = unique(read_csv(CASES/"expected/sc_results.csv"),KEYS["sc_results"])
    origin = unique(read_csv(OUT/"provenance.csv"),"kind key")
    phase = unique(read_csv(OUT/"phases.csv"),"case_id location fault_type")
    results = []
    for key,row in unique(read_csv(PF/"sc_results.csv"),KEYS["sc_results"]).items():
        cid,bus,ft,_,_ = key
        d = neutral.network(tests[cid]["network"].split("_")[0])
        un, = [x["un_kv"] for x in d["buses"] if x["name"]==bus]
        base = math.sqrt(3)*un
        reference = refs[key]
        i,ir = [float(x["ikss_ka"]) for x in (row,reference)]
        s,sr = [float(x["skss_mva"]) for x in (row,reference)]
        selected = ""
        if ft!="3ph":
            ph = phase[cid,bus,ft]
            selected = ph["selected"]
            a,b,c = (float(ph[k+"_ka"]) for k in "ABC")
            require((ft=="1ph_g" and a==i and b==c==0 and selected=="A") or
                    (ft=="2ph" and b==c==i and a==0 and selected=="B"),"非对称选相或基准改变")
            if ft=="1ph_g":
                g, = [x for x in neutral.islands(d,tests[cid]) if bus in x["buses"]]
                require(not (g["converters"] or g["synchronous"] or d["trafos3w"] or d["shunts"]),
                        "接地故障范围包含未核定设备")
        ratio = s/(base*i)
        require(matches(ratio,1. if ft=="3ph" else 1/3),"容量与相电流不符")
        results.append(dict(case_id=cid,location=bus,fault_type=ft,phase=selected,un_kv=un,
                            pf_ka=i,pf_mva=s,pf_ratio=ratio,ref_ka=ir,ref_mva=sr,ref_ratio=sr/(base*ir) if ir else "",
                            ref_delta_mva=sr-base*ir,result_ref=origin["短路","|".join(key)]["result_ref"]))
    require(len(results)==len(refs) and len(phase)==sum(bool(x["phase"]) for x in results),"故障量核对不全")
    write(OUT/"fault-capacity.csv",results)
    stats = {}
    for ft in dict.fromkeys(x["fault_type"] for x in results):
        group = [x for x in results if x["fault_type"]==ft]
        stats[ft] = dict(points=len(group),reference_zeros=sum(x["ref_ka"]==0 for x in group))
        for k in ("pf_ratio","ref_ratio"):
            values = [x[k] for x in group if x[k]!=""]
            stats[ft][k] = [min(values),max(values)]
    return stats


def screens():
    rows = read_csv(OUT/"operating-screen.csv")
    expected = {}
    for name,key,field,unit,lower,upper in (("lf_bus","bus","u_pu","p.u.",.95,1.05),
                                           ("lf_branch","element","loading_pct","%",0,100)):
        for r in read_csv(CASES/("expected/"+name+".csv")):
            if r[field] and not lower<=float(r[field])<=upper:
                expected[r["case_id"],r[key],unit] = float(r[field])
    by_key = unique(rows,"case_id object unit")
    require(by_key.keys()==expected.keys(),"运行筛查位置与独立参考表不同")
    suite = neutral.suite()
    result = []
    for key,r in by_key.items():
        actual = float(r["value"])
        require((expected[key]-float(r["limit"]))*(actual-float(r["limit"]))>0,"越限方向不同")
        result.append(dict(**r,reference=expected[key],normal=suite[key[0]]["expect"].startswith("ok"),
                           direction="高" if actual>float(r["limit"]) else "低"))
    write(OUT/"screen-check.csv",result)
    return dict(counts=Counter(x["unit"]+x["direction"] for x in result),normal=sum(x["normal"] for x in result),
                negative=sum(not x["normal"] for x in result),same_keys_and_directions=True)


if __name__=="__main__":
    results = dict(power=operating(),capacity=capacity(),screens=screens())
    dump(OUT/"operating.json",results)
    print(results)
