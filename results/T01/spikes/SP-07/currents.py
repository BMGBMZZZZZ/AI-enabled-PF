"""峰值与热等效诊断。分网复测只增加测量，先逐字段对照原样本。"""
from collections import Counter
import cmath
import math
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from consolidate import CASES, OUT, PF, KEYS, collect, dump, inputs, neutral, read, read_csv, require, unique, write
from physics import groups_at, machine, transformer

SQ2 = math.sqrt(2)


def kappa(rx):
    return 1.02+.98*math.exp(-3*rx)


def inferred_rx(k):
    return -math.log((k-1.02)/.98)/3


def thermal_m(k,hz,tk):
    a = 2*hz*tk*math.log(k-1)
    return math.expm1(a)/a if a else 1.


def channels(r):
    return {k:t["value"] for k,t in r["fields"].items() if t}


def repeated(tables):
    rows = []
    peak,devices,limits = {},{},[]
    tests = inputs()
    for stage in ("angles","rating"):
        raw = read(7,stage)
        cases = collect(raw,tests)
        for cid,batch in cases.items():
            keys = [b["keys"] for b in batch[1:]]
            plan = neutral.faults(neutral.network(cid[:3]),tests[cid])
            require(keys==[k for k in plan if k[1]=="3ph"],"补测计划不符："+cid)
            counts = Counter()
            for b in batch:
                for name,fields in KEYS.items():
                    for r in b["events"][name]:
                        actual = {k:str(v) for k,v in r["row"].items()}
                        key = tuple(actual[k] for k in fields.split())
                        require(actual==tables[name][key],"诊断复算与核心数据不同："+r["ref"])
                        counts[name] += 1
            require(counts["sc_results"]==len(keys) and all(counts[k]==sum(t[0]==cid for t in tables[k])
                    for k in ("lf_bus","lf_branch")),"诊断缺少结果行")
            rows.append(dict(case_id=cid,**counts,exact=True,first_solve=batch[0]["solve"]["ref"],
                             last_solve=batch[-1]["solve"]["ref"]))
        for j,r in enumerate(raw):
            if r["event"]=="plan":
                cid = r["case"]["case_id"]
            if r["event"]=="machine_limit":
                obs = channels(r)
                p,limit = obs["m:P:bus1"],obs["c:Pmax"]
                require(r["fields"]["c:Pmax"]["unit"]==r["fields"]["m:P:bus1"]["unit"]=="MW","机组单位不同")
                limits.append(dict(case_id=cid,source=r["obj"][1],p_mw=p,q_mvar=obs["m:Q:bus1"],pmax_mw=limit,
                                   pmax_uc_mw=obs["Pmax_uc"],above_mw=max(0,p-limit),exceeds=p>limit,
                                   excess_pct=max(0,100*(p/limit-1)),ref=r["ref"]))
            if r["event"]!="peak_context":
                continue
            loc = r["location"]
            obs = raw[j-1]
            require(obs["event"]=="peak_fields" and obs["obj"]==["ElmTerm",loc] and r["case_id"]==cid
                    and (cid,loc) not in peak,"补测行错位或重复")
            v = channels(obs)
            for field,unit in (("m:R","Ohm"),("m:X","Ohm"),("m:phii","deg"),("m:Ikss","kA"),
                               ("m:ip","kA"),("m:Ith","kA"),("m:Ik","kA")):
                require(obs["fields"][field]["unit"]==unit and math.isfinite(v[field]),"补测单位或数值错误")
            main = tables["sc_results"][cid,loc,"3ph","iec60909",tests[cid]["sc_minmax"]]
            require(all(v["m:"+k]==float(main[k.lower()+"_ka"]) for k in ("Ikss","ip","Ith","Ik")),
                    "连续读取的同一故障量发生变化")
            peak[cid,loc] = obs
            if cid=="N09-C02":
                devices[loc] = raw[j+1:j+4]
    require(len(peak)==33 and len(rows)==10,"诊断范围不符")
    write(OUT/"diagnostic-repeat.csv",rows)
    write(OUT/"generator-limits.csv",limits)
    return peak,devices


def phasors(peak,devices):
    tests = neutral.suite()
    results = []
    for loc,sources in devices.items():
        obs = peak["N09-C02",loc]
        v = channels(obs)
        total = cmath.rect(v["m:Ikss"],math.radians(v["m:phii"]))
        group = groups_at(tests["N09-C02"],loc)[1]
        expect = group["synchronous"]+group["converters"]
        require([r["obj"][1] for r in sources]==expect,"离网电源清单不同")
        values = {}
        for r in sources:
            require(r["event"]=="infeed_angle" and r["fields"]["m:Ikss:bus1"]["unit"]=="kA" and
                    r["fields"]["m:phii:bus1"]["unit"]=="deg","离网电源测量错位")
            x = channels(r)
            values[r["obj"][1]] = cmath.rect(x["m:Ikss:bus1"],math.radians(x["m:phii:bus1"]))
        summed = sum(values.values())
        inv = sum(values[n] for n in group["converters"])
        dg, = [values[n] for n in group["synchronous"]]
        require(abs(total-summed)<1e-8,"相量和未闭合："+loc)
        results.append(dict(location=loc,total_ka=abs(total),total_deg=v["m:phii"],dg_ka=abs(dg),
                            dg_deg=math.degrees(cmath.phase(dg)),converters_ka=abs(inv),
                            converters_deg=math.degrees(cmath.phase(inv)),sum_moduli_ka=abs(dg)+abs(inv),
                            vector_sum_ka=abs(summed),vector_residual_ka=abs(total-summed),
                            terminal_ref=obs["ref"],source_refs=";".join(r["ref"] for r in sources)))
    require(len(results)==3,"离网相量测量不全")
    write(OUT/"infeed-phasors.csv",results)


def peak_model(case,loc):
    """柴发岛：由输入的定子电阻和次暂态电抗复算，同一等电位区的机组并联。"""
    d,g = groups_at(case,loc)
    gen = [x for x in d["sync_gens"] if x["name"] in g["synchronous"]]
    require(gen and not g["external"] and not d["motors"],"非单一柴发岛")
    u = next(x["un_kv"] for x in d["buses"] if x["name"]==loc)
    zg = 1/sum(1/machine(x)[0] for x in gen)
    paths = []
    for x in d["lines"]:
        if x["to"]==loc:
            t = d["line_types"][x["type"]]
            paths.append(complex(t["r1"],t["x1"])*x["km"])
    for x in d["trafos"]:
        if x["lv"]==loc and x["hv"] in g["buses"]:
            t = d["trafo_types"][x["type"]]
            zt,kt = transformer(t)
            zg *= (t["lv_kv"]/t["hv_kv"])**2
            paths.append(kt*zt*t["lv_kv"]**2)
    require(len(paths)<=1 and (paths or loc in {x["bus"] for x in gen}),"路径不唯一")
    zp = sum(paths,0j)
    z = zg+zp
    base = 1.1*u/(math.sqrt(3)*abs(z))
    injection = sum(x["i_rated_ka"]*x["k_limit"] for x in d["converters"] if x["name"] in g["converters"])
    return zg,zp,base,injection*abs(zg/z)


def peaks(tables,ref,peak):
    cases = neutral.suite()
    rows = []
    for k,x in tables["sc_results"].items():
        cid,loc,ft,_,_ = k
        case = cases[cid]
        if ft!="3ph" or not ref[k]["ip_ka"]:
            continue
        expected = float(ref[k]["ip_ka"])
        actual = float(x["ip_ka"])
        if abs(actual/expected-1)<=.02:
            continue
        obs = peak[cid,loc]
        v = channels(obs)
        zg,zp,source,inv = peak_model(case,loc)
        z = zg+zp
        ratio = z.real/z.imag
        observed = v["m:RtoX"]
        eq_kappa = (expected/SQ2-inv)/(float(ref[k]["ikss_ka"])-inv)
        ref_rx = inferred_rx(eq_kappa)
        # 用机端点反推的约 0.07 作为固定假设；所有馈线和低压点沿用，不改 PF 参数。
        test_ratio = (.07*zg.imag+zp.real)/z.imag
        pred_pf = SQ2*(source*kappa(ratio)+inv)
        pred_ref = SQ2*(source*kappa(test_ratio)+inv)
        rows.append(dict(case_id=cid,location=loc,rg_ohm=zg.real,xg_ohm=zg.imag,rpath_ohm=zp.real,
                         xpath_ohm=zp.imag,voltage_source_ka=source,injection_equiv_ka=inv,
                         pf_rx=observed,rebuilt_rx=ratio,ref_rx_inferred=ref_rx,ref_rx_test=test_ratio,
                         ref_generator_rx_inferred=(ref_rx*z.imag-zp.real)/zg.imag,
                         pf_ip_ka=actual,pf_rebuilt_ka=pred_pf,pf_residual_ka=actual-pred_pf,
                         ref_ip_ka=expected,ref_rebuilt_ka=pred_ref,ref_residual_ka=expected-pred_ref,
                         impedance_ref=obs["ref"]))
    require(len(rows)==12,"峰值超差范围不符")
    write(OUT/"peaks.csv",rows)
    return rows


def heat(tables,ref,peak):
    rows = []
    cases = neutral.suite()
    for k,x in tables["sc_results"].items():
        cid,loc,ft,_,mode = k
        if ft!="3ph" or not ref[k]["ith_ka"]:
            continue
        d,g = groups_at(cases[cid],loc)
        hz = d["f_hz"]
        ip,ir = (float(a["ikss_ka"]) for a in (x,ref[k]))
        ua = next(b["un_kv"] for b in d["buses"] if b["name"]==loc)
        add_pf = add_ref = 0.
        method = "总电流折算"
        if g["converters"]:
            obs = channels(peak[cid,loc])
            add_pf = ip-1.1*ua/(math.sqrt(3)*math.hypot(obs["m:R"],obs["m:X"]))
            if cid=="N03-C01":
                add_ref = ir-float(ref[("N03-C03",*k[1:])]["ikss_ka"])
                method = "PF 按故障阻抗分解；参考扣同点退出工况"
            elif cid=="N09-C02":
                add_ref = peak_model(cases[cid],loc)[-1]
                method = "PF 按故障阻抗分解；参考按离网转移阻抗"
            else:
                add_ref = add_pf
                method = "两侧按 PF 故障阻抗估算电流源项"
        def factors(a,i,add):
            k_eff = (float(a["ip_ka"])/SQ2-add)/(i-add)
            mn = (float(a["ith_ka"])/i)**2
            m = thermal_m(k_eff,hz,1.)
            return k_eff,m,mn,mn-m,i*math.sqrt(1+m),mn-thermal_m(k_eff,50,1.)
        kp,mp,sp,np,unitp,n50p = factors(x,ip,add_pf)
        kr,mr,sr,nr,unitr,n50r = factors(ref[k],ir,add_ref)
        actual,expected = float(x["ith_ka"]),float(ref[k]["ith_ka"])
        rows.append(dict(case_id=cid,location=loc,minmax=mode,hz=hz,tk_s=1.,ip_method=method,
                         pf_inv_equiv_ka=add_pf,ref_inv_equiv_ka=add_ref,pf_ikss_ka=ip,ref_ikss_ka=ir,
                         pf_ikss_over_ik=ip/float(x["ik_ka"]),pf_kappa_eq=kp,ref_kappa_eq=kr,
                         pf_m_eq=mp,ref_m_eq=mr,pf_m_plus_n=sp,ref_m_plus_n=sr,pf_n_eq=np,ref_n_eq=nr,
                         pf_n_if_50hz=n50p,ref_n_if_50hz=n50r,pf_ith_n1_ka=unitp,ref_ith_n1_ka=unitr,
                         pf_ith_ka=actual,ref_ith_ka=expected,exceeds=abs(actual/expected-1)>.02,
                         synchronous_in_island=bool(g["synchronous"])))
    failed = [r for r in rows if r["exceeds"]]
    require(len(failed)==17,"热等效超差范围不同")
    write(OUT/"thermal.csv",rows)
    return failed


def run():
    neutral.inputs()
    tables = {k:unique(read_csv(PF/(k+".csv")),keys) for k,keys in KEYS.items()}
    ref = unique(read_csv(CASES/"expected/sc_results.csv"),KEYS["sc_results"])
    peak,devices = repeated(tables)
    phasors(peak,devices)
    p = peaks(tables,ref,peak)
    t = heat(tables,ref,peak)
    def bounds(items,key):
        values = [x[key] for x in items]
        return [min(values),max(values)]
    stats = dict(diagnostic_points=len(peak),peak_exceeds=len(p),thermal_exceeds=len(t),
                 ref_generator_rx=bounds(p,"ref_generator_rx_inferred"),
                 max_abs_pf_ip_residual_ka=max(abs(x["pf_residual_ka"]) for x in p),
                 max_abs_ref_ip_residual_ka=max(abs(x["ref_residual_ka"]) for x in p),
                 pf_n=bounds(t,"pf_n_eq"),reference_n=bounds(t,"ref_n_eq"),
                 thermal_with_sg=sum(x["synchronous_in_island"] for x in t),
                 pf_total_below_one=sum(x["pf_m_plus_n"]<1 for x in t))
    dump(OUT/"currents.json",stats)
    print(stats)


if __name__=="__main__":
    run()
