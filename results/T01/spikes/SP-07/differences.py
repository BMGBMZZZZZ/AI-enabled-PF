"""按输入键和原始数值独立核对 compare.py；每条差异连接到测量、复算和证据。"""
from collections import Counter, defaultdict
import math
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from consolidate import CASES, CMP, KEYS, OUT, PF, ROOT, TITLES, dump, neutral, read, read_csv, require, unique, write

FIELDS = {"lf_bus":"u_pu angle_deg",
          "lf_branch":"p_from_mw q_from_mvar p_to_mw q_to_mvar i_ka loading_pct loss_mw",
          "sc_results":"ikss_ka ip_ka ith_ka"}
REASON_COLS = "kind key field expected actual rel_pct".split()
EVIDENCE = "ft/FT-T01-007/output/"


def annotated(path):
    return [dict(x,line=i) for i,x in enumerate(read_csv(path),2)]


def check_value(field,ref,actual):
    e,a = float(ref[field]),float(actual[field])
    require(math.isfinite(e) and math.isfinite(a),"非有限的输入或输出")
    diff = a-e
    mode = ref.get("compare","")
    if mode.startswith("上限"):
        require(field=="ikss_ka" and actual["confidence"]=="C","上限对象不符")
        verdict = "一致（未超上限）" if a<=e*1.02 else "超出上限"
        test = "上限"
    elif mode.startswith("应返回无有效馈入"):
        require(field=="ikss_ka" and actual["confidence"]=="C" and "禁止用于灵敏度" in actual["note"],"无馈入缺提示")
        verdict = "一致" if abs(a)<1e-6 else "需解释（最小短路出现了馈入）"
        test = "无有效馈入"
    else:
        if field=="ikss_ka":
            absolute = 0.
            relative = .01 if ref["minmax"]=="max" and ref["fault_type"]=="3ph" else .02
        elif field in ("ip_ka","ith_ka"):
            absolute,relative = 0.,.02
        elif field in ("u_pu","angle_deg"):
            absolute,relative = (.001 if field=="u_pu" else .05),0.
        elif field=="loading_pct":
            absolute,relative = .5,.005
        elif field in ("loss_mw","i_ka"):
            absolute,relative = .0005,(.02 if field=="loss_mw" else .005)
        else:
            require(field.startswith(("p_","q_")),"未知比较变量")
            absolute,relative = .005,.005
        test = "数值"
        verdict = "一致" if abs(diff)<=max(absolute,abs(e)*relative) else "超差"
    return dict(expected=str(e),actual=str(a),diff=str(round(diff,6)),
                rel_pct=str(round(diff/e*100,3)) if e else "nan",verdict=verdict),test


def compare_all(tables,refs):
    """从两侧原表出发重新枚举所有项目，任何多、少、重、错项都拒绝。"""
    detail = annotated(CMP/"compare_detail.csv")
    unique(detail,"kind key field")
    idx = unique(annotated(OUT/"provenance.csv"),"kind key")
    excluded = unique(annotated(OUT/"excluded.csv"),"kind key")
    tests = neutral.suite()
    counts,omitted = defaultdict(Counter),Counter()
    checks,supplement = [],[]
    for table,rows in refs.items():
        title = TITLES[table]
        require(set(tables[table])<=set(rows),"结果有多余键："+table)
        for key,ref in rows.items():
            case,ident = key[:2]
            joint = "|".join(key)
            stats = counts[case,title]
            scope = "normal" if tests[case]["expect"].startswith("ok") else "negative"
            if key not in tables[table]:
                miss = excluded[title,joint]
                if table=="lf_bus":
                    require(miss["reason"]=="dead_bus" and not ref["u_pu"] and not ref["angle_deg"],"非失电母线")
                else:
                    require(miss["outserv"]=="1" and ident in neutral.split(tests[case]["outage"])
                            and all(not ref[k] or float(ref[k])==0 for k in FIELDS[table].split()),"停运行有潮流")
                items = [("",dict(expected="",actual="",diff="",rel_pct="",verdict="缺失"),"停运或失电")]
                origin,actual_line = miss["ref"],""
            else:
                actual = tables[table][key]
                original = idx[title,joint]
                origin,actual_line = original["result_ref"],actual["line"]
                require(int(original["output_line"])==actual_line,"原始记录行与主表错位")
                items = []
                for field in FIELDS[table].split():
                    if not ref[field]:
                        omitted[field] += 1
                        continue
                    result,test = check_value(field,ref,actual)
                    items.append((field,result,test))
                if table=="lf_branch":
                    require(all(actual[k]==ref[k] for k in ("from_bus","to_bus","third_bus")),"参考端口顺序不同")
                    if actual["third_bus"]:
                        for field in ("p_third_mw","q_third_mvar"):
                            result,_ = check_value(field,ref,actual)
                            supplement.append(dict(kind=title,key=joint,field=field,**result,
                                                   rule="按案例支路功率限差补查第三端",result_ref=origin))
                    # README 只列相对容差，比较程序另有绝对小量保护。对零分母不作相对结论。
                    for field,tol in (("i_ka",.005),("loss_mw",.02)):
                        e,a = float(ref[field]),float(actual[field])
                        result,_ = check_value(field,ref,actual)
                        if not e or abs(a/e-1)>tol and result["verdict"]=="一致":
                            result["verdict"] = "相对值无定义" if not e else "超差"
                            supplement.append(dict(kind=title,key=joint,field=field,**result,
                                               rule="案例正文仅列相对限差，原程序另设绝对限差",result_ref=origin))
            for field,result,test in items:
                entry = detail[len(checks)]
                require(dict(kind=title,key=joint,field=field,**result)=={k:v for k,v in entry.items() if k!="line"},
                        "独立复核不一致：compare_detail.csv:"+str(entry["line"]))
                stats["items"] += 1
                stats["not_matching"] += not entry["verdict"].startswith("一致")
                checks.append(dict(detail_line=entry["line"],scope=scope,case_id=case,kind=title,key=joint,field=field,
                                   test=test,verdict=entry["verdict"],expected_line=ref["line"],actual_line=actual_line,
                                   result_ref=origin))
    require(len(detail)==len(checks) and len(excluded)==sum(not r["field"] for r in checks),"明细或省略数不一致")
    summary = unique(read_csv(CMP/"compare_summary.csv"),"case_id kind")
    require(set(summary)==set(counts) and all(int(summary[k][col])==val for k,d in counts.items()
            for col,val in d.items()),"原版统计不符")
    require(len(idx)==sum(len(t) for t in tables.values()),"行号追溯不全")
    return checks,detail,supplement,omitted


def classify(row,lookup):
    cid,obj,*tail = row["key"].split("|")
    field = row["field"]
    if not field:
        item = lookup["excluded"][row["kind"],row["key"]]
        why = "母线失电，参考表留空电压行" if item["reason"]=="dead_bus" else "支路停运，参考表仍列零功率行"
        return "约定差异",why+"；按设计 §8.4 省略，见 "+item["ref"]+"。","excluded",item["line"]
    if field in ("ip_ka","ith_ka"):
        if field=="ip_ka":
            name = "peaks"
            r = lookup[name][cid,obj]
            why = ("故障点 PF 实测 R/X 为 %.6f，参考反推 %.6f；扣除路径阻抗后参考机端约 %.6f，"
                   "符合参考源码峰值机阻 0.07X；PF 输入为 0.10X。两侧独立复算残差 %.3g / %.3g kA。"%
                   tuple(float(r[k]) for k in ("pf_rx","ref_rx_inferred","ref_generator_rx_inferred",
                                               "pf_residual_ka","ref_residual_ka")))
            if float(r["injection_equiv_ka"]):
                why += "已分离电流源项。"
        else:
            name = "thermal"
            r = lookup[name][cid,obj,tail[0]]
            heat = lookup["heat-points"][cid,obj,tail[0]]
            require(r["exceeds"]==heat["exceeds"]=="True" and int(heat["thermal_line"])==r["line"] and
                    heat["result_ref"]==r["result_ref"] and heat["pf_ka"]==row["actual"] and
                    float(heat["ref_ka"])==float(row["expected"]) and heat["minmax"]==tail[-1],
                    "热等效交叉检查失败")
            why = ("Tk=1 s，PF I″k/Ik=%.4f，按故障点 R/X 反推等效 n≈%.5f；参考源码 n=1。"
                   "扣除舍入、频率、初始电流与直流项后余 %.6g kA。"
                   % tuple(float(r[k]) for k in ("pf_ikss_over_ik","pf_n_terminal","remaining_ka")))
            if r["hz"]=="60":
                why += "仅将参考热效应的固定 50 Hz 换作 60 Hz，变动 %.6g kA。"%float(r["frequency_ka"])
            if float(r["pf_inv_equiv_ka"]):
                why += "电流源按两侧转移阻抗分别复算。"
            why += ("以故障点实测 Ik 为条件，%s（%s）后 PF−模型为 %.3g kA，见 %sheat-points.csv:%d。"
                    %(heat["route"],heat["model"].replace(";","、"),float(heat["pf_minus_model_ka"]),
                      EVIDENCE,heat["line"]))
            probe = lookup["feeder-totals"].get((cid,obj))
            if probe:
                require(tail[0]=="3ph" and heat["route"]==probe["route"] and heat["pf_ka"]==probe["bus_ith_ka"],
                        "补测与主表热等效电流不符")
                why += "同点另测 %s 个端口，见 %sfeeder-totals.csv:%d。"%(probe["ports"],EVIDENCE,probe["line"])
            else:
                why += "该点未做端口补测。"
        if field=="ip_ka" or r.get("synchronous_in_island")=="True":
            why += "同步机近端参考算法受限（案例 §6.2）。"
        category = "算法差异"
    else:
        name = "n07-delta"
        r = lookup[name][cid,obj,field]
        require(float(r["pf_minus_reference"])*float(r["predicted"])>0 and
                abs(float(r["unexplained"]))<abs(float(r["pf_minus_reference"])),"三绕组等值未解释差异")
        why = ("符合三绕组高压臂分接折算与励磁位置不同的等值假设；固定输入独立潮流给出的 PF−参考差 %.8g，"
               "未解释余量 %.3g（同字段单位）。"%(float(r["predicted"]),float(r["unexplained"])))
        category = "建模差异"
    return category,why+"见 "+EVIDENCE+name+".csv:"+str(r["line"])+"。",name,r["line"]


def open_cable(tables,refs):
    d = neutral.network("N02")
    line, = [x for x in d["lines"] if x["name"]=="L4"]
    p = d["line_types"][line["type"]]
    z = complex(p["r1"],p["x1"])*line["km"]
    y = 2j*math.pi*d["f_hz"]*p["c1_nf"]*1e-9*line["km"]
    rows = []
    for cid,case in neutral.suite().items():
        if case["network"]!=d["id"] or not case["expect"].startswith("ok"):
            continue
        off,sw = neutral.state(d,case)
        opened = [x for x in d["switches"] if x["element"]==line["name"] and not sw[x["name"]]]
        if not opened:
            continue
        require(line["name"] not in off and opened[0]["bus"]==line["to"],"线路端点不同")
        u = float(tables["lf_bus"][cid,line["frm"]]["u_kv"])/math.sqrt(3)
        end = u/(1+z*y/2)
        current = abs((u+end)*y/2)
        actual = tables["lf_branch"][cid,line["name"]]
        expected = refs["lf_branch"][cid,line["name"]]
        rows.append(dict(case_id=cid,element=line["name"],u_phase_kv=u,i_pi_ka=current,
                    pf_ka=actual["i_ka"],ref_ka=expected["i_ka"],pf_rounded_5=round(float(actual["i_ka"]),5),
                    delta_ka=float(actual["i_ka"])-float(expected["i_ka"]),loss_mw=actual["loss_mw"],
                    loss_pi_mw=3*abs(end*y/2)**2*z.real))
    require(rows and all(x["pf_rounded_5"]==float(x["ref_ka"])==round(x["i_pi_ka"],5) for x in rows),
            "开路电流的显示精度不能解释差异")
    write(OUT/"open-cable.csv",rows)


def summarize(checks,detail,supplement,omitted):
    lookup = {name:unique(annotated(OUT/(name+".csv")),cols) for name,cols in
              (("excluded","kind key"),("peaks","case_id location"),("thermal","case_id location fault_type"),
               ("heat-points","case_id location fault_type"),("feeder-totals","case_id location"),
               ("n07-delta","case_id object field"))}
    issues,index,extra = [],[],[]
    for x,r in zip(checks,detail,strict=True):
        if x["verdict"].startswith("一致"):
            continue
        cat,text,file,line = classify(r,lookup)
        issues.append(dict(case_id=x["case_id"],**{k:r[k] for k in REASON_COLS},category=cat,reason=text))
        model, ports, refs = "", "", ""
        if file=="thermal":
            cid,loc,ft,_,mode = r["key"].split("|")
            model = EVIDENCE+"heat-points.csv:"+str(lookup["heat-points"][cid,loc,ft]["line"])
            match = lookup["feeder-totals"].get((cid,loc))
            if match:
                ports = EVIDENCE+"feeder-totals.csv:"+str(match["line"])
                refs = match["branch_refs"]
        index.append(dict(discrepancy_line=len(issues)+1,detail_line=x["detail_line"],category=cat,
                          key=r["key"],field=r["field"],result_ref=x["result_ref"],evidence=EVIDENCE+file+".csv:"+str(line),
                          conditional_ith=model,port_check=ports,port_measurements=refs))
    for r in supplement:
        if r["verdict"]!="超差":
            continue
        if r["field"]=="i_ka":
            cat,text = "约定差异","开路充电电流按参考精度取五位小数后一致；案例正文和程序对小量判据不同。见 "+EVIDENCE+"open-cable.csv。"
        else:
            cat,text,_,_ = classify(r,lookup)
        extra.append(dict(case_id=r["key"].split("|")[0],**{k:r[k] for k in REASON_COLS},category=cat,reason=text))
    by_cat = Counter(r["category"] for r in issues)
    require(all(n>=3 for n in by_cat.values()),"不足三条的差异类别需说明")
    scopes = {}
    for label in ("all","normal","negative"):
        rows = [r for r in checks if label=="all" or r["scope"]==label]
        counts = Counter(r["verdict"] for r in rows)
        scopes[label] = dict(cases=len({r["case_id"] for r in rows}),items=len(rows),
                             matched=sum(v for k,v in counts.items() if k.startswith("一致")),verdicts=counts)
    ik = [r for r in checks if r["field"]=="ikss_ka"]
    require(len(ik)==238 and all(r["verdict"].startswith("一致") for r in ik),"初始短路比较有差异")
    peak = max((r for r in ik if r["test"]=="数值"),key=lambda r:abs(float(detail[r["detail_line"]-2]["rel_pct"])))
    result = dict(**scopes,by_category=by_cat,by_field=Counter(r["field"] or "缺行" for r in issues),
                  numeric_total=len(detail)-sum(not x["field"] for x in detail),
                  ikss=Counter(r["test"] for r in ik),largest_ikss_relative=detail[peak["detail_line"]-2],
                  empty_reference_fields=omitted,zero_reference_nan=sum(x["rel_pct"]=="nan" for x in detail),
                  third_end=Counter(r["verdict"] for r in supplement if "third" in r["field"]),
                  relative_only=Counter(r["verdict"] for r in supplement if "third" not in r["field"]),
                   extra_issues=len(extra),coverage_audit=True,
                   ith_conditional=sum(bool(x["conditional_ith"]) for x in index),
                   ith_ports_observed=sum(bool(x["port_check"]) for x in index),
                   ith_without_ports=[x["key"] for x in index if x["conditional_ith"] and not x["port_check"]])
    write(CMP/"scope.csv",checks)
    dump(CMP/"scope.json",result)
    write(ROOT/"discrepancies.csv",issues)
    write(CMP/"evidence.csv",index)
    write(CMP/"supplement.csv",supplement)
    write(CMP/"supplemental-discrepancies.csv",extra)
    print(result)


def negative():
    rows = []
    refusal, = [x for x in read(7,"radial") if x["event"]=="rejected"]
    for cid,x in neutral.suite().items():
        if not x["expect"].startswith("reject:"):
            continue
        groups = neutral.islands(neutral.network(x["network"].split("_")[0]),x)
        bad = [g for g in groups if not g["reference"] and g["loads"]]
        missing = [n for g in groups for n in g["missing_limit"]]
        label = "未在 PF 执行，未判定"
        evidence = ""
        if bad:
            require(x["expect"]=="reject:E_TOPOLOGY_INVALID","无参考岛的预期不同")
            label = "离线拓扑发现带负荷岛无参考电源，未在 PF 执行"
        if missing:
            require(refusal["case_id"]==cid and x["expect"]=="reject:"+refusal["reason"] and not refusal["short_calls"],
                    "缺参未在计算前拦截")
            evidence = refusal["ref"]
            label = "现场潮流有效；实验脚本拒绝短路，未调用短路命令"
        rows.append(dict(case_id=cid,expect=x["expect"],load_scale=x["load_scale"],missing_limit=";".join(missing),
                         buses_without_reference=";".join(n for g in bad for n in g["buses"]),
                         evidence=label,ref=evidence))
    require(len(rows)==6,"缺陷工况数量不同")
    write(OUT/"negative.csv",rows)


def run():
    neutral.inputs()
    tables,refs = [{k:unique(annotated(path/(k+".csv")),keys) for k,keys in KEYS.items()}
                   for path in (PF,CASES/"expected")]
    negative()
    open_cable(tables,refs)
    summarize(*compare_all(tables,refs))


if __name__=="__main__":
    run()
