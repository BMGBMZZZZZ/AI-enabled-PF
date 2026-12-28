"""IEC 三相故障的相量核对。只从输入形成预测，再对照故障母线、设备端与靠近故障点的端口。"""
from collections import Counter
import cmath
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import OUT, SOURCES, collect, dump, inputs, neutral, read, read_csv, require, unique, value, write
from heat_plan import TEST_CASES, incident
from sequence import SQ3, bus_matrix, coefficient

CLASSES = {"sync_gens":"ElmSym","converters":"ElmGenstat","motors":"ElmAsm"}


def deg(z):
    return math.degrees(cmath.phase(z))


def distributed(top, z, f, c, injections):
    """以正序电压降 D 为未知量。按每条支路两端电流重新检查全部节点的电流平衡。"""
    current = (c+sum(z[f][j]*a for j,a in injections.values()))/z[f][f]
    drop = [row[f]*current-sum(row[j]*a for j,a in injections.values()) for row in z]
    balance = [0j]*len(drop)
    balance[f] -= current
    sources, near = {}, {}
    for name,(j,a) in injections.items():
        balance[j] += a
        sources[name] = a
        if j==f:
            near[name] = a
    for name,(j,imp) in top["supply_z"].items():
        a = drop[j]/imp
        balance[j] += a
        sources[name] = a
        if j==f:
            near[name] = a
    for name,i,j,imp,hi,lo in top["series"]:
        a = (hi*drop[i]-lo*drop[j])/imp
        balance[i] += hi*a
        balance[j] -= lo*a
        if i==f or j==f:
            require(name not in near and i!=j,"故障端口重名或自环")
            near[name] = hi*a if i==f else -lo*a
    kcl = max(map(abs,balance))
    require(kcl < 1e-8 and abs(drop[f]-c)<1e-10,"正序节点平衡或故障约束不满足")
    return current,sources,near,kcl


def models(tests):
    """1 MVA、各侧标称电压基准。跨变压器只比较设备侧模值，端口相角统一在故障侧。"""
    result, limits = {}, {}
    for cid,case in tests.items():
        if not case["expect"].startswith("ok") or case["calc"]=="lf":
            continue
        d = neutral.network(case["network"].split("_")[0])
        u = {x["name"]:x["un_kv"] for x in d["buses"]}
        devices = {x["name"]:x for s in ("motors","converters","sync_gens") for x in d[s]}
        minimum = case["sc_minmax"]=="min"
        for group in neutral.islands(d,case):
            locations = [b for b,k in neutral.faults(d,case) if k=="3ph" and b in group["buses"]]
            if not locations:
                continue
            require(group["reference"] and not group["missing_limit"], "故障岛缺参考机或限流倍数")
            if group["converter_only"]:
                # 无外网或同步机的故障岛只核查各机限流值及最小方式的零馈入，不构造阻抗。
                for loc in locations:
                    limits[cid,loc] = {n:devices[n]["i_rated_ka"]*devices[n]["k_limit"]
                                       for n in group["converters"]}
                continue
            top = {}
            idx,z,_ = bus_matrix(d,case,group,topology=top)
            wanted = group["synchronous"]+group["converters"]+[x["name"] for x in d["motors"]
                                                                if x["name"] in group["loads"]]
            for loc in locations:
                f = idx[loc]
                c = coefficient(u[loc],minimum)
                ib = 1/(SQ3*u[loc])
                injections = {}
                # 假设每个变流器经转移阻抗送至故障点后，与 c/Zff 同相。
                for n in group["converters"] if not minimum else ():
                    q = devices[n]
                    j = idx[q["bus"]]
                    mag = SQ3*u[q["bus"]]*q["k_limit"]*q["i_rated_ka"]
                    injections[n] = j,cmath.rect(mag,-cmath.phase(z[f][j]))
                total,src,ports,err = distributed(top,z,f,c,injections)
                plain,base,passive,err0 = distributed(top,z,f,c,{})
                require(abs(sum(ports.values())-total)<1e-8 and abs(sum(passive.values())-plain)<1e-8,
                        "故障点来路相量不闭合")
                terminal = {}
                for n in wanted:
                    item = devices[n]
                    b = item["bus"]
                    if n not in src:
                        require(minimum and ("i_lr_pu" in item or "k_limit" in item),"缺失电压源")
                    terminal[n] = dict(bus=b,un_kv=u[b],phasor=src.get(n,0j)/(SQ3*u[b]),
                                       plain=base.get(n,0j)/(SQ3*u[b]))
                near = {}
                if cid in TEST_CASES:
                    for q in incident(d,case,loc):
                        n = q["element"]
                        near[n,q["port"]] = ports[n]*ib,passive.get(n,0j)*ib
                    require(abs(sum(v for v,b in near.values())-total*ib)<1e-8,"端口覆盖不全")
                result[cid,loc] = dict(z=z[f][f]*u[loc]**2,current=total*ib,plain=plain*ib,
                                       source=terminal,ports=near,kcl=max(err,err0),minmax=case["sc_minmax"])
    require(len(result)==183 and len(limits)==7 and not result.keys() & limits.keys(),"三相故障范围变化")
    return result,limits


def observed_impedance(p,loc):
    if p["events"]["impedance"]:
        r, = p["events"]["impedance"]
        require(r["obj"]==["ElmTerm",loc] and all(r["fields"][k]["unit"]=="Ohm" for k in ("m:R","m:X")),
                "早期阻抗观测侧或单位不同")
        return complex(*(r["fields"][k]["value"] for k in ("m:R","m:X"))),r["ref"]
    refs = {p["measure"]["ElmTerm",loc,k][1] for k in ("m:R","m:X")}
    ref, = refs
    return complex(*(value(p,"ElmTerm",loc,k,"Ohm") for k in ("m:R","m:X"))),ref


def compare_primary(predictions,limits,tests):
    points, sources, screens = [], [], []
    reference = unique(read_csv(OUT/"sequence.csv"),"case_id location fault_type")
    ports = unique(read_csv(OUT/"ports.csv"),"network element port")
    for num,stage in SOURCES:
        for cid,batch in collect(read(num,stage),tests).items():
            d = neutral.network(tests[cid]["network"].split("_")[0])
            devices = {q["name"]:(CLASSES[s],q["bus"]) for s in CLASSES for q in d[s]}
            for p in batch[1:]:
                loc,ft = p["keys"]
                record, = p["events"]["sc_results"]
                observed = {}
                for cls,n,k in p["measure"]:
                    if k!="m:Ikss:bus1":
                        continue
                    port = ports[d["id"],n,"bus1"]
                    require((cls,port["bus"])==devices[n] and port["pf_class"]==cls and n not in observed,
                            "源端设备身份、所在母线或端口不符")
                    observed[n] = value(p,cls,n,k,"kA")
                    require(observed[n]>=0,"源端电流为负")
                if ft!="3ph":
                    require(not observed,"存在其他相制的源端实测，需单列")
                    continue
                reading = value(p,"ElmTerm",loc,"m:Ikss","kA")
                if num==4:
                    require(not p["events"]["sc_observation"],"早期源端记录口径变化")
                else:
                    r, = p["events"]["sc_observation"]
                    require(r["label"]==p["solve"]["label"] and r["source_ka"]==observed,
                            "原始设备端电流与当次汇总不符")
                if record["row"]["confidence"]=="C":
                    bound = limits[cid,loc]
                    require(observed.keys()==bound.keys(),"纯变流器岛观测不完整")
                    for name,obs in observed.items():
                        m = tests[cid]["sc_minmax"]
                        expected = 0. if m=="min" else bound[name]
                        source = ("ElmGenstat",name,"m:Ikss:bus1")
                        screens.append(dict(case_id=cid,location=loc,minmax=m,name=name,confidence="C",
                                            pf_class=source[0],bus=devices[name][1],port="bus1",
                                            input_limit_ka=bound[name],check_ka=expected,pf_ka=obs,
                                            delta_ka=obs-expected,bus_ka=reading,
                                            bus_minus_source_sum_ka=reading-sum(observed.values()),
                                            source_ref=p["measure"][source][1],result_ref=record["ref"]))
                    continue
                model = predictions[cid,loc]
                z,ref = observed_impedance(p,loc)
                predicted = model["z"]
                root = reference[cid,loc,ft]
                require(root["result_ref"]==record["ref"] and reading==float(root["pf_ka"])
                        and abs(abs(model["current"])-float(root["model_ka"]))<1e-10,
                        "相量解与模值解或原始故障不一致")
                key = dict(case_id=cid,location=loc,minmax=model["minmax"])
                points.append(dict(**key,pf_r_ohm=z.real,pf_x_ohm=z.imag,model_r_ohm=predicted.real,
                                   model_x_ohm=predicted.imag,z_error_ohm=abs(z-predicted),
                                   z_error_relative=abs(z/predicted-1),model_deg=deg(model["current"]),
                                   voltage_only_ka=abs(model["plain"]),model_ka=abs(model["current"]),
                                   pf_ka=reading,delta_ka=reading-abs(model["current"]),kcl_pu=model["kcl"],
                                   impedance_ref=ref,result_ref=record["ref"]))
                # SP-04 专门在电机所在母线取支路电流；后续批次逐点测各在线机组。
                expected = {n for n,t in model["source"].items() if num!=4 or t["bus"]==loc}
                require(observed.keys()==expected,"电源集合或所属故障不同")
                for name,obs in observed.items():
                    data = model["source"][name]
                    cls,bus = devices[name]
                    source = (cls,name,"m:Ikss:bus1")
                    require(bus==data["bus"] and value(p,*source,"kA")==obs,"电源测量与汇总不符")
                    sources.append(dict(**key,name=name,pf_class=cls,bus=bus,port="bus1",un_kv=data["un_kv"],
                                        voltage_only_ka=abs(data["plain"]),model_ka=abs(data["phasor"]),pf_ka=obs,
                                        delta_ka=obs-abs(data["phasor"]),source_ref=p["measure"][source][1],
                                        result_ref=record["ref"]))
    require(unique(points,"case_id location").keys()==predictions.keys() and len(sources)==63
            and {(x["case_id"],x["location"]) for x in screens}==limits.keys() and len(screens)==18,
            "原始故障阻抗或源端幅值覆盖不同")
    unique(sources+screens,"case_id location name")
    write(OUT/"fault-impedance.csv",points)
    write(OUT/"source-ikss.csv",sources)
    write(OUT/"source-limits.csv",screens)
    return points,sources,screens


def peak_trials(a,b,k,peak):
    """a：含电流源的端口相量；b：电流源停用时同一端口的相量。"""
    require(abs(a)>0 and 1.02<k<=2,"无法作峰值分解")
    projection = (b*a.conjugate()).real/abs(a)
    projected = math.sqrt(2)*(abs(a)+(k-1)*projection)
    vector = math.sqrt(2)*abs(a+(k-1)*b)
    scalar = math.sqrt(2)*(k*abs(b)+abs(a-b))
    return dict(voltage_only_ka=abs(b),voltage_only_deg=deg(b) if abs(b)>1e-12 else "",
                added_ka=abs(a-b),projection_ka=projection,kappa=k if abs(b)>1e-12 else "",
                measured_peak_ka=peak,projected_peak_ka=projected,projection_residual_ka=peak-projected,
                vector_peak_ka=vector,vector_residual_ka=peak-vector,
                scalar_peak_ka=scalar,scalar_residual_ka=peak-scalar)


def port_vectors(predictions):
    """对故障侧端口核对电流相量，事后检验交流分量在总相量方向的投影。"""
    actual = unique(read_csv(OUT/"feeder-test.csv"),"case_id location element port")
    physical = unique(read_csv(OUT/"feeder-physics.csv"),"case_id location element port")
    common = unique(read_csv(OUT/"peak-thermal-model.csv"),"case_id location fault_type")
    branches = unique(read_csv(OUT/"peak-feeders.csv"),"case_id location fault_type source")
    rows = []
    for (cid,loc),model in predictions.items():
        for (name,side),(a,b) in model["ports"].items():
            key = cid,loc,name,side
            obs, extra = actual[key],physical[key]
            sign = int(extra["sign_into_bus"])
            measured = sign*cmath.rect(float(obs["initial_ka"]),math.radians(float(obs["angle_deg"])))
            peak = float(obs["peak_ka"])
            sample = common[cid,loc,"3ph"]
            k = float(sample["common_kappa"])
            require(obs["route"]==sample["branch_model"] and obs["measurement_ref"]==extra["measurement_ref"],
                    "端口与诊断原文不符")
            if obs["route"]=="分路相加" and obs["model"]!="另加变流器":
                k = float(branches[cid,loc,"3ph",obs["sources"]]["kappa"])
            rows.append(dict(case_id=cid,location=loc,element=name,port=side,route=obs["route"],
                             sign_into_bus=sign,model_ka=abs(a),model_deg=deg(a),measured_ka=abs(measured),
                             measured_deg=deg(measured),vector_error_ka=abs(measured-a),
                             angle_error_deg=math.remainder(deg(measured)-deg(a),360),
                             **peak_trials(a,b,k,peak),measurement_ref=obs["measurement_ref"]))
    require(unique(rows,"case_id location element port").keys()==actual.keys()==physical.keys() and len(rows)==47,
            "端口预测缺项")
    write(OUT/"port-vectors.csv",rows)
    return rows


def pair_check(tests,ports):
    """事后用实测相量替换模型量，比较两次只差变流器投退的同一共同等值端口。"""
    cid,off = "N03-C01","N03-C03"
    keys = ("network","switch_overrides","load_scale","gen_scale","reference_source","sc_minmax",
            "sc_locations","sc_method")
    require(all(tests[cid][k]==tests[off][k] for k in keys) and not tests[cid]["outage"] and
            set(neutral.split(tests[off]["outage"]))=={x["name"] for x in neutral.network("N03")["converters"]},
            "对照工况不只改变变流器投退")
    by_port = unique(ports,"case_id location element port")
    totals = unique(read_csv(OUT/"feeder-totals.csv"),"case_id location")
    pairs = []
    for (case,loc,element,port),row in by_port.items():
        if case!=cid or row["route"]!="共同等值":
            continue
        base = by_port.get((off,loc,element,port))
        if not base:
            require(element in neutral.split(tests[off]["outage"]),"缺少对照端口")
            continue
        require(row["sign_into_bus"]==base["sign_into_bus"] and
                abs(row["voltage_only_ka"]-base["model_ka"])<1e-10 and
                abs(math.remainder(row["voltage_only_deg"]-base["model_deg"],360))<1e-9,
                "对照端口或输入阻抗不同")
        t = totals[cid,loc]
        k = 1.02+.98*math.exp(-3*float(t["bus_peak_rx"]))
        a,b = (cmath.rect(p["measured_ka"],math.radians(p["measured_deg"])) for p in (row,base))
        pairs.append(dict(case_id=cid,baseline=off,location=loc,element=element,port=port,
                          total_ka=abs(a),total_deg=deg(a),relative_angle_deg=deg(a/b),
                          **peak_trials(a,b,k,row["measured_peak_ka"]),measurement_ref=row["measurement_ref"],
                          baseline_ref=base["measurement_ref"],rx_ref=t["bus_ref"]))
    require(len(pairs)==4,"共同等值有实测对照的端口数不同")
    write(OUT/"paired-peaks.csv",pairs)
    return pairs


def diesel(predictions):
    """以实测和独立预测分别计算幅值相减与柴油机贡献的差额。"""
    raw = read(7,"angles")
    checks, rows = [], []
    baseline = unique(read_csv(OUT/"diesel.csv"),"location")
    totals = unique(read_csv(OUT/"feeder-totals.csv"),"case_id location")
    primary = unique(read_csv(OUT/"source-ikss.csv"),"case_id location name")
    for i,r in enumerate(raw):
        if r["event"]!="peak_context" or r["case_id"]!="N09-C02":
            continue
        cid,loc = r["case_id"],r["location"]
        model = predictions[cid,loc]
        require({a["bus"] for a in model["source"].values()}=={"M11"} and
                len({a["un_kv"] for a in model["source"].values()})==1,
                "异压侧相量不可直接求和")
        terminal = raw[i-1]
        t = totals[cid,loc]
        require(terminal["event"]=="peak_fields" and terminal["obj"]==["ElmTerm",loc] and
                all(terminal["fields"][attr]["value"]==float(t[key]) and terminal["fields"][attr]["unit"]==unit
                    for attr,key,unit in (("m:Ikss","bus_initial_ka","kA"),("m:phii","bus_deg","deg"),
                                          ("m:ip","bus_peak_ka","kA"))),
                "两次补测的母线量或故障点不同")
        sources = {}
        for entry in raw[i+1:i+1+len(model["source"])]:
            cls,name = entry["obj"]
            f = entry["fields"]
            ref = primary[cid,loc,name]
            require(entry["event"]=="infeed_angle" and name not in sources and
                    cls==ref["pf_class"] and f["m:Ikss:bus1"]["value"]==float(ref["pf_ka"]) and
                    [f[k+":bus1"]["unit"] for k in ("m:Ikss","m:phii","m:ip","m:I")]==["kA","deg","kA","kA"]
                    and all(math.isfinite(q["value"]) for q in f.values())
                    and f["m:I:bus1"]["value"]==f["m:Ikss:bus1"]["value"]>0 and f["m:ip:bus1"]["value"]>=0,
                    "源侧相角记录有误")
            a = model["source"][name]["phasor"]
            z = cmath.rect(f["m:Ikss:bus1"]["value"],math.radians(f["m:phii:bus1"]["value"]))
            sources[name] = z
            checks.append(dict(case_id=cid,location=loc,source=name,pf_class=cls,model_ka=abs(a),model_deg=deg(a),
                               pf_ka=abs(z),pf_deg=deg(z),vector_error_ka=abs(a-z),pf_peak_ka=f["m:ip:bus1"]["value"],
                               device_bus=model["source"][name]["bus"],on_fault_bus=model["source"][name]["bus"]==loc,
                               bus_peak_ka=t["bus_peak_ka"],near_peak_sum_ka=t["sum_peak_ka"],
                               source_ref=entry["ref"],primary_ref=ref["source_ref"],near_refs=t["branch_refs"]))
        require(sources.keys()==model["source"].keys(),"源侧相量不全")
        dg = model["source"]["DG1"]["phasor"]
        inv = sum(q["phasor"] for n,q in model["source"].items() if n!="DG1")
        require(abs(dg+inv-model["current"])<1e-10,"柴油机和变流器合流不符")
        base = baseline[loc,]
        gap = abs(dg+inv)-abs(inv)-abs(dg)
        actual = float(base["delta_ka"])
        measured = cmath.rect(float(t["bus_initial_ka"]),math.radians(float(t["bus_deg"])))
        rows.append(dict(location=loc,dg_model_ka=abs(dg),inv_model_ka=abs(inv),angle_gap_deg=deg(dg/inv),
                         total_model_ka=abs(dg+inv),model_gap_ka=gap,observed_gap_ka=actual,
                         residual_ka=actual-gap,c03_minus_inv_ka=float(base["without_sg_ka"])-abs(inv),
                         measured_kcl_ka=abs(sum(sources.values())-measured),
                         same_fault_gap_ka=abs(sum(sources.values()))-sum(map(abs,sources.values())),
                         case_ref=base["ref"],terminal_ref=terminal["ref"]))
    require(unique(rows,"location").keys()==baseline.keys() and len(checks)==9,"离网诊断不完整")
    write(OUT/"diesel-vectors.csv",rows)
    write(OUT/"source-vectors.csv",checks)
    return rows,checks


def run():
    tests = inputs()
    predicted,limits = models(tests)
    points, sources, screens = compare_primary(predicted,limits,tests)
    ports = port_vectors(predicted)
    pairs = pair_check(tests,ports)
    gaps, vectors = diesel(predicted)

    def maxima(rows,fields):
        return {field:max(abs(row[field]) for row in rows) for field in fields.split()}

    summary = dict(three_phase=len(points),impedance=maxima(points,"z_error_ohm z_error_relative delta_ka kcl_pu"),
                   source_count=len(sources),source_classes=Counter(x["pf_class"] for x in sources),
                   source_zero=sum(x["pf_ka"]==0 for x in sources),source=maxima(sources,"delta_ka"),
                   converter_only=dict(records=len(screens),zero=sum(x["pf_ka"]==0 for x in screens),
                                       **maxima(screens,"delta_ka bus_minus_source_sum_ka")),
                   ports=len(ports),near=maxima(ports,"vector_error_ka angle_error_deg projection_residual_ka "
                                                    "vector_residual_ka scalar_residual_ka"),
                   pairs=len(pairs),paired=maxima(pairs,"projection_residual_ka vector_residual_ka scalar_residual_ka"),
                   diesel=maxima(gaps,"observed_gap_ka residual_ka c03_minus_inv_ka measured_kcl_ka"),
                   same_voltage_sources=len(vectors),remote_sources=sum(not x["on_fault_bus"] for x in vectors),
                   remote_ip_zero=sum(not x["on_fault_bus"] and x["pf_peak_ka"]==0 for x in vectors),
                   angle_check=maxima(vectors,"vector_error_ka"))
    dump(OUT/"infeed.json",summary)
    print(summary)


if __name__=="__main__":
    run()
