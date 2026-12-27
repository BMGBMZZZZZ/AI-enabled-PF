"""十五个手算点的独立阻抗复算和案例包五条一致性检查。无 PF 和第三方依赖。"""
import math
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from consolidate import CASES, OUT, PF, KEYS, dump, neutral, read, read_csv, require, unique, write

SQ3 = math.sqrt(3.)


def impedance(modulus,rx):
    return modulus*complex(rx,1)/math.hypot(rx,1)


def transformer(t,three=False):
    if three:
        sn = min(t["sn_hv_mva"],t["sn_mv_mva"])
        uk,r = t["uk_hm_pct"]/100,t["ukr_hm_pct"]/100
    else:
        sn = t["sn_mva"]
        uk,r = t["uk_pct"]/100,t["ukr_pct"]/100
    x = math.sqrt(uk**2-r**2)
    return complex(r,x)/sn, .95*1.10/(1+.6*x)


def machine(g):
    kg = 1.10/(1+g["xd2_pu"]*math.sqrt(1-g["cos_phi_n"]**2))
    z = complex(g["ra_pu"],g["xd2_pu"])*g["un_kv"]**2/g["sn_mva"]
    return kg*z,kg


def groups_at(case,loc):
    data = neutral.network(case["network"].split("_")[0])
    group, = [g for g in neutral.islands(data,case) if loc in g["buses"]]
    return data, group


def hand(h,case):
    """只解案例指定的简单等值网络。数值全部来自 JSON，手算列最后才用于比较。"""
    loc = h["location"]
    d,g = groups_at(case,loc)
    un = {b["name"]:b["un_kv"] for b in d["buses"]}
    u = un[loc]
    mode = case["sc_minmax"]
    c = 1.1 if mode=="max" else 1.
    e = c*u/SQ3
    extra = dict(c=c,u_kv=u,kt="",kg="",parallel="",tap_ratio="",with_kt_ka="",without_kt_ka="",
                 actual_tap_ka="",generator_ka="",converters_ka="",motor_referred_ka="",motor_local_ka="")
    if g["external"]:
        grid, = [q for q in d["ext_grids"] if q["name"] in g["external"]]
        ug = un[grid["bus"]]
        zg = impedance(c*ug**2/grid["sk_"+mode+"_mva"],grid["rx_"+mode])
        if loc==grid["bus"]:
            return "单路外网",abs(e/zg),abs(e/zg),extra
        if d["motors"] and all(x["lv"]!=loc for x in d["trafos"]):
            cable, = [x for x in d["lines"] if (x["frm"],x["to"])==(grid["bus"],loc)]
            t = d["line_types"][cable["type"]]
            upstream = e/(zg+complex(t["r1"],t["x1"])*cable["km"])
            motor, = d["motors"]
            tr, = [x for x in d["trafos"] if (x["hv"],x["lv"])==(loc,motor["bus"])]
            t = d["trafo_types"][tr["type"]]
            zt,kt = transformer(t)
            sm = motor["p_mech_mw"]/(motor["eff_pct"]/100)/motor["cos_phi"]
            ratio = t["hv_kv"]/t["lv_kv"]
            zm = impedance((motor["un_kv"]*ratio)**2/(sm*motor["i_lr_pu"]),motor["rx"])
            feedback = e/(zm+kt*zt*t["hv_kv"]**2)
            extra.update(kt=kt,motor_referred_ka=abs(feedback),motor_local_ka=abs(feedback)*ratio)
            return "外网电缆；另算电机经配变反馈的矢量和",abs(upstream),abs(upstream+feedback),extra
        # 手算点只含同型号并联，按合上的母联扩展同一电位区。
        off,sw = neutral.state(d,case)
        connected = {loc}
        for q in d["switches"]:
            if q["kind"]=="bus_bus" and sw[q["name"]] and connected & {q["bus"],q["element"]}:
                connected.update((q["bus"],q["element"]))
        three = bool(d["trafos3w"])
        sec = "mv" if three else "lv"
        units = [x for x in d["trafos3w" if three else "trafos"]
                 if x["hv"]==grid["bus"] and x[sec] in connected and x["name"] not in off]
        (kind,tap), = {(x["type"],x["tap_pos"]) for x in units}
        t = d["trafo3w_types" if three else "trafo_types"][kind]
        zt,kt = transformer(t,three)
        ratio = 1+tap*t["tap_step_pct"]/100
        rated = t[sec+"_kv"]
        zt *= rated**2/len(units)
        zg *= (rated/t["hv_kv"])**2
        nominal = abs(e/(zg+kt*zt))
        plain = abs(e/(zg+zt))
        actual = abs(e/(zg/ratio**2+kt*zt))
        extra.update(kt=kt,parallel=len(units),tap_ratio=ratio,with_kt_ka=nominal,
                     without_kt_ka=plain,actual_tap_ka=actual)
        return ("外网及高中压对" if three else "单路外网及主变"),nominal,(plain if mode=="min" else nominal),extra
    sources = [q for q in d["sync_gens"] if q["name"] in g["synchronous"]]
    converters = [q for q in d["converters"] if q["name"] in g["converters"]]
    require(mode=="max" and all(q["un_kv"]==un[q["bus"]]==u for q in sources),"手算机端基准不符")
    gen = abs(sum(e/machine(q)[0] for q in sources))
    inv = sum(q["k_limit"]*q["sn_mva"]/(SQ3*un[q["bus"]]) for q in converters)
    if sources:
        extra["kg"], = {machine(q)[1] for q in sources}
    actual = gen+sum(q["k_limit"]*q["i_rated_ka"] for q in converters)
    extra.update(generator_ka=gen,converters_ka=inv,parallel=len(sources))
    desc = "同步机并联" if sources else "纯变流器上限"
    if sources and converters:
        desc = "同步机加同母线变流器"
    return desc,gen+inv,actual,extra


def checks(tables):
    suite = neutral.suite()
    origin = unique(read_csv(OUT/"provenance.csv"),"key kind")
    rows,models = [],[]
    points = read_csv(CASES/"expected/hand_checks.csv")
    require([h["id"] for h in points]==[f"HC-{i:02}" for i in range(1,16)],"手算点计划不同")
    for h in points:
        cid,loc = h["case_id"],h["location"]
        case = suite[cid]
        key = cid,loc,h["fault_type"],case["sc_method"],case["sc_minmax"]
        sc = tables["sc_results"][key]
        text,hv,reconstructed,extra = hand(h,case)
        raw = float(sc["ikss_ka"])
        by_hand = float(h["hand_ka"])
        bound = sc["confidence"]=="C"
        tol = 2 if bound or sc["minmax"]=="min" else 1
        delta = (raw/by_hand-1)*100
        require(round(hv,4)==by_hand,"手算四位数无法复现："+h["id"])
        rows.append(dict(id=h["id"],case_id=cid,location=loc,mode=sc["minmax"],hand_ka=by_hand,
                         ref_ka=h["ref_ka"],pf_ka=raw,pf_vs_hand_pct=delta,criterion="上限" if bound else "双侧",
                         tolerance_pct=tol,within=(delta if bound else abs(delta))<=tol,
                         also_within_one_pct=abs(delta)<=1,ref=origin["|".join(key),"短路"]["result_ref"]))
        models.append(dict(id=h["id"],method=text,hand_rebuilt_ka=hv,model_rebuilt_ka=reconstructed,
                           pf_minus_model_ka=raw-reconstructed,**extra))
    require(all(r["within"] for r in rows),"手算复核差异需要复查")
    require(all(r["also_within_one_pct"] for r in rows if r["mode"]=="max"),"最大方式超过任务的 1% 限差")
    write(OUT/"hand.csv",rows)
    write(OUT/"hand-models.csv",models)
    return dict(total=len(rows),within=sum(x["within"] for x in rows),
                max_cases=sum(x["mode"]=="max" for x in rows),
                max_largest_abs_pct=max(abs(x["pf_vs_hand_pct"]) for x in rows if x["mode"]=="max"),
                max_rebuilt_abs_ka=max(abs(x["pf_minus_model_ka"]) for x in models))


def compare_cases(tables,a,b,kinds):
    stats = []
    for kind in kinds:
        left,right = [{k[1:]:v for k,v in tables[kind].items() if k[0]==cid} for cid in (a,b)]
        require(left and left.keys()==right.keys(),"工况中对象或故障不对应")
        fields = 0
        for key,x in left.items():
            y = right[key]
            for k,value in x.items():
                if k=="case_id" or k=="note":
                    continue
                require(value==y[k],f"同工况输出不同：{a} {b} {key} {k}")
                fields += int(value!="")
        stats.append(dict(a=a,b=b,table=kind,rows=len(left),nonempty_fields=fields,exact=True))
    return stats


def consistency(tables):
    same = compare_cases(tables,"N01-C01","N03-C03",KEYS)
    for code in ("N01","N06","N07","N10","N11"):
        same.extend(compare_cases(tables,code+"-C01",code+("-C03" if code=="N07" else "-C02"),
                                  ("lf_bus","lf_branch")))
    same.extend(compare_cases(tables,"N09-C02","N09-C03",("lf_bus","lf_branch")))
    write(OUT/"equal-cases.csv",same)
    sc = tables["sc_results"]

    def current(cid,loc,ft="3ph"):
        return float(sc[cid,loc,ft,"iec60909",neutral.suite()[cid]["sc_minmax"]]["ikss_ka"])

    ratios = []
    for (cid,loc,ft,method,mode) in sc:
        if ft!="2ph":
            continue
        i2,i3 = current(cid,loc,ft),current(cid,loc)
        ratio = i2/i3
        ratios.append(dict(case_id=cid,location=loc,three_ka=i3,two_ka=i2,ratio=ratio,
                      delta_from_sqrt3_over_2=ratio-SQ3/2,rounded_to_case_precision=round(ratio,3)))
    require(len(ratios)==8 and all(x["rounded_to_case_precision"]==.866 for x in ratios),"两相比值不符")
    write(OUT/"two-phase.csv",ratios)
    island = read(7,"island-checked")
    diesel = []
    for r in island:
        if r["event"]!="sc_observation" or not r["label"].startswith("N09-C02|"):
            continue
        a,loc,*_ = r["label"].split("|")
        b = "N09-C03"
        sg = r["source_ka"]["DG1"]
        diff = current(a,loc)-current(b,loc)
        diesel.append(dict(location=loc,with_sg_ka=current(a,loc),without_sg_ka=current(b,loc),
                           difference_ka=diff,dg1_branch_ka=sg,delta_ka=diff-sg,ref=r["ref"]))
    require(len(diesel)==3 and all(abs(x["delta_ka"])<=.01*x["dg1_branch_ka"] for x in diesel),
            "柴发馈入差值不符")
    write(OUT/"diesel.csv",diesel)
    a,b = (current(cid,"MV_A") for cid in ("N10-C01","N10-C03"))
    require(abs(a/b-1)<=.01,"N10 单路切换短路不符")
    return dict(offline_converters=dict(exact=True,rows=sum(x["rows"] for x in same[:3])),
                max_min_lf=dict(exact=True,networks=5,rows=sum(x["rows"] for x in same[3:-2])),
                two_phase=dict(points=len(ratios),min=min(x["ratio"] for x in ratios),max=max(x["ratio"] for x in ratios)),
                island_source=dict(lf_exact=True,max_abs_residual_ka=max(abs(x["delta_ka"]) for x in diesel)),
                single_grid=dict(c01_ka=a,c03_ka=b,difference_ka=b-a,relative_pct=100*(b/a-1)))


def limits(tables):
    results = []
    tests = neutral.suite()
    for key,r in tables["sc_results"].items():
        if r["confidence"]!="C":
            continue
        cid,loc = key[:2]
        d,g = groups_at(tests[cid],loc)
        require(g["converter_only"] and not g["missing_limit"],"变流器岛识别错误")
        buses = {b["name"]:b["un_kv"] for b in d["buses"]}
        devices = [x for x in d["converters"] if x["name"] in g["converters"]]
        given = sum(x["k_limit"]*x["i_rated_ka"] for x in devices)
        bound = sum(x["k_limit"]*x["sn_mva"]/(SQ3*buses[x["bus"]]) for x in devices)
        current = float(r["ikss_ka"])
        no_feed = r["minmax"]=="min"
        ok = current<1e-6 if no_feed else current<=1.02*bound
        require(ok,"上限或无馈入不符合："+cid)
        results.append(dict(case_id=cid,location=loc,infeed="无有效馈入" if no_feed else "上限筛查",
                            pf_ka=current,limit_from_input_ka="" if no_feed else given,
                            analytical_ka="" if no_feed else bound,criterion_ka=1e-6 if no_feed else 1.02*bound,
                            meets=ok,confidence=r["confidence"],formal_use=False))
    require(len(results)==7,"纯变流器样本数量不符")
    write(OUT/"converter-limits.csv",results)


if __name__=="__main__":
    neutral.inputs()
    tables = {k:unique(read_csv(PF/(k+".csv")),v) for k,v in KEYS.items()}
    result = dict(hand=checks(tables),consistency=consistency(tables))
    limits(tables)
    dump(OUT/"physics.json",result)
    print(result)
