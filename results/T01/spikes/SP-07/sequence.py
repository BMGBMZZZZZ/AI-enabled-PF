"""案例限定的序网络复算：独立由中立输入求解，求完才读 PF 和参考结果。"""
import cmath
from collections import Counter
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import CASES, KEYS, OUT, PF, dump, neutral, read_csv, require, unique, write
from physics import impedance, transformer

SQ3 = math.sqrt(3.)


def invert(y):
    """复数消元。返回完整转移阻抗矩阵并独立验算 YZ。"""
    n = len(y)
    rows = [r[:] + [complex(i==j) for j in range(n)] for i,r in enumerate(y)]
    for i in range(n):
        j = max(range(i,n),key=lambda k:abs(rows[k][i]))
        rows[i],rows[j] = rows[j],rows[i]
        t = rows[i][i]
        require(abs(t)>1e-12,"序网中存在浮置节点")
        rows[i] = [x/t for x in rows[i]]
        for j,r in enumerate(rows):
            if j!=i and r[i]:
                rows[j] = [x-r[i]*a for x,a in zip(r,rows[i],strict=True)]
    z = [r[n:] for r in rows]
    error = max(abs(sum(v*z[k][j] for k,v in enumerate(row))-(i==j))
                for i,row in enumerate(y) for j in range(n))
    require(error<1e-9,"矩阵逆残差异常")
    return z,error


def coefficient(u,minimum):
    require(u!=1,"恰好 1 kV 的系数分界需另查")
    return (.9 if u<1 else 1.) if minimum else 1.1


def bus_matrix(d,case,area,zero=False,keep_kg=False,peak=False,topology=None):
    """以 1 MVA 和各母线线电压为基准。合母联合并节点，开端线路保留零序充电。"""
    off,sw = neutral.state(d,case)
    u = {x["name"]:x["un_kv"] for x in d["buses"]}
    buses = area["buses"]
    equipotential = {b:b for b in buses}
    opened = set()
    for q in d["switches"]:
        left,right = q["bus"],q["element"]
        if q["kind"]=="bus_bus":
            if sw[q["name"]] and left in buses:
                a,b = equipotential[left],equipotential[right]
                require(u[left]==u[right],"母联两端额定电压不同")
                equipotential = {k:(a if v==b else v) for k,v in equipotential.items()}
        elif not sw[q["name"]]:
            opened.add((right,left))
    nodes = sorted(set(equipotential.values()))
    idx = {b:nodes.index(v) for b,v in equipotential.items()}
    side = ("hv","mv","lv")
    stars = [x["name"] for x in d["trafos3w"] if x["name"] not in off and x["hv"] in buses]
    order = len(nodes)+len(stars)
    y = [[0j]*order for _ in range(order)]
    mode = case["sc_minmax"]
    minimum = mode=="min"
    freq = {50:20,60:24}[d["f_hz"]]/d["f_hz"] if peak else 1.
    if zero:
        require(not (peak or stars or area["converters"] or area["synchronous"]),"超出本组零序数据范围")
    if topology is not None:
        topology.update(order=order,edges=[],sources={},series=[],supply_z={})

    def at_frequency(z):
        return complex(z.real,freq*z.imag)

    def pair(name,i,j,z,hi=1.,lo=1.):
        z = at_frequency(z)
        if topology is not None:
            topology["edges"].append((i,j))
            topology["series"].append((name,i,j,z,hi,lo))
        y[i][i] += hi*hi/z
        y[j][j] += lo*lo/z
        y[i][j] -= hi*lo/z
        y[j][i] -= hi*lo/z

    def connected(r,b):
        return b in idx and r["name"] not in off and (r["name"],b) not in opened

    def supply(x,group,z):
        i = idx[x["bus"]]
        if topology is not None:
            topology["sources"][x["name"]] = (group,i)
            topology["supply_z"][x["name"]] = (i,at_frequency(z))
        y[i][i] += 1/at_frequency(z)

    for x in d["ext_grids"]:
        b = x["bus"]
        if x["name"] in area["external"]:
            z = impedance(coefficient(u[b],minimum)/x["sk_"+mode+"_mva"],x["rx_"+mode])
            if zero:
                z = z.imag*x["x0x1_"+mode]*complex(x["r0x0_"+mode],1.)
            supply(x,"external",z)
    for x in d["lines"]:
        a,b = x["frm"],x["to"]
        ends = [idx[v] for v in (a,b) if connected(x,v)]
        if not ends:
            continue
        require(u[a]==u[b],"异压线路")
        t = d["line_types"][x["type"]]
        ss = "0" if zero else "1"
        temp = 1+.004*(t["end_temp_c"]-20) if minimum else 1.
        z = complex(t["r"+ss]*temp,t["x"+ss])*x["km"]/u[a]**2
        sh = 1j*math.pi*d["f_hz"]*t["c0_nf"]*1e-9*x["km"]*u[a]**2 if zero else 0j
        if len(ends)==2:
            i,j = ends
            pair(x["name"],i,j,z)
            y[i][i] += sh
            y[j][j] += sh
        else:
            require((x["name"],a) in opened or (x["name"],b) in opened,"未说明断开端")
            y[ends[0]][ends[0]] += sh+sh/(1+z*sh)
    for x in d["trafos"]:
        a,b = x["hv"],x["lv"]
        if not all(connected(x,v) for v in (a,b)):
            continue
        t = d["trafo_types"][x["type"]]
        z,kt = transformer(t)
        mult = 1. if minimum else kt
        if zero:
            require(t["vector"]=="Dyn11" and t["lv_neutral"]=="solid","无对应接地等值")
            r = t["ukr0_pct"]/100
            z0 = complex(r,math.sqrt((t["uk0_pct"]/100)**2-r*r))/t["sn_mva"]
            y[idx[b]][idx[b]] += (u[b]/t["lv_kv"])**2/(mult*z0)
        else:
            pair(x["name"],idx[a],idx[b],mult*z,u[a]/t["hv_kv"],u[b]/t["lv_kv"])
    for x in d["trafos3w"]:
        if x["name"] not in stars:
            continue
        t = d["trafo3w_types"][x["type"]]
        require(all(connected(x,x[k]) for k in side),"三绕组断开需另核对")
        impedances = []
        for a,b in (("mv","lv"),("hv","lv"),("hv","mv")):
            label = a[0]+b[0]
            s = min(t["sn_"+k+"_mva"] for k in (a,b))
            r = t["ukr_"+label+"_pct"]/100
            xeq = math.sqrt((t["uk_"+label+"_pct"]/100)**2-r*r)
            kt = 1. if minimum else .95*1.1/(1+.6*xeq)
            impedances.append(kt*complex(r,xeq)/s)
        for k,z in zip(side,impedances,strict=True):
            pair(x["name"],idx[x[k]],len(nodes)+stars.index(x["name"]),sum(impedances)/2-z,u[x[k]]/t[k+"_kv"])
    if not zero:
        for x in d["sync_gens"]:
            if x["name"] not in area["synchronous"]:
                continue
            b = x["bus"]
            ratio = x["un_kv"]/u[b]
            kg = (1.1/ratio)/(1+x["xd2_pu"]*math.sqrt(1-x["cos_phi_n"]**2))
            r = x["ra_pu"]
            if peak and keep_kg:
                require(x["un_kv"]>1 and x["sn_mva"]<100,"超出本次峰值电阻对照范围")
                r = .07*x["xd2_pu"]
            z = complex(r,x["xd2_pu"])*ratio**2/x["sn_mva"]
            supply(x,"synchronous",z*(kg if keep_kg or not minimum else 1.))
        for x in d["motors"]:
            if minimum or x["name"] not in area["loads"]:
                continue
            b = x["bus"]
            s = x["p_mech_mw"]/(x["eff_pct"]*.01*x["cos_phi"])
            z = impedance((x["un_kv"]/u[b])**2/(s*x["i_lr_pu"]),x["rx"])
            supply(x,"loads",z)
    z,error = invert(y)
    return idx,z,error


def thermal_m(k,hz,tk):
    """对衰减直流分量作平方积分。核对发布版特殊分支，本批无此样本。"""
    require(1.<k<=2 and hz>0 and tk>0,"热效应复算范围外")
    if k>1.99:
        return 0.
    a = 2*hz*tk*math.log(k-1)
    return math.expm1(2*a)/a


def peak_prediction(z,hz,voltage,addition):
    rx = z.real/z.imag*({50:20,60:24}[hz]/hz)
    k = 1.02+.98*math.exp(-3*rx)
    ip = math.sqrt(2)*(k*voltage+addition)
    return rx,k,ip


def separated(top,b,inv,idx):
    """按故障位置判断各来路有无共用阻抗。用于本批径向网的等值检验。"""
    if len(top["edges"])!=top["order"]-1:
        return False
    graph = [[] for _ in range(top["order"])]
    for i,j in top["edges"]:
        graph[i].append(j)
        graph[j].append(i)
    # 在树上移除故障点。机组直接接于故障母线时各自为独立来路。
    ports = [i for group,i in top["sources"].values()]+[idx[q["bus"]] for q in inv]
    marked = {b}
    for start in graph[b]:
        todo,part = [start],set()
        while todo:
            i = todo.pop()
            if i in marked:
                continue
            marked.add(i)
            part.add(i)
            todo.extend(graph[i])
        if sum(i in part for i in ports)>1:
            return False
    require(len(marked)==top["order"],"电气岛标识和阻抗连接不同")
    return True


def separated_peak(d,case,area,b,idx,top,c_base,inv_ka,z,errors):
    """各支路独立馈入时按支路 κ 相加；核对同一故障点导纳和。"""
    currents = []
    traces = []
    peak = math.sqrt(2)*inv_ka
    for name,(group,_) in top["sources"].items():
        single = dict(area,external=[],synchronous=[],loads=[])
        single[group] = [name]
        ind,zj,err = bus_matrix(d,case,single)
        require(ind==idx,"单独来路的索引变化")
        errors.append(err)
        path = zj[b][b]
        ix = c_base/path
        currents.append(ix)
        rx = path.real/path.imag
        k = 1.02+.98*math.exp(-3*rx)
        part = math.sqrt(2)*k*abs(ix)
        peak += part
        traces.append(dict(source=name,rx=rx,kappa=k,ikss_ka=abs(ix),angle_deg=math.degrees(cmath.phase(ix)),ip_ka=part))
    require(abs(sum(currents)-c_base/z)<1e-9,"各电压源路径的复电流和不等于整网等值")
    return peak,traces


def predictions():
    """电流源只在最大方式加入。两种模型独立计算，均不使用任何求解输出定参。"""
    points = {}
    errors = []
    for cid,case in neutral.suite().items():
        if not case["expect"].startswith("ok") or case["calc"]=="lf":
            continue
        d = neutral.network(case["network"].split("_")[0])
        un = {v["name"]:v["un_kv"] for v in d["buses"]}
        minimum = case["sc_minmax"]=="min"
        for area in neutral.islands(d,case):
            plan = [(loc,ft) for loc,ft in neutral.faults(d,case) if loc in area["buses"]]
            if not plan or area["converter_only"]:
                continue
            require(area["reference"] and not area["missing_limit"],"复算岛数据不全")
            top = {}
            idx,zp,err = bus_matrix(d,case,area,topology=top)
            errors.append(err)
            if minimum and area["synchronous"]:
                ir,zr,err = bus_matrix(d,case,area,keep_kg=True)
                require(ir==idx,"正序索引错位")
                errors.append(err)
            else:
                zr = zp
            peak_z = []
            for reference_side in (False,True):
                ind,zc,err = bus_matrix(d,case,area,keep_kg=reference_side,peak=True)
                require(ind==idx,"等效频率索引错位")
                peak_z.append(zc)
                errors.append(err)
            if any(ft=="1ph_g" for _,ft in plan):
                iz,z0,err = bus_matrix(d,case,area,zero=True)
                require(iz==idx,"零序索引错位")
                errors.append(err)
            inv = [q for q in d["converters"] if not minimum and q["name"] in area["converters"]]
            for loc,ft in plan:
                b,u = idx[loc],un[loc]
                c = coefficient(u,minimum)
                i_base = 1/(SQ3*u)
                z = zp[b][b]
                zero = z0[b][b] if ft=="1ph_g" else None
                if ft=="3ph":
                    ratio = 1.
                elif ft=="2ph":
                    ratio = SQ3/2
                else:
                    require(ft=="1ph_g" and z==zr[b][b] and not inv,"接地等值条件不成立")
                    ratio = abs(3*z/(2*z+zero))
                i_voltage = c*i_base*ratio/abs(z)
                i_reference = c*i_base*ratio/abs(zr[b][b])
                # 对参与本组故障的多台变流器，记录各自经转移阻抗到故障点的等效馈入。
                terms,ref_terms = [],[]
                for q in inv:
                    require(ft=="3ph","只对三相短路核对变流器电流")
                    j = idx[q["bus"]]
                    terms.append(abs(zp[b][j]/z)*q["i_rated_ka"]*q["k_limit"]*un[q["bus"]]/u)
                    inj = cmath.rect(q["sn_mva"]*q["k_limit"],-cmath.phase(zr[j][j]))
                    ref_terms.append(i_base*inj*zr[b][j]/zr[b][b])
                key = cid,loc,ft,case["sc_method"],case["sc_minmax"]
                require(key not in points,"复算点重复")
                points[key] = dict(case_id=cid,location=loc,fault_type=ft,minmax=case["sc_minmax"],un_kv=u,c=c,
                    z1_r_ohm=z.real*u*u,z1_x_ohm=z.imag*u*u,z0_r_ohm=zero.real*u*u if zero else "",
                    z0_x_ohm=zero.imag*u*u if zero else "",voltage_ka=i_voltage,ref_voltage_ka=i_reference,
                    converters=len(inv),sum_of_moduli_ka=sum(terms,0.),vector_modulus_ka=abs(sum(ref_terms,0j)),
                    same_rating_sum_ka=sum(map(abs,ref_terms),0.),model_ka=i_voltage+sum(terms),
                    reference_model_ka=i_reference+abs(sum(ref_terms)))
                if ft!="1ph_g":
                    hz = d["f_hz"]
                    rx,k,common = peak_prediction(peak_z[0][b][b],hz,i_voltage,sum(terms))
                    rr,kr,ipr = peak_prediction(peak_z[1][b][b],hz,i_reference,abs(sum(ref_terms)))
                    separate = separated(top,b,inv,idx)
                    route = "独立单路" if separate else "共同等值"
                    ip,parts = common,[]
                    if separate and len(top["sources"])>1:
                        route = "分路相加"
                        ip,parts = separated_peak(d,case,area,b,idx,top,c*i_base*ratio,sum(terms),z,errors)
                    points[key]["heat"] = dict(hz=hz,fc_hz={50:20,60:24}[hz],tk_s=1.,voltage_feeders=len(top["sources"]),
                        branch_model=route,parts=parts,nominal_rx=z.real/z.imag,common_rx=rx,common_kappa=k,
                        common_ip_ka=common,split_effect_ka=ip-common,converter_ip_ka=math.sqrt(2)*sum(terms),
                        model_ip_ka=ip,ref_rx=rr,ref_kappa=kr,ref_model_ip_ka=ipr,
                        ref_model_ith_ka=points[key]["reference_model_ka"]*math.sqrt(1+thermal_m(kr,50,1.)),
                        ref_ith_grid_hz_ka=points[key]["reference_model_ka"]*math.sqrt(1+thermal_m(kr,hz,1.)))
    return points,errors


def run():
    neutral.inputs()
    rows,errors = predictions()
    actual,reference = [unique(read_csv(p/"sc_results.csv"),KEYS["sc_results"]) for p in (PF,CASES/"expected")]
    provenance = unique(read_csv(OUT/"provenance.csv"),"kind key")
    require(set(rows)=={k for k,v in reference.items() if v["compare"]=="数值对比"} and len(rows)==231,
            "复算点与数值对比范围不同")
    hot,branches = [],[]
    for k,x in rows.items():
        pf,ref = [float(t[k]["ikss_ka"]) for t in (actual,reference)]
        x.update(pf_ka=pf,reference_ka=ref,pf_minus_model_ka=pf-x["model_ka"],
                 c_from_pf_and_model=(pf-x["sum_of_moduli_ka"])/x["voltage_ka"]*x["c"],
                 ref_minus_model_ka=ref-x["reference_model_ka"],ref_at_5_digits=round(x["reference_model_ka"],5)==ref,
                 pf_residual_pct=100*(pf/x["model_ka"]-1),ref_residual_pct=100*(ref/x["reference_model_ka"]-1),
                 actual_delta_ka=pf-ref,kg_delta_ka=x["voltage_ka"]-x["ref_voltage_ka"],
                 angle_delta_ka=x["same_rating_sum_ka"]-x["vector_modulus_ka"],
                 input_precision_delta_ka=x["sum_of_moduli_ka"]-x["same_rating_sum_ka"],
                 result_ref=provenance["短路","|".join(k)]["result_ref"])
        x["unexplained_ka"] = x["actual_delta_ka"]-x["kg_delta_ka"]-x["angle_delta_ka"]-x["input_precision_delta_ka"]
        if "heat" in x:
            sample = x.pop("heat")
            for part in sample.pop("parts"):
                branches.append(dict(case_id=k[0],location=k[1],fault_type=k[2],minmax=k[4],**part,
                                     heat_line=len(hot)+2,result_ref=x["result_ref"]))
            p,r = float(actual[k]["ip_ka"]),float(reference[k]["ip_ka"])
            t,s = float(actual[k]["ith_ka"]),float(reference[k]["ith_ka"])
            hot.append(dict(case_id=k[0],location=k[1],fault_type=k[2],minmax=k[4],**sample,
                pf_ip_ka=p,ref_ip_ka=r,pf_ith_ka=t,ref_ith_ka=s,pf_ip_residual_ka=p-sample["model_ip_ka"],
                ref_ip_residual_ka=r-sample["ref_model_ip_ka"],ref_ith_residual_ka=s-sample["ref_model_ith_ka"],
                ref_ip_rounds=round(sample["ref_model_ip_ka"],5)==r,ref_ith_rounds=round(sample["ref_model_ith_ka"],5)==s,
                grid_hz_effect_ka=sample["ref_ith_grid_hz_ka"]-sample["ref_model_ith_ka"],
                pf_minus_ref_grid_hz_ka=t-sample["ref_ith_grid_hz_ka"],result_ref=x["result_ref"]))
    require(len(hot)==191 and all(r["ref_at_5_digits"] for r in rows.values()),"数值复算未复现参考 I″k")
    require(all(r["ref_ip_rounds"] and r["ref_ith_rounds"] for r in hot),"未复现参考 ip、Ith")
    require(all(abs(r["pf_minus_model_ka"])<=1e-6*r["pf_ka"] for r in rows.values()) and
            all(abs(r["pf_ip_residual_ka"])<=1e-6*r["pf_ip_ka"] for r in hot),"PF 等值复算与本轮证据不符")
    write(OUT/"sequence.csv",list(rows.values()))
    mixed = [x for x in rows.values() if x["converters"]]
    write(OUT/"mixed-infeed.csv",mixed)
    write(OUT/"peak-thermal-model.csv",hot)
    write(OUT/"peak-feeders.csv",branches)
    write(OUT/"frequency.csv",[x for x in hot if x["hz"]==60])
    report = dict(points=len(rows),matrices=len(errors),max_inverse_residual=max(errors),
                  frequency_hz=sorted({r["hz"] for r in hot}),mixed=len(mixed),
                  converter_only_separate=len(actual)-len(rows),peak_and_thermal=dict(points=len(hot),
                    methods=Counter(r["branch_model"] for r in hot),feeders=len(branches),
                    largest_common_residual_ka=max(abs(r["pf_ip_ka"]-r["common_ip_ka"]) for r in hot),
                    largest_kappa=max(r["ref_kappa"] for r in hot),
                    max_pf_peak_residual_pct=max(100*abs(r["pf_ip_residual_ka"])/r["pf_ip_ka"] for r in hot),
                    ref_ip_rounds=sum(x["ref_ip_rounds"] for x in hot),ref_ith_rounds=sum(x["ref_ith_rounds"] for x in hot),
                    max_abs={key:max(abs(x[key]) for x in hot) for key in (
                        "pf_ip_residual_ka","ref_ip_residual_ka","ref_ith_residual_ka","grid_hz_effect_ka")}))
    for ft in ("3ph","2ph","1ph_g"):
        subset = [v for v in rows.values() if v["fault_type"]==ft]
        report[ft] = dict(points=len(subset),reference_rounds=sum(x["ref_at_5_digits"] for x in subset),
            max_abs={key:max(abs(x[key]) for x in subset) for key in (
                "pf_minus_model_ka","ref_minus_model_ka","pf_residual_pct","ref_residual_pct","unexplained_ka")})
    dump(OUT/"sequence.json",report)
    print(report)


if __name__=="__main__":
    run()
