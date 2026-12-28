"""N07：按三端量反推等值位置，再从 JSON 独立求解两类等值电路。无 PF 调用。"""
import cmath
import math
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from consolidate import CASES, OUT, PF, KEYS, dump, neutral, read, read_csv, require, unique, write
from physics import impedance

PORTS = ("from","to","third")
SIDES = ("hv","mv","lv")
POWER = [q+"_"+s+"_"+u for s in PORTS for q,u in (("p","mw"),("q","mvar"))]


def solve_linear(matrix,rhs):
    """带部分选主元的消元；这里只求十个实变量的牛顿增量。"""
    a = [list(row)+[v] for row,v in zip(matrix,rhs,strict=True)]
    n = len(a)
    for i in range(n):
        k = max(range(i,n),key=lambda j:abs(a[j][i]))
        a[i],a[k] = a[k],a[i]
        require(abs(a[i][i])>1e-12,"潮流雅可比矩阵奇异")
        a[i] = [x/a[i][i] for x in a[i]]
        for j in range(n):
            if j!=i:
                a[j] = [v-a[j][i]*w for v,w in zip(a[j],a[i])]
    return [row[-1] for row in a]


def newton(function):
    x = [1.,0.]*5
    h = 1e-6
    for iteration in range(20):
        f = function(x)[0]
        residual = max(map(abs,f))
        if residual<1e-12:
            return x,iteration,residual
        cols = []
        for j in range(len(x)):
            up,down = x[:],x[:]
            up[j] += h
            down[j] -= h
            a,b = function(up)[0],function(down)[0]
            cols.append([(p-q)/(2*h) for p,q in zip(a,b)])
        dx = solve_linear(zip(*cols),[-v for v in f])
        x = [v+d for v,d in zip(x,dx,strict=True)]
    raise ValueError("独立等值电路未收敛")


class Circuit:
    def __init__(self,d):
        self.data = d
        self.tr, = d["trafos3w"]
        t = d["trafo3w_types"][self.tr["type"]]
        self.bases = {x["name"]:x["un_kv"] for x in d["buses"]}
        self.bus = [self.tr[k] for k in SIDES]
        self.gen, = d["sync_gens"]
        self.grid, = d["ext_grids"]
        self.base = t["sn_hv_mva"]
        self.tap = 1+t["tap_step_pct"]*self.tr["tap_pos"]/100
        require(t["tap_side"]=="hv" and t["vector"]=="YNyn0d11" and
                self.gen["bus"]==self.bus[2] and self.grid["bus"]==self.bus[0],"N07 接线或控制改变")
        self.ratios = [cmath.rect(t[k+"_kv"]/self.bases[b]*a,math.radians(phase))
                       for k,b,a,phase in zip(SIDES,self.bus,(self.tap,1,1),(0,0,30))]
        self.lines = []
        for line in d["lines"]:
            spec = d["line_types"][line["type"]]
            a,b = line["frm"],line["to"]
            require(a in self.bus[1:] and self.bases[a]==self.bases[b],"支路不同")
            zbase = self.bases[a]**2/self.base
            z = complex(spec["r1"],spec["x1"])*line["km"]/zbase
            y = 2j*math.pi*d["f_hz"]*spec["c1_nf"]*1e-9*line["km"]*zbase
            self.lines.append((a,b,z,y))
        self.loads = {x["bus"]:complex(x["p_mw"],x["q_mvar"])/self.base for x in d["loads"]}
        require(len(self.loads)==len(d["loads"]),"同母线负荷需先求和")

        def pair(i,j):
            ab = i[0]+j[0]
            sn = min(t["sn_"+k+"_mva"] for k in (i,j))
            r = t["ukr_"+ab+"_pct"]/100
            mag = t["uk_"+ab+"_pct"]/100
            return complex(r,math.sqrt(mag**2-r**2))*self.base/sn

        hm,ml,hl = pair("hv","mv"),pair("mv","lv"),pair("hv","lv")
        self.zh,self.zm,self.zl = [(hm+ml+hl)*.5-opp for opp in (ml,hl,hm)]
        g = t["pfe_kw"]/1000/self.base
        self.y = complex(g,-math.sqrt((t["i0_pct"]/100)**2-g**2))

    def inverse(self,branch,buses):
        """两个独立星点估值、星点与中点励磁假设的压降及电流不平衡量。"""
        cid = branch["case_id"]
        require([branch[k+"_bus"] for k in PORTS]==self.bus,"三端顺序不同")
        volts,powers = [],[]
        for k,b,a in zip(PORTS,self.bus,self.ratios):
            row = buses[cid,b]
            volts.append(cmath.rect(float(row["u_pu"]),math.radians(float(row["angle_deg"])))/a)
            powers.append(complex(float(branch["p_"+k+"_mw"]),float(branch["q_"+k+"_mvar"]))/self.base)
        ih,im,il = [(s/v).conjugate() for s,v in zip(powers,volts)]
        vh,vm,vl = volts
        v0 = vm-self.zm*im
        v1 = vl-self.zl*il
        mid = vh-.5*self.zh*ih
        z_ratio = (vh-v0)/(self.zh*ih)
        return dict(star_from_m_re=v0.real,star_from_m_im=v0.imag,star_from_l_re=v1.real,star_from_l_im=v1.imag,
                    ml_residual_pu=abs(v0-v1),zh_ratio_apparent_re=z_ratio.real,zh_ratio_apparent_im=z_ratio.imag,
                    scaled_star_drop_pu=abs(v0-vh+self.zh*ih/self.tap**2),
                    scaled_star_kcl_pu=abs(ih+im+il-v0*self.y),
                    nominal_mid_drop_pu=abs(v0-mid+.5*self.zh*(ih-mid*self.y)),
                    nominal_mid_kcl_pu=abs(ih+im+il-mid*self.y))

    def predict(self,case,scaled,star):
        """只用中立文件。星点、电压控制母线、三 PQ 点共五个复数未知量。"""
        off,sw = neutral.state(self.data,case)
        require(not sw and off<={self.gen["name"]} and float(case["gen_scale"])==float(case["load_scale"])==1,
                "N07 运行方式不同")
        live = self.gen["name"] not in off
        h,m,l = self.bus
        order = [m,l]+[b for _,b,_,_ in self.lines]
        vh = self.grid["u_set_pu"]/self.ratios[0]
        z = self.zh/(self.tap**2 if scaled else 1)

        def circuit(x):
            v0,*rest = [complex(a,b) for a,b in zip(x[::2],x[1::2])]
            # 以高压侧为相角基准，低压全支路先转到同一时钟位置。
            v = dict(zip(order,rest,strict=True))
            vm,vl = v[m]/abs(self.ratios[1]),v[l]/abs(self.ratios[2])
            if star:
                ih = (vh-v0)/z
                incoming = ih-self.y*v0
            else:
                midway = (vh+v0)/(2+self.y*z/2)
                ih = 2*(vh-midway)/z
                incoming = 2*(midway-v0)/z
            im,il = (vm-v0)/self.zm,(vl-v0)/self.zl
            sh,sm,sl = [u*i.conjugate() for u,i in ((vh,ih),(vm,im),(vl,il))]
            mism = {b:self.loads.get(b,0j) for b in order}
            mism[m] += sm
            mism[l] += sl
            for a,b,imp,admittance in self.lines:
                send = (v[a]-v[b])/imp
                mism[a] += v[a]*(send+v[a]*admittance/2).conjugate()
                mism[b] += v[b]*(-send+v[b]*admittance/2).conjugate()
            if live:
                mism[l] = complex(mism[l].real-self.gen["p_mw"]/self.base,abs(v[l])-self.gen["u_set_pu"])
            terms = [incoming+im+il]+list(mism.values())
            return [u for a in terms for u in (a.real,a.imag)],v,(sh,sm,sl)

        x,it,err = newton(circuit)
        _,v,powers = circuit(x)
        for a,b,_,_ in self.lines:
            if a==l:
                for name in (a,b):
                    v[name] *= self.ratios[2]/abs(self.ratios[2])
        values = {(b,"u_pu"):abs(u) for b,u in v.items()}
        values.update({(b,"angle_deg"):math.degrees(cmath.phase(u)) for b,u in v.items()})
        for label,s in zip(PORTS,powers):
            values[self.tr["name"],"p_"+label+"_mw"] = s.real*self.base
            values[self.tr["name"],"q_"+label+"_mvar"] = s.imag*self.base
        values[self.tr["name"],"loss_mw"] = sum(powers).real*self.base
        return values,it,err


def fault_check(c,cases,source):
    """N07 另建正序短路等值。最小方式分别试验保留和不保留最大方式的同步机修正。"""
    t = c.data["trafo3w_types"][c.tr["type"]]
    g = c.gen
    zgen = complex(g["ra_pu"],g["xd2_pu"])*g["un_kv"]**2/g["sn_mva"]
    u = c.bases[g["bus"]]
    kg = u/g["un_kv"]*1.10/(1+g["xd2_pu"]*math.sqrt(1-g["cos_phi_n"]**2))
    models = {}
    for case in cases:
        minimum = case["sc_minmax"]=="min"
        mode = case["sc_minmax"]
        off,_ = neutral.state(c.data,case)
        live = g["name"] not in off
        factor = 1. if minimum else 1.10
        grid = impedance(factor/c.grid["sk_"+mode+"_mva"],c.grid["rx_"+mode])

        def pair(a,b):
            ab = a[0]+b[0]
            sn = min(t["sn_"+s+"_mva"] for s in (a,b))
            r = t["ukr_"+ab+"_pct"]*.01
            x = math.sqrt((t["uk_"+ab+"_pct"]*.01)**2-r*r)
            kt = 1. if minimum else .95*1.1/(1+.6*x)
            return kt*complex(r,x)/sn

        # 各对先乘各自 KT 再转星，统一为每 MVA 的标幺阻抗；求戴维南阻抗时电压源短接。
        hm,ml,hl = pair("hv","mv"),pair("mv","lv"),pair("hv","lv")
        h,m,l = [(hm+ml+hl)/2-opp for opp in (ml,hl,hm)]
        high = h+grid
        for corrected in (False,True):
            gen = zgen*(kg if corrected else 1.)/t["lv_kv"]**2
            mv = m+(1/(1/high+1/(l+gen)) if live else high)
            lv = 1/(1/(high+l)+1/gen) if live else high+l
            base = {c.tr["mv"]:mv*t["mv_kv"]**2,c.tr["lv"]:lv*t["lv_kv"]**2}
            for ln in c.data["lines"]:
                spec = c.data["line_types"][ln["type"]]
                r = spec["r1"]*(1+.004*(spec["end_temp_c"]-20) if minimum else 1.)
                base[ln["to"]] = base[ln["frm"]]+complex(r,spec["x1"])*ln["km"]
            for bus,z in base.items():
                i = factor*c.bases[bus]/(math.sqrt(3)*abs(z))
                models[case["case_id"],bus,corrected] = z,i

    observed = {}
    for r in source:
        if r["event"]=="plan":
            cid = r["case"]["case_id"]
        if r["event"]=="peak_fields" and cid in {x["case_id"] for x in cases}:
            name = r["obj"][1]
            require((cid,name) not in observed and r["obj"][0]=="ElmTerm","故障补测重复或类型不符")
            observed[cid,name] = r
    pf,reference = [unique(read_csv(p/"sc_results.csv"),KEYS["sc_results"]) for p in (PF,CASES/"expected")]
    rows = []
    for case in cases:
        cid,mode = case["case_id"],case["sc_minmax"]
        for loc,ft in neutral.faults(c.data,case):
            point = cid,loc,ft,case["sc_method"],mode
            raw = observed[cid,loc]
            v = raw["fields"]
            require(ft=="3ph" and v["m:R"]["unit"]==v["m:X"]["unit"]=="Ohm" and
                    v["m:Ikss"]["value"]==float(pf[point]["ikss_ka"]),"N07 诊断点不符")
            actual = v["m:Ikss"]["value"]
            measured = complex(v["m:R"]["value"],v["m:X"]["value"])
            plain,corrected = [models[cid,loc,b] for b in (False,True)]
            chosen = plain if mode=="min" else corrected
            ref = float(reference[point]["ikss_ka"])
            rows.append(dict(case_id=cid,location=loc,minmax=mode,sg_online=plain!=corrected,
                             kg_max=kg,plain_ka=plain[1],corrected_ka=corrected[1],pf_ka=actual,ref_ka=ref,
                             pf_r_ohm=measured.real,pf_x_ohm=measured.imag,model_r_ohm=chosen[0].real,
                             model_x_ohm=chosen[0].imag,z_residual_ohm=abs(measured-chosen[0]),
                             pf_residual_ka=actual-chosen[1],ref_residual_ka=ref-corrected[1],raw_ref=raw["ref"]))
    require(len(rows)==len(observed)==12 and all(round(x["corrected_ka"],5)==x["ref_ka"] for x in rows),
            "参考侧修正假设未复现全部显示值")
    require(all(abs(x["pf_ka"]-x["plain_ka"])<abs(x["pf_ka"]-x["corrected_ka"]) for x in rows
                if x["minmax"]=="min" and x["sg_online"]),"最小方式机组修正假设不符")
    write(OUT/"n07-faults.csv",rows)
    return dict(kg_max=kg,points=len(rows),max_abs_residual={k:max(abs(x[k]) for x in rows)
                 for k in ("z_residual_ohm","pf_residual_ka","ref_residual_ka")})


def analyze():
    neutral.inputs()
    c = Circuit(neutral.network("N07"))
    source = read(7,"angles")
    place, = [r for r in source if r["event"]=="tap_placement"]
    pos, = [r for r in source if r["event"]=="tap_positions"]
    f = place["fields"]
    require(f["itapos"]["value"]==0 and f["i3loc"]["value"]==0 and
            1+f["du3tp_h"]["value"]*pos["fields"]["n3tap_h"]["value"]/100==c.tap,"现场分接位置改变")
    cases = [v for v in neutral.suite().values() if v["network"]==c.data["id"]]
    require(len(cases)==3,"工况数异常")
    # 此处先对全部运行方式求解，之后才读取对照值。两种位置与两种阻抗组合均留存。
    results = {}
    for case in cases:
        cid = case["case_id"]
        results[cid] = {}
        for scaled,star in ((True,True),(False,True),(True,False),(False,False)):
            desc = ("scaled" if scaled else "nominal")+("_star" if star else "_mid")
            results[cid][desc] = c.predict(case,scaled,star)
    inverse,forward,losses,delta = [],[],[],[]
    summary = unique(read_csv(CASES/"expected/summary.csv"),"case_id")
    for model,path in (("PF",PF),("reference",CASES/"expected")):
        bus = unique(read_csv(path/"lf_bus.csv"),"case_id bus")
        branch = unique(read_csv(path/"lf_branch.csv"),"case_id element")
        for cid,models in results.items():
            row = branch[cid,c.tr["name"]]
            residual = c.inverse(row,bus)
            inverse.append(dict(case_id=cid,source=model,**residual))
            hypothesis = "scaled_star" if model=="PF" else "nominal_mid"
            other = "nominal_mid" if model=="PF" else "scaled_star"
            require(residual[hypothesis+"_drop_pu"]<residual[other+"_drop_pu"] and
                    residual[hypothesis+"_kcl_pu"]<residual[other+"_kcl_pu"],"等值反推未能区分")
            for obj,attr in models[hypothesis][0]:
                actual = float(row[attr] if obj==c.tr["name"] else bus[cid,obj][attr])
                values = {k:v[0][obj,attr] for k,v in models.items()}
                forward.append(dict(case_id=cid,source=model,object=obj,field=attr,observed=actual,**values,
                                    hypothesis=hypothesis,residual=actual-values[hypothesis],
                                    iterations=models[hypothesis][1],solver_error=models[hypothesis][2]))
            lines = sum(float(x["loss_mw"]) for (a,n),x in branch.items() if a==cid and n!=c.tr["name"])
            main = float(row["loss_mw"])
            losses.append(dict(case_id=cid,source=model,line_mw=lines,t3w_mw=main,total_mw=lines+main,
                               summary_mw=summary[cid,]["loss_mw"] if model=="reference" else "",
                               ports_sum_mw=sum(float(row[k]) for k in POWER[::2])))
    by_id = unique(forward,"case_id object field source")
    for (cid,obj,field,model),v in by_id.items():
        if model!="PF":
            continue
        ref = by_id[cid,obj,field,"reference"]
        observed = v["observed"]-ref["observed"]
        predicted = v["scaled_star"]-v["nominal_mid"]
        delta.append(dict(case_id=cid,object=obj,field=field,pf_minus_reference=observed,
                          predicted=predicted,unexplained=observed-predicted,
                          tap_effect_at_star=v["scaled_star"]-v["nominal_star"],
                          shunt_effect_at_nominal=v["nominal_star"]-v["nominal_mid"]))
    write(OUT/"star.csv",inverse)
    write(OUT/"n07-predictions.csv",forward)
    write(OUT/"n07-delta.csv",delta)
    write(OUT/"n07-losses.csv",losses)
    meta = dict(base_mva=c.base,tap=c.tap,scaled_factor=1/c.tap**2,tap_ref=pos["ref"],placement_ref=place["ref"],
                **{k:[v.real,v.imag] for k,v in (("zh",c.zh),("zm",c.zm),("zl",c.zl),("y",c.y))},
                max_abs_residual={k:{field:max(abs(x["residual"]) for x in forward if x["source"]==k and x["field"]==field)
                                    for field in ("u_pu","angle_deg",*POWER,"loss_mw")} for k in ("PF","reference")})
    meta["fault_equivalent"] = fault_check(c,cases,source)
    dump(OUT/"n07.json",meta)
    print(meta["max_abs_residual"])


if __name__=="__main__":
    analyze()
