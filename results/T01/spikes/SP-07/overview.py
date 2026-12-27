"""逐工况汇合求解、比较和限制。由原始测量核对差异，分开估计两侧模型与显示精度的影响。"""
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import (CASES, CLASSES, CMP, KEYS, OUT, PF, ROOT, SOURCES, TITLES, collect, dump, inputs,
                          neutral, read, read_csv, require, unique, write)
from differences import compare_all, negative_rows, numeric_limits
from evidence import digest, lf_bytes
from loadflow import PRECISION, radial_limit
from records import logfile

TABLES = {v:k for k,v in TITLES.items()}
EVIDENCE = "ft/FT-T01-007/output/"
# 仅列本次出现差异的字段；第三端按案例支路功率限差，L4 按正文的相对限差补查。
FIELDS = {
    "angle_deg": ("m:phiu","deg",.05,0.), "u_pu": ("m:u","p.u.",.001,0.),
    "q_from_mvar": ("m:Q:bushv","Mvar",.005,.005), "q_third_mvar": ("m:Q:buslv","Mvar",.005,.005),
    "loss_mw": ("c:Ploss","MW",.0005,.02), "i_ka": ("m:I:bus1","kA",0.,.005),
    "ip_ka": ("m:ip","kA",0.,.02), "ith_ka": ("m:Ith","kA",0.,.02),
}


def numbered(file):
    return [dict(r,line=i) for i,r in enumerate(read_csv(file),2)]


def check_rows(file, rows, message):
    """核实磁盘上的键、次序和判据；行号始终由现场文件或交付表重新编号。"""
    require(read_csv(file) == [{k:str(v) for k,v in row.items()} for row in rows], message)


def sources(tests):
    """向上查至本次成功求解和原始通道，另给出对应的 FT 拼接日志位置。"""
    events, runs, lf, warnings = {}, {}, {}, {}
    windows = unique(numbered(ROOT/"ft/windows.csv"),"source")
    unsupplied = json.loads((ROOT/"ft/FT-T01-004/output/warnings.json").read_text(encoding="utf8"))
    markers = Counter(x["pid"] for x in unsupplied if x["unsupplied_marker"])
    for n, stage in SOURCES:
        folder = ROOT/f"ft/FT-T01-{n:03}"
        file = logfile(n,stage)
        path = file.relative_to(ROOT).as_posix()
        entry, = [x for x in read_csv(folder/"input/runs.csv") if x["source"] == path]
        first, last = int(entry["first_line"]), int(entry["last_line"])
        log = folder/"log.txt"
        records = read(n,stage)
        require(entry["status"] == "complete" and entry["exit_code"] == "0" and entry["sha256_lf"] == digest(file)
                and entry["revision"] == records[0]["revision"] and last-first+1 == len(records)
                and lf_bytes(log).splitlines()[first-1:last] == lf_bytes(file).splitlines(), "FT 区段不符："+path)
        runs[path] = (log.relative_to(ROOT).as_posix(), first)
        for cid, points in collect(records,tests).items():
            require(cid not in lf and not points[0]["keys"], "潮流工况来源不唯一")
            alert_lines = []
            # 窗口和工作库为两路独立记录。保留窗口原分类，失电只作同批旁证。
            if points[0]["window"]["categories"].get("有功超过上限"):
                w = records[points[0]["window"]["line"]]
                require(w["event"] == "active_limit_warning" and w["label"] == cid+"-lf"
                        and w["category"] == "有功超过上限" and w["sources"],
                        "主表潮流告警未核明")
                for name in w["sources"]:
                    warnings[cid,name] = w["ref"]
            for point in points:
                window = point["window"]
                if window["warnings"]:
                    x = windows.get((window["ref"],))
                    require(x and x["status"]=="complete" and x["pid"]==str(window["pid"])
                            and x["label"]==window["label"] and x["categories"]==str(window["categories"])
                            and int(x["warnings"])==window["warnings"]==1, "主表与告警清单不符")
                    alert_lines.append(x["line"])
                    if window["categories"] == {"未分类":1}:
                        require(points[0]["events"]["dead_bus"] and markers[window["pid"]]>0, "缺失电旁证")
                        markers[window["pid"]] -= 1
                    else:
                        require(point is points[0] and window["categories"]=={"有功超过上限":1}, "未核明的主表警告")
                for kind in (*KEYS,"dead_branch","dead_bus"):
                    for event in point["events"][kind]:
                        ref = event["ref"]
                        require(ref not in events and event.get("row",event)["case_id"] == cid, "求解归属不唯一")
                        events[ref] = point,event
            lf[cid] = (points[0]["solve"]["ref"],";".join(map(str,alert_lines)))

    def locate(ref, table, key, field, channel, unit, actual):
        point, event = events[ref]
        path, line = ref.rsplit(":",1)
        log, first = runs[path]
        measurement = ref
        require(event.get("row",event)["case_id"] == key[0], "工况与原始记录不符："+ref)
        if field:
            row = event["row"]
            require(event["event"] == table and tuple(row[k] for k in KEYS[table].split()) == key
                    and row[field] == actual, "原始行与主表不符："+ref)
            cls = event.get("pf_class","ElmTerm")
            item, measurement = point["measure"][cls,key[1],channel]
            require(item["unit"].strip() == unit and item["value"] == actual, "测量不符："+measurement)
            if field == "loss_mw":
                require(sum(point["measure"][cls,key[1],"m:P:"+p][0]["value"]
                            for p in ("bushv","busmv","buslv")) == actual, "三端功率和不同")
            if field == "i_ka":
                require(point["measure"][cls,key[1],"m:I:bus2"][0]["value"] <= actual, "首端并非最大")
        elif table == "lf_bus":
            require(event["event"] == "dead_bus" and event["bus"] == key[1], "失电母线错位")
        else:
            require(event["event"] == "dead_branch" and event["outserv"] == 1 and event["element"] == key[1],
                    "停运支路错位")
        file, number = measurement.rsplit(":",1)
        require(path == file and point["solve"]["line"] < int(number) <= int(line), "测量次序不符")
        return dict(solve_ref=point["solve"]["ref"], measurement_ref=measurement,
                    ft_measurement_ref=f"{log}:{first+int(number)-1}", result_ref=ref)
    require(lf.keys() == tests.keys() and not any(markers.values()), "现场潮流或失电证据缺失")
    return locate,lf,warnings


def currents(tests, tables, expected, detail, locate):
    """用发布值完整精度复核。邻近舍入端点只作敏感性检查，判据与主表保持不变。"""
    comparisons = unique((r for r in detail if r["field"] == "ikss_ka"),"key")
    phases = unique(read_csv(OUT/"phases.csv"),"case_id location fault_type")
    bounds = unique(numbered(OUT/"converter-limits.csv"),"case_id location")
    models = unique(numbered(OUT/"sequence.csv"),"case_id location fault_type")
    thermal = unique(read_csv(OUT/"thermal.csv"),"case_id location fault_type")
    diagnostics = unique((r for r in detail if r["field"] in ("ip_ka","ith_ka")),"key field")
    rows = []
    for key,a in tables["sc_results"].items():
        cid,bus,kind,method,mode = key
        r = expected["sc_results"][key]
        joined = "|".join(key)
        c = comparisons[joined,]
        pf, ref = float(a["ikss_ka"]),float(r["ikss_ka"])
        network = neutral.network(tests[cid]["network"].split("_")[0])
        g, = [x for x in neutral.islands(network,tests[cid]) if bus in x["buses"]]
        sync = bool(g["synchronous"])
        require(a["purpose"] == r["purpose"] and not r["ib_ka"] and int(c["actual_line"]) == a["line"]
                and int(c["expected_line"]) == r["line"] and c["verdict"].startswith("一致"), "短路键或用途不符")
        phase = "" if kind == "3ph" else phases[cid,bus,kind]["selected"]
        require(phase == {"3ph":"","1ph_g":"A","2ph":"B"}[kind], "主表故障选相不符")
        if phase:
            branch = phases[cid,bus,kind]
            require(branch["result_ref"] == c["result_ref"] and branch["ikss_ka"] == a["ikss_ka"]
                    and [float(branch[p+"_ka"]) for p in "ABC"] == ([pf,0,0] if kind=="1ph_g" else [0,pf,pf]),
                    "三相测量与选相结果不符")
        raw = "m:Ikss"+(":"+phase if phase else "")
        source = locate(c["result_ref"],"sc_results",key,"ikss_ka",raw,"kA",pf)
        relative = limit_pct = rounding = measured_ik_ref = ""
        model_ref = ""
        if c["test"] == "数值":
            require(not g["converter_only"] and a["confidence"] == "B" and not r["ik_ka"] and ref > 0,
                    "数值点分类不同")
            limit_pct = 1 if kind == "3ph" and mode == "max" else 2
            limit, tested = ref*limit_pct/100, abs(pf-ref)
            relative = 100*(pf-ref)/ref
            rounding = max(abs(100*(pf-x)/x) for x in (ref-.000005,ref+.000005))
            require(tested <= limit, "数值比较未通过")
            model = models[cid,bus,kind]
            require(model["minmax"] == mode and model["result_ref"] == c["result_ref"]
                    and float(model["pf_ka"]) == pf and float(model["reference_ka"]) == ref
                    and pf-float(model["model_ka"]) == float(model["pf_minus_model_ka"])
                    and round(float(model["reference_model_ka"]),5) == ref, "序网络与比对点错位")
            model_ref = EVIDENCE+"sequence.csv:"+str(model["line"])
        else:
            b = bounds[cid,bus]
            model_ref = EVIDENCE+"converter-limits.csv:"+str(b["line"])
            require(g["converter_only"] and a["confidence"] == b["confidence"] == "C" and b["formal_use"] == "False"
                    and b["meets"] == "True" and not g["missing_limit"]
                    and b["pf_ka"] == a["ikss_ka"] and "不用于正式结论" in a["note"], "纯变流器用途未受限")
            tested = pf
            if c["test"] == "上限":
                limit = ref*1.02
                require(r["ik_ka"] == r["ikss_ka"] and mode == "max" and pf <= limit and b["infeed"] == "上限筛查"
                        and float(b["criterion_ka"]) == 1.02*float(b["analytical_ka"])
                        and round(float(b["analytical_ka"]),5) == ref and pf <= float(b["criterion_ka"]),
                        "两种精度的上限筛查不符")
                measured_ik_ref = locate(c["result_ref"],"sc_results",key,"ik_ka","m:Ik","kA",
                                         float(a["ik_ka"]))["measurement_ref"]
            else:
                limit = 1e-6
                require(c["test"] == b["infeed"] == "无有效馈入" and mode == "min" and ref == 0 and not r["ik_ka"]
                        and not b["analytical_ka"] and float(b["criterion_ka"]) == limit
                        and pf < limit and "禁止用于灵敏度" in a["note"], "无馈入标记不符")
        flags = {}
        for f in ("ip_ka","ith_ka"):
            d = diagnostics.get((joined,f))
            require(bool(r[f]) == bool(d), "参考空值与比较范围不符")
            flags[f[:-3]+"_verdict"] = d["verdict"] if d else "参考留空"
        require(bool(r["ip_ka"]) == bool(r["ith_ka"]), "峰值和热效应的比较范围不同")
        if r["ith_ka"]:
            require(thermal[cid,bus,kind]["synchronous_in_island"] == str(sync), "故障岛源集合不符")
        rows.append(dict(case_id=cid,location=bus,fault_type=kind,minmax=mode,method=method,channel=raw,
                         confidence=a["confidence"],test=c["test"],pf_ka=pf,reference_ka=ref,relative_pct=relative,
                         tolerance_pct=limit_pct,rounding_worst_abs_pct=rounding,tested_ka=tested,threshold_ka=limit,
                         margin_ka=limit-tested,synchronous_in_island=sync,**flags,
                         analytical_ik_column_ka=r["ik_ka"],pf_ik_ka=a["ik_ka"],analytical_pair_ref=measured_ik_ref,
                         detail_line=c["detail_line"],reference_line=r["line"],pf_line=a["line"],
                         model_ref=model_ref,**source))
    require(len(rows) == len(comparisons) == len(expected["sc_results"]) == len(bounds)+len(models) == 238,
            "初始短路核对缺行")
    require(len(phases) == sum(x["fault_type"]!="3ph" for x in rows) and len(thermal)*2 == len(diagnostics),
            "非对称故障或热效应范围不符")
    return rows


def rounding_checks(pf, ref, digits, absolute, relative):
    # |PF−v|−max(a,b|v|) 在 PF 左侧严格递减，右侧严格递增，b<1。
    # 两端给出最大值，距 PF 最近处给出最小值；同时检查三处可覆盖整个区间。
    half = .5*10**-digits
    points = (ref-half,ref+half,min(ref+half,max(ref-half,pf)))
    return [abs(pf-v)<=max(absolute,relative*abs(v)) for v in points]


def by_field(detail, tables, expected):
    """双侧数值比较按字段和限差分组，核查整个参考舍入区间能否改变判定。"""
    official = numbered(CMP/"compare_detail.csv")
    samples = defaultdict(list)
    for r,d in zip(detail,official,strict=True):
        require(d["line"] == int(r["detail_line"]) == r["line"] and r["case_id"] == d["key"].split("|")[0] and all(
                d[k] == r[k] for k in ("kind","key","field","verdict")), "原版明细与范围表不同")
        if r["test"] != "数值":
            require(r["test"] in ("上限","无有效馈入","停运或失电"), "未知判据")
            continue
        table, key, f = TABLES[r["kind"]], tuple(r["key"].split("|")), r["field"]
        a, e = tables[table][key], expected[table][key]
        pf, ref = float(a[f]), float(e[f])
        require((a["line"],e["line"]) == (int(r["actual_line"]),int(r["expected_line"]))
                and pf == float(d["actual"]) and ref == float(d["expected"])
                and math.isfinite(pf) and math.isfinite(ref), "现场、参考或明细的数值与行号不同")
        absolute,relative = numeric_limits(f,e)
        limit = max(absolute,relative*abs(ref))
        require(limit>0 and 0<=relative<1, "无法计算本项限差余量")
        within = abs(pf-ref) <= limit
        require(r["verdict"] == ("一致" if within else "超差"), "数值判定无法复现")
        digits = PRECISION.get(f,5)
        stable = all(x == within for x in rounding_checks(pf,ref,digits,absolute,relative))
        samples[f,absolute,relative].append(dict(key=r["key"],line=d["line"],normal=r["scope"]=="normal",
                zero=ref==0,within=within,used_pct=100*abs(pf-ref)/limit,diff=pf-ref,stable=stable,
                same_at_precision=round(pf,digits)==ref))
    result = []
    for (field,absolute,relative),group in samples.items():
        good = [r for r in group if r["within"]]
        bad = [r for r in group if not r["within"]]
        close = max(good,key=lambda r:r["used_pct"])
        beyond = min(bad,key=lambda r:r["used_pct"],default={})
        largest = max(group,key=lambda r:abs(r["diff"]))
        result.append(dict(field=field,decimals=PRECISION.get(field,5),absolute_tolerance=absolute,
                relative_tolerance_pct=relative*100,items=len(group),normal=sum(x["normal"] for x in group),
                negative=sum(not x["normal"] for x in group),matched=len(good),exceeded=len(bad),
                zero_reference=sum(x["zero"] for x in group),same_at_precision=sum(x["same_at_precision"] for x in group),
                stable_in_rounding_interval=sum(x["stable"] for x in group),
                largest_matched_pct_of_limit=close["used_pct"],matched_line=close["line"],matched_key=close["key"],
                smallest_exceeded_pct_of_limit=beyond.get("used_pct",""),exceeded_line=beyond.get("line",""),
                exceeded_key=beyond.get("key",""),largest_signed_gap=largest["diff"],largest_line=largest["line"],
                largest_key=largest["key"]))
    return result


def issues(tables, expected, detail, locate):
    """按两套等值各自求解后的差，核对原程序超差和另列的补比较。"""
    lf = unique(numbered(OUT/"lf-model.csv"),"case_id table object field")
    peak = unique(numbered(OUT/"peak-thermal-model.csv"),"case_id location fault_type")
    heat = unique(numbered(OUT/"heat-points.csv"),"case_id location fault_type")
    extra = unique(numbered(CMP/"supplement.csv"),"kind key field")
    base = unique((x for x in detail if not x["verdict"].startswith("一致")),"kind key field")
    links = numbered(CMP/"evidence.csv")
    lookup = unique(links,"key field")
    original = numbered(ROOT/"discrepancies.csv")
    supplement = numbered(CMP/"supplemental-discrepancies.csv")
    require(len(original) == len(base) == len(links) and len(supplement) == sum(r["verdict"] == "超差"
            for r in extra.values()), "差异数与原比较不符")
    rows = []
    for group,entries,comparison in (("原版",original,base),("补比较",supplement,extra)):
        unique(entries,"kind key field")
        for x in entries:
            table = TABLES[x["kind"]]
            key = tuple(x["key"].split("|"))
            cid, obj = key[:2]
            f = x["field"]
            where = comparison[x["kind"],x["key"],f]
            r, a = expected[table][key],tables[table].get(key)
            ref = where["result_ref"]
            require(x["case_id"] == cid and x["reason"].strip(), "差异工况或原因不符")
            if group == "原版":
                link = lookup[x["key"],f]
                require(link["line"] == x["line"] == int(link["discrepancy_line"]) and link["result_ref"] == ref
                        and link["category"] == x["category"] and link["detail_line"] == where["detail_line"]
                        and int(where["expected_line"]) == r["line"] and
                        (int(where["actual_line"]) == a["line"] if a else not where["actual_line"]), "差异索引错位")
            heading = dict(group=group,issue_line=x["line"],comparison_line=where.get("detail_line",where["line"]),
                           category=x["category"],case_id=cid,object=obj,field=f,table=table,reference_line=r["line"],
                           pf_line=a["line"] if a else "")
            channel = unit = pf = exp = threshold = diff = model_pf = model_ref = effect = rest = fraction = ""
            r1 = r2 = stable = endpoints = ""
            if f:
                channel,unit,abs_lim,rel_lim = FIELDS[f]
                pf,exp = float(a[f]),float(r[f])
                diff = pf-exp
                threshold = max(abs_lim,abs(exp)*rel_lim)
                require(float(x["actual"]) == pf and float(x["expected"]) == exp and abs(diff) > threshold
                        and where["verdict"] == "超差", "差异未复现")
                decisions = rounding_checks(pf,exp,PRECISION.get(f,5),abs_lim,rel_lim)
                endpoints,stable = not any(decisions[:2]),not any(decisions)
                if table == "sc_results":
                    require(key[2] == "3ph" and x["category"] == "算法差异", "算法差异分类不符")
                    m = peak[cid,obj,key[2]]
                    require(m["minmax"] == key[-1] and float(m["pf_"+f]) == pf and float(m["ref_"+f]) == exp,
                            "短路复算与两侧原值不同")
                    model_ref = float(m["ref_model_"+f])
                    r2 = EVIDENCE+"peak-thermal-model.csv:"+str(m["line"])
                    if f == "ith_ka":
                        h = heat[cid,obj,key[2]]
                        require(h["result_ref"] == ref and h["pf_ik_ka"] == a["ik_ka"] and h["minmax"] == key[-1]
                                and float(h["pf_ka"]) == pf and float(h["ref_ka"]) == exp
                                and pf-float(h["predicted_ka"]) == float(h["pf_minus_model_ka"]), "稳态条件不符")
                        model_pf = float(h["predicted_ka"])
                        r1 = EVIDENCE+"heat-points.csv:"+str(h["line"])
                    else:
                        model_pf, r1 = float(m["model_ip_ka"]), r2
                        require(pf-model_pf == float(m["pf_ip_residual_ka"]), "峰值模型残差不同")
                else:
                    m = lf[cid,table,obj,f]
                    require(float(m["pf"]) == pf and float(m["reference"]) == exp
                            and pf-float(m["pf_model"]) == float(m["pf_residual"])
                            and int(m["pf_line"]) == a["line"] and int(m["reference_line"]) == r["line"],
                            "潮流复算与两侧原值不同")
                    model_pf,model_ref = float(m["pf_model"]),float(m["reference_model"])
                    r1 = r2 = EVIDENCE+"lf-model.csv:"+str(m["line"])
                    require(x["category"] == ("约定差异" if f == "i_ka" else "建模差异"), "潮流差异分类不符")
                require(m["result_ref"] == ref and round(model_ref,PRECISION.get(f,5)) == exp, "模型证据不符")
                effect = model_pf-model_ref
                rest = diff-effect
                fraction = abs(rest/diff)*100
            else:
                require(a is None and where["verdict"] == "缺失" and x["category"] == "约定差异", "列示约定不同")
            source = locate(ref,table,key,f,channel,unit,pf)
            rows.append(dict(**heading,channel=channel,unit=unit,reference=exp,pf=pf,pf_minus_reference=diff,
                             threshold=threshold,exceeds_at_both_rounding_endpoints=endpoints,
                             exceeds_throughout_rounding_interval=stable,pf_model=model_pf,
                             reference_model=model_ref,model_difference=effect,remaining=rest,abs_remaining_pct_of_gap=fraction,
                             uses_measured_ik=f=="ith_ka",pf_model_ref=r1,reference_model_ref=r2,**source))
    return rows


def extrema(tables, expected):
    """按主表原顺序和原精度找极值，另按发布精度列全体并列对象。"""
    reference = unique(numbered(CASES/"expected/summary.csv"),"case_id")
    model = unique(numbered(OUT/"lf-summary.csv"),"case_id")
    scope = unique(numbered(OUT/"coverage.csv"),"case_id")
    require(model.keys() == scope.keys(), "极值核对工况不全")
    rows, results = [], {}
    for (cid,), coverage in scope.items():
        ref, m = reference[cid,], model[cid,]
        data = {table:[r for k,r in tables[table].items() if k[0] == cid] for table in ("lf_bus","lf_branch")}
        require(len(data["lf_bus"]) == int(coverage["live_buses"]) and len(data["lf_branch"]) == int(coverage["branches"])
                and ref["line"] == int(m["reference_line"]), "主表与极值汇总行数或行号不同")
        metrics = dict(first_extrema_line=len(rows)+2)
        for table,name,field,func,metric,where in (
                ("lf_bus","bus","u_pu",min,"u_min_pu","u_min_bus"),
                ("lf_bus","bus","u_pu",max,"u_max_pu","u_max_bus"),
                ("lf_branch","element","loading_pct",max,"loading_max_pct","loading_max_element")):
            vals = {x[name]:float(x[field]) for x in data[table]}
            source = {n:float(expected[table][cid,n][field]) for n in vals}
            digits = PRECISION[field]
            pf, published = func(vals.values()), float(ref[metric])
            exact = [n for n,v in vals.items() if v == pf]
            at_precision = [n for n,v in vals.items() if round(v,digits) == round(pf,digits)]
            reported = ref[where]
            tied = [n for n,v in source.items() if v == published]
            require(func(source.values()) == published == float(m[metric]) and reported in tied
                    and reported == m[where] and set(tied) == set(m[where+"_at_precision"].split(";")),
                    "参考明细、汇总与极值模型不符："+cid)
            metrics[metric] = pf
            metrics[where] = exact[0]
            rows.append(dict(case_id=cid,metric=metric,decimals=digits,pf=pf,reference=published,
                             pf_minus_reference=pf-published,first_pf=exact[0],reference_choice=reported,
                             pf_exact=";".join(exact),pf_at_precision=";".join(at_precision),
                             reference_at_precision=";".join(tied),same_first=exact[0]==reported,
                             reference_choice_is_exact=reported in exact,
                             same_set_at_precision=set(at_precision)==set(tied),
                             pf_choice_spread=abs(pf-vals[reported]),pf_line=tables[table][cid,exact[0]]["line"],
                             pf_at_reference_line=tables[table][cid,reported]["line"],
                             reference_line=expected[table][cid,reported]["line"],
                             summary_line=ref["line"],model_line=m["line"]))
        branches = data["lf_branch"]
        for b in branches:
            other = expected["lf_branch"][cid,b["element"]]
            require(other["class"] == CLASSES[b["class"]] and bool(b["third_bus"]) == (b["class"]=="transformer3w"),
                    "支路类别或第三端存疑："+cid)
        # 保留三种口径：PF 全端代数和、发布程序实际汇总、按完整网络复算的参考等值。
        total = math.fsum(float(x["loss_mw"]) for x in branches)
        third = math.fsum(float(x["loss_mw"]) for x in branches if x["third_bus"])
        exported = float(ref["loss_mw"])
        all_model = float(m["all_branches_mw"])
        require(round(all_model-float(m["t3w_mw"]),6) == exported == float(m["exported_mw"]),
                "参考汇总的损耗范围不符："+cid)
        results[cid] = dict(**metrics,loss_mw=total,pf_t3w_loss_mw=third,reference_exported_mw=exported,
                            pf_minus_exported_mw=total-exported,reference_model_all_mw=all_model,
                            pf_minus_model_all_mw=total-all_model,loss_model_line=m["line"])
    return rows,results


def operational_flags(tables, expected, locate, warnings):
    """从全部主表量再找一次越限，区分电压、负载率和原生有功警告。"""
    screens = numbered(OUT/"screen-check.csv")
    alerts = unique(screens,"case_id object unit")
    count = 0
    for table,field,unit,low,high,channel in (("lf_bus","u_pu","p.u.",.95,1.05,"m:u"),
                                            ("lf_branch","loading_pct","%",0,100,"c:loading")):
        for key,item in tables[table].items():
            value = float(item[field])
            if low <= value <= high:
                continue
            count += 1
            x = alerts.get((*key,unit))
            require(x and float(x["limit"]) == (high if value>high else low) and float(x["value"]) == value
                    and float(x["reference"]) == float(expected[table][key][field])
                    and x["direction"] == ("高" if value>high else "低"), "运行筛查与主表不符")
            locate(x["ref"],table,key,field,channel,unit,value)
    require(count == len(alerts), "运行筛查存在多余行")
    limits = unique(numbered(OUT/"generator-limits.csv"),"case_id source")
    synchronous = unique((x for x in read_csv(OUT/"source-power.csv") if x["pf_class"]=="ElmSym"),"case_id source")
    require(limits.keys() == synchronous.keys(), "同步机运行限制覆盖不全")
    measured = {}
    for stage in ("angles","rating"):
        for obs in read(7,stage):
            if obs["event"] == "solve":
                label = obs["label"]
            elif obs["event"] == "machine_limit":
                require(label.endswith("-lf") and obs["obj"][0] == "ElmSym", "上限测点不是同步机潮流")
                key = (label.removesuffix("-lf"),obs["obj"][1])
                require(key not in measured, "重复的同步机出力补测")
                measured[key] = obs
    require(limits.keys() == measured.keys(), "同步机运行限制补测不全")
    for key,x in limits.items():
        obs = measured[key]
        p,cap = float(x["p_mw"]),float(x["pmax_mw"])
        require(obs["ref"] == x["ref"] and x["p_mw"] == synchronous[key]["p_mw"]
                and all(obs["fields"][name]["unit"].strip()=="MW" and obs["fields"][name]["value"]==val
                        for name,val in (("c:Pmax",cap),("m:P:bus1",p)))
                and x["exceeds"] == str(p>cap) and float(x["above_mw"]) == max(0,p-cap)
                and float(x["excess_pct"]) == max(0,100*(p/cap-1)), "有功上限与实测不符")
    excess = {k:x for k,x in limits.items() if x["exceeds"] == "True"}
    require(excess.keys() == warnings.keys(), "有功上限与主表警告不符")
    return screens,[dict(x,warning_ref=warnings[k]) for k,x in excess.items()]


def cases(detail, checks, exceptions, metrics, lf, screens, excess):
    coverage = unique(numbered(OUT/"coverage.csv"),"case_id")
    check_rows(OUT/"negative.csv",negative_rows(),"缺陷工况与现场拒绝或拓扑不符")
    negative = unique(numbered(OUT/"negative.csv"),"case_id")
    reference = unique(numbered(CASES/"expected/summary.csv"),"case_id")
    voltage = json.loads((OUT/"voltage-bound.json").read_text(encoding="utf8"))
    require(voltage == radial_limit() and not voltage["pf_executed"] and voltage["inconsistent_lines"],
            "缺陷工况无解旁证不符")
    empty = {k:"" for k in next(iter(metrics.values()))}
    rows = []
    for line,(cid,case) in enumerate(neutral.suite().items(),2):
        c, neg = coverage.get((cid,),{}),negative.get((cid,),{})
        require(bool(neg) == case["expect"].startswith("reject:") and (neg or c), "工况状态不明")
        ref = reference[cid,]
        if cid == voltage["case_id"]:
            require(neg and not c and ref["lf_converged"] == "False", "缺陷工况不能记为现场计算")
            offline = "恒功率模型电压上下界矛盾："+",".join(voltage["inconsistent_lines"])
        else:
            require(ref["lf_converged"] == ("True" if c else ""), "参考潮流执行状态不同")
            offline = "带负荷岛缺参考源" if neg.get("buses_without_reference") else ""
        if c:
            require(c["valid_lf"] == "1" and c["network"] == case["network"] and c["expect"] == case["expect"]
                    and cid in lf and lf[cid][0] == c["lf_ref"]
                    and c["sc_failed"] == c["sc_unevaluated"] == "0", "主表工况不完整："+cid)
        def selected(items):
            return [r for r in items if r["case_id"] == cid]
        block = selected(detail)
        points = selected(checks)
        problems = selected(exceptions)
        d = [x for x in problems if x["group"] == "原版"]
        kinds = Counter(x["category"] for x in d)
        grades = Counter(x["confidence"] for x in points)
        missing = sum(x["verdict"] == "缺失" for x in block)
        over = sum(x["verdict"] == "超差" for x in block)
        require(bool(block) == bool(c) and len(points) == int(c.get("sc_valid",0))
                and len(d) == over+missing, "分工况范围不同："+cid)
        sc_plan = neutral.faults(neutral.network(case["network"].split("_")[0]),case)
        if c:
            require(int(c["sc_planned"]) == len(sc_plan) == len(points)+int(c["sc_rejected"]), "故障计划不符")
            require([(x["location"],x["fault_type"]) for x in points] == ([] if neg else sc_plan)
                    and all(x["confidence"] in case["expect_grade"].split("或") for x in points),
                    "故障组合或等级与计划不同")
            require(all(x["scope"] == c["scope"] == ("negative" if neg else "normal") for x in block),
                    "正常工况与缺陷工况错位")
        rows.append(dict(case_id=cid,network=case["network"],suite_line=line,expect=case["expect"],
                         status=neg.get("evidence","正常工况现场完成"),reference_summary_line=ref["line"],
                         reference_lf_converged=ref["lf_converged"],offline_check=offline,coverage_line=c.get("line",""),
                         negative_line=neg.get("line",""),valid_lf=c.get("valid_lf",""),islands=c.get("islands",""),
                         buses=c.get("live_buses",""),branches=c.get("branches",""),requested_sc=len(sc_plan),
                         valid_sc=c.get("sc_valid",""),rejected_sc=c.get("sc_rejected",""),
                         grade_b=grades["B"] if c else "",grade_c=grades["C"] if c else "",
                         compared=len(block),matched=len(block)-len(d),exceeded=over,missing=missing,
                         convention=kinds["约定差异"],modelling=kinds["建模差异"],algorithm=kinds["算法差异"],
                         discrepancy_lines=";".join(str(x["issue_line"]) for x in d),
                         additional_lines=";".join(str(x["issue_line"]) for x in problems if x["group"] == "补比较"),
                         screen_lines=";".join(str(x["line"]) for x in selected(screens)),
                         generator_limit_lines=";".join(str(x["line"]) for x in selected(excess)),
                         active_warning_ref=";".join(x["warning_ref"] for x in selected(excess)),
                         window_lines=lf[cid][1] if c else "",lf_ref=c.get("lf_ref",""),
                         **metrics.get(cid,empty)))
    require(len(rows) == len(reference) == 39 and sum(x["compared"] for x in rows) == len(detail)
            and sum(bool(x["coverage_line"]) for x in rows) == len(coverage)
            and sum(bool(x["negative_line"]) for x in rows) == len(negative), "总工况或比较数不同")
    return rows


def summary(by_case, checks, exceptions, fields, extremes):
    counts = dict(core=len(by_case),field_lf=sum(int(x["valid_lf"] or 0) for x in by_case),
                  with_original_issues=sum(bool(x["discrepancy_lines"]) for x in by_case),
                  with_additional_issues=sum(bool(x["additional_lines"]) for x in by_case),
                  with_voltage_or_loading_flags=sum(bool(x["screen_lines"]) for x in by_case),
                  with_active_power_flags=sum(bool(x["generator_limit_lines"]) for x in by_case))
    numeric = [r for r in checks if r["test"] == "数值"]
    maximum = []
    for mode,kind in dict.fromkeys((x["minmax"],x["fault_type"]) for x in numeric):
        group = [r for r in numeric if (r["minmax"],r["fault_type"]) == (mode,kind)]
        peak = max(group,key=lambda r:abs(r["relative_pct"]))
        maximum.append(dict(minmax=mode,fault_type=kind,points=len(group),case_id=peak["case_id"],location=peak["location"],
                            relative_pct=peak["relative_pct"],tolerance_pct=peak["tolerance_pct"],
                            rounding_worst_abs_pct=max(r["rounding_worst_abs_pct"] for r in group),
                            detail_line=peak["detail_line"]))
    diagnostic = {}
    for sync in (True,False):
        subset = [x for x in checks if x["synchronous_in_island"] == sync and x["ip_verdict"] != "参考留空"]
        diagnostic["with_synchronous" if sync else "without_synchronous"] = dict(
            points=len(subset),ip_exceeded=sum(x["ip_verdict"] == "超差" for x in subset),
            ith_exceeded=sum(x["ith_verdict"] == "超差" for x in subset))
    published = [x for x in checks if x["analytical_ik_column_ka"]]
    outliers = [x for x in exceptions if x["group"] == "原版" and x["field"]]
    effect = {}
    for f in dict.fromkeys(x["field"] for x in outliers):
        group = [x for x in outliers if x["field"] == f]
        largest = max(group,key=lambda x:x["abs_remaining_pct_of_gap"])
        effect[f] = dict(points=len(group),unit=largest["unit"],max_abs_remaining=max(abs(x["remaining"]) for x in group),
                         max_abs_remaining_pct_of_gap=largest["abs_remaining_pct_of_gap"],issue_line=largest["issue_line"])
    stable = {k:sum(x[k] for x in fields) for k in ("items","normal","negative","matched","exceeded",
                                                  "zero_reference","same_at_precision","stable_in_rounding_interval")}
    require(stable["exceeded"] == len(outliers) and stable["items"] == sum(x["compared"]-x["missing"] for x in by_case)
            -sum(x["confidence"] == "C" for x in checks), "分字段数值判据与总范围不同")
    positions = dict(total=len(extremes),cases_with_different_first=len({x["case_id"] for x in extremes if not x["same_first"]}),
                     different_first=sum(not x["same_first"] for x in extremes),
                     not_exact=sum(not x["reference_choice_is_exact"] for x in extremes),
                     tied=sum(";" in x["reference_at_precision"] for x in extremes),
                     same_set_at_precision=sum(x["same_set_at_precision"] for x in extremes))
    for metric in dict.fromkeys(x["metric"] for x in extremes):
        series = [x for x in extremes if x["metric"] == metric]
        positions[metric] = dict(max_abs_choice_spread=max(x["pf_choice_spread"] for x in series),
                                 max_abs_gap=max(abs(x["pf_minus_reference"]) for x in series))
    return dict(cases=counts,numeric_ikss=len(numeric),largest_by_fault=maximum,
                numeric_ikss_within_at_both_endpoints=sum(x["rounding_worst_abs_pct"] <= x["tolerance_pct"] for x in numeric),
                peak_and_thermal=diagnostic,analytical_ik_values=len(published),
                analytical_ik_pf_zero_lines=[x["pf_line"] for x in published if float(x["pf_ik_ka"]) == 0],
                quantitative_issues=len(outliers),matching_sign=sum(x["pf_minus_reference"]*x["model_difference"] > 0
                for x in outliers),still_exceeded_at_both_endpoints=sum(x["exceeds_at_both_rounding_endpoints"] for x in outliers),
                still_exceeded_throughout_interval=sum(x["exceeds_throughout_rounding_interval"] for x in outliers),
                model_gaps=effect,additional_unstable_fields=[x["issue_line"] for x in exceptions if
                x["group"] == "补比较" and not x["exceeds_throughout_rounding_interval"]],two_sided=stable,
                extrema=positions)


def run():
    tests = inputs()
    locate,lf,warnings = sources(tests)
    detail = numbered(CMP/"scope.csv")
    tables,expected = [{name:unique(numbered(base/(name+".csv")),key) for name,key in KEYS.items()}
                       for base in (PF,CASES/"expected")]
    scope,_,supplement,_ = compare_all(tables,expected)
    check_rows(CMP/"scope.csv",scope,"原版比较的判据或证据位置不同")
    check_rows(CMP/"supplement.csv",supplement,"补比较的判据或证据位置不同")
    checks = currents(tests,tables,expected,detail,locate)
    fields = by_field(detail,tables,expected)
    exceptions = issues(tables,expected,detail,locate)
    extremes,metrics = extrema(tables,expected)
    screens,excess = operational_flags(tables,expected,locate,warnings)
    by_case = cases(detail,checks,exceptions,metrics,lf,screens,excess)
    result = summary(by_case,checks,exceptions,fields,extremes)
    write(CMP/"by-case.csv",by_case)
    write(CMP/"extrema.csv",extremes)
    write(CMP/"by-field.csv",fields)
    write(CMP/"ikss-check.csv",checks)
    write(CMP/"issue-trace.csv",exceptions)
    dump(CMP/"overview.json",result)
    print(result["cases"])


if __name__ == "__main__":
    run()
