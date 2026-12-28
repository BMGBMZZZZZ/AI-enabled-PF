"""从逐调用记录核对每次求解的用途。同点复测只对照现场原量，不重复计入主表。"""
from bisect import bisect_left
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from consolidate import CLASSES, ENDS, IDS, PF, ROOT, SOURCES, dump, inputs, neutral, read_csv, require, unique, write
from consolidate import FT as FAULTS
import branch_check
from processes import CHANGES, compact, ms, read_trace
from records import logfile, raw, same, validate

FT = ROOT/"ft"
PROBE = (5,"audit-joint")
FULL = (5,"full")
EXTRA = (5,"injection")
ISLANDS = (7,"partition")
BATCH = (10,"")
BASELINES = {"baseline-probe","baseline","tap-restored","load-u2-restored","tight-baseline","tight-restored"}
LABELS = {
    PROBE: {"N04-reference-probe":"N04-C01-lf","N05-reference-probe":"N05-C01-lf"},
    EXTRA: {"independent-lf":"N05-C01-lf"},
    (9,""): {"N01-diagram":"N01-C01-lf","N08-diagram":"N08-C01-lf"},
}
# 只核对求解后的读数。设备盘点、模型参数、运行方式和结果汇总另查，不重复计数。
SAMPLES = {"measurement","island_probe","source_probe","impedance","converter_probe","peak_fields",
           "infeed_angle","machine_limit","tap_results","heat_fields","ground_fields"}
RESULTS = {"lf_bus","lf_branch","sc_results","complete_results","sc_observation","island","prefault",
           "dead_bus","dead_branch","sources_lf","partition","region","bus_probe","contribution",
           "energized","observation","peak_context","converter_lf","ground_read","ground_channel",
           "heat_read","heat_channel"}
READ_TOTALS = ("sample_groups","read_fields","null_fields","energized_checks","region_checks","island_checks")
UNITS = {var:unit for unit,names in {
    "kA":"I Ikss ip Ib Ik Ith", "MVA":"sgn Skss", "MW":"P Ploss Pmax_uc Pmax", "Mvar":"Q",
    "p.u.":"u upref urpref uipref du1ss di1ss du1s di1s imax", "deg":"phiu phii phiupref",
    "Ohm":"R X", "%":"loading",
    "":"RtoX XtoR ngnum pmaxratf nntap Kfactor iShcModel shcDeadband ipat ip_ctrl bustp",
}.items() for var in names.split()}


def batch_equivalents(tests):
    fields = "network switch_overrides load_scale gen_scale reference_source outage".split()
    result = {}
    for key,b in neutral.suite("batch-n08").items():
        same = [cid for cid,r in tests.items() if all(r[k]==b[k] for k in fields)]
        if same:
            cid, = same
            result[key+"-lf"] = cid+"-lf"
    require(len(result)==2,"同输入批量工况数变化")
    return result


def solve_plans(rows,run,tests):
    """按原计划重列求解顺序。SP-04 一个计划含多个工况；缺参拒绝单列，不生成短路调用。"""
    plans = [r for r in rows if r["event"]=="plan"]
    solves = [r for r in rows if r["event"]=="solve"]
    if not plans:
        require(not solves or run in (PROBE,EXTRA,(1,"motor2"),(9,"")) or run[0]==11,
                "求解缺工况计划："+rows[0]["ref"])
        return {}
    requested = {}
    for j,plan in enumerate(plans):
        end = plans[j+1]["line"] if j+1<len(plans) else len(rows)+1
        current = [x for x in solves if plan["line"]<x["line"]<end]
        entries = plan["cases"] if run[0]==4 else [plan["case"]]
        labels,keys = [],[]
        for c in entries:
            cid = c["case_id"]
            require(c==tests.get(cid),"工况计划与输入不符："+plan["ref"])
            d = neutral.network(c["network"].split("_")[0])
            faults = neutral.faults(d,c)
            if run[0]==3 or run==ISLANDS:
                faults = []
            elif run[0]==7 and run[1] in ("ground","angles","details","rating","feeders"):
                ft = "1ph_g" if run[1]=="ground" else "3ph"
                faults = [(b,t) for b,t in faults if t==ft]
            labels.append(cid+"-lf")
            keys.extend([[cid,b,t] if run[0]==4 else [b,t] for b,t in faults])
            if c["expect"].startswith("reject:"):
                denied, = [r for r in rows[plan["line"]:end-1] if r["event"]=="rejected"]
                require(denied["case_id"]==cid and denied["keys"]==keys and same(denied["short_calls"],0)
                        and denied["line"]>current[-1]["line"] and c["expect"]=="reject:"+denied["reason"],
                        "缺参拒绝与原计划不符")
                continue
            suffix = "" if run[0]==4 else "|complete" if run==FULL else "|iec60909"
            labels.extend("|".join((cid,b,t))+suffix for b,t in faults)
        require(plan.get("keys",[])==keys and plan.get("complete",False) is (run==FULL)
                and [r["label"] for r in current]==labels,"原计划与逐点顺序不符："+plan["ref"])
        requested.update({r["line"]:plan["ref"] for r in current})
    require(len(requested)==len(solves),"存在计划外求解")
    return requested


def trace_checks(log, reset, call, ev, pre, post, opts, trace, run):
    """按实际调用次序查一次清零、执行前后有效性检查及消息窗口。索引从 0 开始。"""
    def ref(i):
        return trace+":"+str(i+2)
    marker = "IsLdfValid" if ev.get("kind")=="lf" else "IsShcValid"
    active = ["GetActiveProject","GetActiveStudyCase","GetActiveScenario"]
    current = run[0]>=5 and run not in (PROBE,(5,"audit"))
    active_ref = relevant_ref = ""
    if opts["event"]=="options":
        # 早期入口先复读选项再核对上下文；后期增加在役核查，复读放到清零前。
        options = ["GetAttribute"]*len(opts["current"])+["GetClassName","GetAttribute"]*(1+int(ev["kind"]=="sc"))
        wanted = active+["IsCalcRelevant"]+options if current else options+active
        first = reset-len(wanted)
        tail = reset if current else reset-len(active)
        require(first>=0 and [m for m,_,_ in log[first:reset]]==wanted
                and log[tail-1][2]<=ms(opts["at"])<=log[tail][1],
                "求解前活动上下文或命令复读时序不同："+ref(reset))
        active_ref = ref(first if current else tail)
        if current:
            relevant_ref = ref(first+len(active))
    reads = ["Flush","GetContent","GetContent","GetContent"]
    clear = ["Clear","Flush","GetContent","GetContent"]
    sequence = [m for m,_,_ in log[reset:call]]
    # 早期电机试验在清零后另核对象；后期在 Execute 前再次取得窗口。
    identity = ["GetClassName","GetAttribute"]+4*["GetFullName"] if opts["event"]=="fault" else []
    wanted = ["ResetCalculation",marker]+identity+["GetOutputWindow"]+reads+clear
    clear_at = reset+len(wanted)-len(clear)
    require(sequence==wanted+(["GetOutputWindow"] if current else []) and pre["event"]=="window"
            and pre["label"]==ev["label"]+"-before" and not (pre["warnings"] or pre["errors"])
            and log[clear_at-1][2]<=ms(pre["at"])<=log[clear_at][1],
            "求解前重置、有效性或窗口时序不同："+ref(call))
    out = dict(reset_ref=ref(reset),before_ref=ref(reset+1),before="",window_before_ref=pre["ref"],valid_ref="",
               active_ref=active_ref,relevant_ref=relevant_ref)
    if post is None:
        require(ev["event"]=="interrupted" and log[call+1][0]!=marker, "中断调用的返回记录不符")
        return out,None
    before = opts["valid_before"] if opts["event"]=="fault" else ev["before"]
    require(all(type(v) is int for v in (before,ev["rc"],ev["valid"])) and before==0,
            "求解前后标志或返回码异常："+ref(call))
    failed = (ev["rc"],ev["valid"])!=(0,1)
    require(all((key in ev)==current for key in ("trial","accepted","observation","iterations"))
            and (not current or ev["accepted"] is (not failed) and ev["observation"] is failed
                 and same(ev["trial"],dict(start_ms=log[call][1],end_ms=log[call][2])))
            and (not failed or run==(11,"limit") and ev["label"]=="one-iteration" and (ev["rc"],ev["valid"])==(1,0)),
            "本次求解的计时或接收记录不符："+ref(call))
    start = call+2+int(not current)
    wanted = reads+([] if post["errors"] else clear)
    done = start+len(reads)
    require(log[call+1][0]==marker and (current or log[call+2][0]=="GetOutputWindow")
            and [m for m,_,_ in log[start:start+len(wanted)]]==wanted
            and log[call+1][2]<=ms(ev["at"])<=ms(post["at"])
            and log[done-1][2]<=ms(post["at"])<=log[done][1]
            and (log[done-1][2]<=ms(ev["at"]) if current else ms(ev["at"])<=log[call+2][1]),
            "求解后有效性或窗口时序不同："+ref(call))
    out.update(before=before,valid_ref=ref(call+1))
    return out,start+len(wanted)


def bus_read(log,first,stop,previous,events,i,paths,grid,result):
    """逐母线核对带电判断、分岛取值和分区查询。早期仅带电判断，参考机探针先测量再查分区。"""
    x = events[i]
    event,ref = x["event"],x["ref"]
    name = x["name"] if event=="region" else x["bus"]
    require(paths.get(name)==grid+"\\"+name+".ElmTerm","带电判断的母线与盘点不同："+ref)
    start = next((j for j in range(first,stop) if log[j][0]=="IsEnergized"),stop)
    wanted = ["IsEnergized"]
    result["energized_checks"] += 1
    if event=="island":
        if start+1<stop and log[start+1][0]=="HasAttribute":
            wanted += ["HasAttribute","GetAttributeDescription","GetAttributeUnit"]
        wanted.append("GetAttribute")
        result["island_checks"] += 1
        require(x["key"]=="b:ipat" and x["description"]=="隔离区索引" and x["unit"]==" "
                and type(x["value"]) is int and x["value"]>0,"岛号属性、单位或取值不符："+ref)
    if event in ("island","region"):
        wanted.append("GetRegion")
        result["region_checks"] += 1
        require(same(x["energized"],1) and type(x["region"]) is int and x["region"]>0,
                "分区或带电状态异常："+ref)
    if event=="region":
        require(i>0 and events[i-1]["event"]=="island_probe" and events[i-1]["obj"]==["ElmTerm",name],
                "参考机探针的分区与测量不同："+ref)
    elif event!="dead_bus":
        live = event=="island" or same(x["status"],1)
        require(i+1<len(events) and (live or same(x["status"],0)),"缺少带电状态或后续记录："+ref)
        nxt = events[i+1]
        if live:
            require(nxt["event"]=="measurement" and nxt["obj"]==["ElmTerm",name] and i+2<len(events)
                    and events[i+2]["event"]=="lf_bus" and events[i+2]["row"]["case_id"]==x["case_id"]
                    and events[i+2]["row"]["bus"]==name and same(events[i+2]["row"]["island"],x.get("value","")),
                    "带电母线、测量与结果行不同："+ref)
        else:
            require(nxt["event"]=="dead_bus" and nxt["bus"]==name and nxt["case_id"]==x["case_id"],
                    "失电标记与带电状态不同："+ref)
    end = start+len(wanted)
    require(end<=stop and [m for m,_,_ in log[start:end]]==wanted and previous<=log[start][1]
            and log[end-1][2]<=ms(x["at"])<=log[end][1],"带电判断或分区调用时序不同："+ref)
    return end


def readings(log,first,block,valid,context,opts,pid):
    """查同一次清窗后到下一次操作前的测量。调用表只列方法，不能据此反推属性名。"""
    result = dict(first_sample_ref="",last_sample_ref="",**dict.fromkeys(READ_TOTALS,0))
    events = [x for x in block if x["event"] in SAMPLES or x["event"] in RESULTS]
    if not valid:
        require(not events,"中断或无效求解仍有结果："+opts["ref"])
        return result
    stop = next(j for j in range(first,len(log)) if log[j][0] in CHANGES)
    prior,previous,pos = log[first-1][2],log[first-1][2],first
    grid = context["grid_identity"]["target"]
    if opts["event"]=="fault":
        paths = {"AIPF_M":opts["measurement"],"AIPF_B11":opts["location"]}
    else:
        paths = context["inventory"]["paths"]
    for i,x in enumerate(events):
        stamp = ms(x["at"])
        require(x["pid"]==pid and prior<=stamp<=log[stop][1],"测量或结果超出当次求解区间："+x["ref"])
        prior = stamp
        if (x["event"] in ("island","region","energized") or
                x["event"]=="dead_bus" and (not i or events[i-1]["event"]!="energized")):
            pos = bus_read(log,pos,stop,previous,events,i,paths,grid,result)
            previous = stamp
        if x["event"] not in SAMPLES:
            continue
        cls,name = x["obj"]
        require(paths.get(name)==grid+"\\"+name+"."+cls,"测量对象与电网盘点不同："+x["ref"])
        n = 0
        for key,value in x["fields"].items():
            if value is None:
                result["null_fields"] += 1
                continue
            var = key.split(":")[1] if ":" in key else key
            typ = int if key in ("b:ipat","ip_ctrl","ngnum","nntap","iShcModel","shcDeadband") else (
                  str if key=="bustp" else float)
            require(set(value)=={"description","unit","value"} and value["description"].strip()
                    and value["unit"].strip()==UNITS.get(var) and type(value["value"]) is typ,
                    "当次测量描述、单位或类型不同："+x["ref"])
            n += 1
        # 同一毫秒可有多次调用。按顺序取最早满足区间的读调用，不把一个调用计入两组。
        have = 0
        while have<n and pos<stop and log[pos][2]<=stamp:
            if log[pos][0]=="GetAttribute" and log[pos][1]>=previous:
                have += 1
            pos += 1
        require(have==n>0,"测量区间内取值调用不足："+x["ref"])
        previous = stamp
        result["first_sample_ref"] = result["first_sample_ref"] or x["ref"]
        result["last_sample_ref"] = x["ref"]
        result["sample_groups"] += 1
        result["read_fields"] += n
    require(result["sample_groups"],"有效求解缺现场测量："+opts["ref"])
    for method,key in (("IsEnergized","energized_checks"),("GetRegion","region_checks")):
        require(sum(log[j][0]==method for j in range(first,stop))==result[key],
                "带电判断或分区调用数与原文不同："+opts["ref"])
    return result


def case_id(run, label):
    mapped = LABELS.get(PROBE if run==(5,"audit") else run,{}).get(label,label)
    return "N06-C01" if run[0]==11 else mapped.split("|")[0].removesuffix("-lf")


def locations(rows, run, tests, context, ev, opts):
    """盘点中的命令必须属于同一算例；故障对象必须与该电网同名母线的全路径一致。"""
    grid, verified = context["grid_identity"],context["grid_verified"]
    path = grid["target"]
    require(grid["unique"] is True and same(grid["matches_project_folder_active"],[1,1,1])
            and verified["target"]==path and grid["line"]<verified["line"]<opts["line"],
            "活动电网核对失败："+grid["ref"])
    out = dict(grid_ref=grid["ref"],inventory_ref="",fault_ref="")
    if run==(1,"motor2"):
        require(opts["event"]=="fault" and opts["location"]==path+"\\AIPF_B11.ElmTerm" and
                opts["measurement"]==path+"\\AIPF_M.ElmAsm" and opts["port"]=="bus1", "电机故障点或测量端不符")
        out.update(fault_ref=opts["ref"])
        return out
    label = ev["label"]
    case = tests[case_id(run,label)]
    network = case["network"]
    code = network.split("_")[0]
    project = "AIPF_T01_RT_"+code if run==(8,"recalculate") else "AIPF_"+network
    prefix = "<REDACTED>\\"+project+".IntPrj\\"
    inv = context["inventory"]
    paths = inv["paths"]
    kind = ev["kind"]
    cls,name = opts["command"]
    require(verified["line"]<inv["line"]<opts["line"] and inv["reciprocal"] is True and inv["scenario"] is None and
            inv.get("network","N01_RAD")==network and paths["grid"]==path and path.startswith(prefix)
            and path.endswith("\\AIPF_"+code+"_GRID.ElmNet") and paths["case"].startswith(prefix)
            and paths["case"].endswith(".IntCase") and cls=={"lf":"ComLdf","sc":"ComShc"}[kind]
            and paths[kind]==paths["case"]+"\\"+name+"."+cls, "工程、电网、算例或命令路径不同："+inv["ref"])
    if run[0]>=5:
        active = context["context"]
        require(active["project"]==["IntPrj",project] and active["case_path"]==paths["case"] and active["scenario"] is None and
                active["case"][0]=="IntCase" and paths["case"].endswith("\\"+active["case"][1]+".IntCase"),
                "激活工程或算例与盘点不同："+active["ref"])
    out.update(inventory_ref=inv["ref"])
    if kind=="sc":
        _,bus,ft,*_ = label.split("|")
        token,ident = FAULTS[ft]
        full = label.endswith("|complete")
        fault = rows[opts["line"]-(3 if full else 2)]
        current = opts["current"]
        require(fault["event"]=="fault" and fault["label"]==label and type(fault["fault_id"]) is int
                and fault["fault_id"]==ident and fault["path"]==paths[bus]==path+"\\"+bus+".ElmTerm"
                and current["shcobj"]==["ElmTerm",bus] and current["iopt_shc"]==token
                and type(current["iopt_mde"]) is int and current["iopt_mde"]==(3 if full else 1),
                "故障点全路径、方法或相制不同："+fault["ref"])
        if run[0]>=5:
            group, = [g for g in neutral.islands(neutral.network(code),case) if bus in g["buses"]]
            require(fault["reference"]==group["reference"] and fault["pure"] is group["converter_only"]
                    and fault["no_infeed_expected"] is (case["expect"]=="ok_no_infeed"),
                    "故障岛电源或馈入预期与拓扑不同："+fault["ref"])
        out.update(fault_ref=fault["ref"])
    return out


def attempts(worker,tests):
    """按时序表找 Execute，排除归档与布局。无返回值的一次只列调用位置。"""
    name = worker["exit_ref"].split(":")[0]
    path = ROOT/name
    rows = raw(path)
    run = int(rows[0]["spike"][-2:]),rows[0]["stage"]
    exit_row, = [x for x in rows if x["event"]=="exit"]
    require(path==logfile(*run) and worker["status"]==rows[-1]["event"] and
            worker["terminal_ref"]==rows[-1]["ref"] and worker["exit_ref"]==exit_row["ref"] and
            str(exit_row["worker"])==worker["pid"],"求解批次与进程表不符")
    if worker["status"]=="complete" and run!=(1,"motor2"):
        validate(rows)
    plans = solve_plans(rows,run,tests)
    trace = (path.parent/exit_row["trace"]).relative_to(ROOT).as_posix()
    log = read_trace(path.parent,exit_row)
    calls = [i for i,(method,_,_) in enumerate(log) if method=="Execute"]
    resets = [i for i,(method,_,_) in enumerate(log) if method=="ResetCalculation"]
    events = [x for x in rows if x["event"] in ("solve","archive_execute","layout_execute")]
    counts = Counter()
    if worker["interrupted"]=="1":
        require(run==(5,"audit") and not events and calls==[1187-1] and worker["status"]=="halt",
                "未获得求解返回值的调用不同")
        opt, = [x for x in rows if x["event"]=="options" and x["command"][0]=="ComLdf"]
        events.append(dict(label=opt["label"],kind="lf",event="interrupted",ref="",line=opt["line"]+2,
                           rc="",valid=""))
    state = {r["line"]:r for r in rows if r["event"]=="state" and r["label"].endswith("-applied")}
    require(len(calls)==len(events),"执行次数与原文不符："+name)
    points = []
    cursor,context = 0,{}
    require(len(resets)==sum(x["event"] in ("solve","interrupted") for x in events),
            "清零次数与求解尝试数不符："+name)
    for i,(ev,call) in enumerate(zip(events,calls,strict=True)):
        if ev["event"] in ("archive_execute","layout_execute"):
            continue
        kind = ev.get("kind","sc")
        interrupted = ev["event"]=="interrupted"
        valid = (ev["rc"],ev["valid"])==(0,1)
        counts["interrupted" if interrupted else "valid_"+kind if valid else "invalid"] += 1
        line = ev["line"]
        stop = events[i+1]["line"]-1 if i+1<len(events) else len(rows)
        opts = rows[line-3]
        post = rows[line] if not interrupted else None
        require(opts["event"] in ("fault","options") and opts["label"]==ev["label"] and
                (interrupted or post["event"]=="window" and post["label"]==ev["label"]),
                "求解、选项与窗口错位："+name)
        for item in rows[cursor:line-3]:
            if item["event"] in ("grid_identity","grid_verified","inventory","context"):
                context[item["event"]]=item
        cursor = line
        refs = locations(rows,run,tests,context,ev,opts)
        timing,first = trace_checks(log,resets[len(points)],call,ev,rows[line-2],post,opts,trace,run)
        block = rows[line:stop]
        samples = readings(log,first,block,valid,context,opts,exit_row["worker"])
        prior = state.get(max((ln for ln in state if ln<line),default=0))
        isolated = run[0]==6 and next(x for x in reversed(rows[:line]) if x["event"]=="plan")["run"]=="isolated"
        require((prior["scenario"] if prior else None)==(["IntScenario","AIPF_SP06_BASE"] if isolated else None)
                and (not prior or context["inventory"]["line"]<prior["line"]<opts["line"]),
                "求解时运行方式与计划不同："+opts["ref"])
        row = dict(worker=worker["order"],pid=worker["pid"],status=worker["status"],kind=kind,
                   label=ev["label"],role="",rc=ev["rc"],valid=ev["valid"],solve_ref=ev["ref"],
                   trace_ref=trace+":"+str(call+2),plan_ref=plans.get(line,""),
                   options_ref=opts["ref"],
                   window_ref=post["ref"] if post else "",warnings=post["warnings"] if post else "",
                   baseline="",baseline_ref="",shared_channels="",only_baseline="",only_trial="",
                   repeated_reads="",compared_rows="",state_ref="",baseline_state_ref="",region_changes="",common_exact="",
                   **timing,**refs,**samples)
        if worker["status"]=="halt":
            row["role"]="中断无返回值" if interrupted else "中止批次排除" if valid else "无效解排除"
        else:
            require(valid and ev.get("accepted",True) is True,"完成批次含无效求解")
        points.append(dict(row=row,run=run,state=prior,opts=opts,block=block,events=rows))
    require(sum(p["row"]["sample_groups"] for p in points)==sum(r["event"] in SAMPLES for r in rows),
            "有测量未归属到一次求解："+name)
    for method,key in (("IsEnergized","energized_checks"),("GetRegion","region_checks")):
        require(sum(m==method for m,_,_ in log)==sum(p["row"][key] for p in points),
                "有带电或分区调用未归属到求解："+name)
    require(all(counts[k]==int(worker[k]) for k in ("interrupted","invalid","valid_lf","valid_sc")),
            "有效、失败及中断次数与进程表不同："+name)
    return points


def channels(point):
    observed,again = {},set()
    probe = point["run"]==PROBE
    for r in point["block"]:
        if r["event"] not in (("island_probe","source_probe") if probe else ("measurement",)):
            continue
        for k,v in r["fields"].items():
            key = (*r["obj"],k)
            require(v is not None,"复测必需通道缺失："+r["ref"])
            if key in observed:
                require(key not in again and same(observed[key],v),"重复读取不同："+r["ref"])
                again.add(key)
            observed[key] = v
    return observed,again


def result_label(point,case):
    """导图和调节记录用试验标签，另一次完整法的独立潮流用其原工况号。"""
    label = point["row"]["label"]
    if point["run"]==EXTRA and label=="independent-lf":
        return case["case_id"]
    return label.split("|")[0].removesuffix("-lf")


def outputs(point,d,case):
    """保留对象、端口和结果；工况标签已单独核实。岛号按各次的母线集合复核。"""
    run = point["run"]
    label = point["row"]["label"]
    cid = result_label(point,case)
    results,parts,regions = [],{},{}
    for r in point["block"]:
        e = r["event"]
        if e in ("lf_bus","lf_branch","sc_results","complete_results"):
            v = dict(r["row"])
            require(v.pop("case_id")==cid,"复测结果标签错位："+r["ref"])
            if e=="lf_branch":
                require(r["pf_class"]==CLASSES[v["class"]] and
                        (r.get("ports")==list(ENDS[v["class"]]) if run[0]>=5 else "ports" not in r),
                        "复测支路类型或端口不同")
            if e=="lf_bus":
                ident = v.pop("island")
                require(ident==("" if run[0]<5 else parts[v["bus"]]),"岛号与输出行不同")
            results.append((e,v))
        elif e=="island":
            require(r["case_id"]==cid and r["bus"] not in parts and r["energized"]==1
                    and r["key"]=="b:ipat","复测岛号通道异常")
            parts[r["bus"]],regions[r["bus"]] = r["value"],r["region"]
        elif e=="sources_lf":
            require(r["case_id"]==cid,"复测电源标签不同")
            # N01 的旧版主批没有电源行，补读单独查。
            if case["case_id"] not in IDS:
                results.append((e,r["values"]))
        elif e=="sc_observation":
            require(r["label"]==label,"复测故障标签不同")
            results.append((e,{k:r[k] for k in ("fault","source_ka","no_infeed","sensitivity_usable")}))
        elif e=="island_probe":
            parts[r["obj"][1]] = r["fields"]["b:ipat"]["value"]
        elif e=="region":
            require(r["energized"]==1 and r["name"] not in regions,"探针带电状态或对象不同")
            regions[r["name"]] = r["region"]
    if point["row"]["kind"]=="lf" and run[0]>=5:
        actual = sorted(g["buses"] for g in neutral.islands(d,case) if g["reference"])
        require(branch_check.group(parts)==branch_check.group(regions)==actual,"复测分区与独立拓扑不同："+label)
    return results,parts,regions


def scope(point,d,case,primary,trial):
    """只接受有明确出处的通道差集。返回基准独有、复测独有、同次复读的通道键。"""
    run = point["run"]
    label = point["row"]["label"]
    missing,added,twice = set(),set(),set()
    if run==PROBE:
        missing = {key for key in primary if key[0]=="ElmLne"}
        added = {("ElmTerm",x["name"],"b:ipat") for x in d["buses"]}
        for section,cls in (("sync_gens","ElmSym"),("converters","ElmGenstat")):
            for x in d[section]:
                n = x["name"]
                added.update((cls,n,k) for k in ("bustp","ip_ctrl"))
                ref = n==case["reference_source"]
                require(trial[cls,n,"ip_ctrl"]["value"]==int(ref) and
                        trial[cls,n,"bustp"]["value"]==("SL" if ref else "PV" if cls=="ElmSym" else "PQ"),
                        "参考源探针与工况不同")
    elif run==EXTRA and label.endswith("|complete"):
        fault = label.split("|")[1]
        twice = {("ElmTerm",fault,k) for k in ("m:upref","m:phiupref","m:urpref","m:uipref")}
        added = {("ElmTerm",b["name"],k) for b in d["buses"] for k in
                 ("m:upref","m:phiupref","m:urpref","m:uipref","m:u","m:phiu")}-twice
    elif run==(3,""):
        added = {("ElmAsm",x["name"],k) for x in d["motors"] for k in ("m:P:bus1","m:Q:bus1")}
    elif run==ISLANDS or run[0]==9 and d["id"]=="N01_RAD":
        source, = [r for r in point["block"] if r["event"]=="sources_lf"]
        for x in d["ext_grids"]:
            name = x["name"]
            for key,col in (("m:P:bus1","p_mw"),("m:Q:bus1","q_mvar"),("m:I:bus1","i_ka")):
                k = ("ElmXnet",name,key)
                added.add(k)
                require(trial[k]["value"]==source["values"][name][col] and source["values"][name]["reference"],
                        "补读外网功率与输出不同")
    elif run[0]==11:
        added = {(cls,b["name"],k) for s,cls in (("loads","ElmLod"),("shunts","ElmShnt"))
                 for b in d[s] for k in ("m:P:bus1","m:Q:bus1")}
    return missing,added,twice


def compare(point,base,case):
    row,run = point["row"],point["run"]
    target = base["row"]
    d = neutral.network(case["network"].split("_")[0])
    require(row["kind"]==target["kind"] and row["pid"]!=target["pid"] and
            target["status"]==row["status"]=="complete","跨批比较来源错误")
    opts,ref = point["opts"],base["opts"]
    extra = {"itrlx","ictrlx","iopt_noinit","errlf","allowedBusErrMv","allowedBusErrLv","erreq"} if run[0]==11 else set()
    require(opts["command"]==ref["command"] and opts["current"].keys()==ref["current"].keys()|extra
            and all(same(opts["current"][k],v) for k,v in ref["current"].items()), "复测求解选项不同："+row["solve_ref"])
    checked = base["state"] is not None and run!=PROBE
    if checked:
        a,b = point["state"],base["state"]
        expected = row["label"].removesuffix("-lf") if "-B" in row["label"] else case["case_id"]
        require(a and a["label"]==expected+"-applied" and b["label"]==case["case_id"]+"-applied"
                and a["network"]==b["network"]==d["id"] and same(a["values"],b["values"]),
                "复测运行方式与基准不同："+row["solve_ref"])
        row.update(state_ref=a["ref"],baseline_state_ref=b["ref"])
    x,unused = channels(base)
    y,dup = channels(point)
    missing,added,twice = scope(point,d,case,x,y)
    common = x.keys() & y.keys()
    require(common and x.keys()-common==missing and y.keys()-common==added and not unused and dup==twice,
            "复测通道覆盖不同："+row["solve_ref"])
    require(all(same(x[k],y[k]) for k in common),"复测读数、描述或单位不同："+row["solve_ref"])
    source,parts,regions = outputs(base,d,case)
    results,other,indices = outputs(point,d,case)
    if run==PROBE:
        require(not results and parts==other,"参考机探针分区不同")
    else:
        require(same(source,results) and results and (not parts or parts==other),"复测公共结果不同："+row["solve_ref"])
    changes = [f"{n}:{i}→{indices[n]}" for n,i in sorted(regions.items()) if i!=indices[n]]
    row.update(baseline=target["label"],baseline_ref=target["solve_ref"],shared_channels=len(common),
               only_baseline=len(missing),only_trial=len(added),repeated_reads=len(dup),compared_rows=len(results),
               region_changes=";".join(changes),common_exact=True)


def summarize(rows):
    """同一状态可关联潮流及多次短路，故求解数和互异快照数分列。"""
    return dict(crosschecks=len(rows),lf=sum(r["kind"]=="lf" for r in rows),
                sc=sum(r["kind"]=="sc" for r in rows),
                primary_distinct=len({r["baseline_ref"] for r in rows if r["role"]=="主表同点"}),
                **{k:sum(r[k] for r in rows) for k in ("shared_channels","only_baseline","only_trial",
                                                      "repeated_reads","compared_rows")},
                checked_state=sum(bool(r["state_ref"]) for r in rows),
                trial_states=len({r["state_ref"] for r in rows if r["state_ref"]}),
                common_exact=sum(r["common_exact"] for r in rows))


def command_links(points):
    """从求解台账反查命令复读、每个字段的写入行或初始盘点。完整法另核初始化。"""
    writes = read_csv(FT/"write-ledger.csv")
    history = defaultdict(list)
    for line,w in enumerate(writes,2):
        if w["pf_class"] in ("ComLdf","ComShc"):
            history[w["pid"],w["pf_class"],w["name"],w["attribute"]].append((int(w["source"].split(":")[1]),line))
    require(all(items==sorted(items) for items in history.values()),"命令写入的现场行号倒序")
    sources = unique((dict(r,line=i) for i,r in enumerate(read_csv(FT/"command-sources.csv"),2)),
                     "solve_options_ref kind")
    for p in points:
        r,opts,events = p["row"],p["opts"],p["events"]
        values = opts["current"] if opts["event"]=="options" else opts["options"]
        method = "lf" if r["kind"]=="lf" else {1:"iec60909",3:"complete"}.get(values.get("iopt_mde"))
        require(method and (r["kind"]=="lf" or type(values["iopt_mde"]) is int),"缺求解方法："+opts["ref"])
        r.update(method=method,command_line="",initialization_line="")
        phases = [("solve",opts)]
        if method=="complete":
            phases.append(("initialization",events[opts["line"]-2]))
        for phase,x in phases:
            src = sources.pop((opts["ref"],phase),None)
            expected = "ComLdf" if phase=="initialization" or method=="lf" else "ComShc"
            require(src and src["pid"]==r["pid"] and src["status"]==r["status"] and src["pf_class"]==expected
                    and src["options_ref"]==x["ref"] and src["label"]==x["label"]
                    and (x["event"]=="fault" or x["command"]==[src["pf_class"],src["name"]]),
                    "命令来源与求解不对应："+opts["ref"])
            r["initialization_line" if phase=="initialization" else "command_line"] = src["line"]
            actual = x["current"] if x["event"]=="options" else x["options"]
            changed = json.loads(src["write_lines"])
            keys = src["baseline_keys"].split(";") if src["baseline_keys"] else []
            require(isinstance(changed,dict) and compact(changed)==src["write_lines"] and
                    changed.keys()|set(keys)==actual.keys() and
                    len(actual)==int(src["fields"])==len(changed)+len(keys) and
                    len(changed)==int(src["written_fields"]) and len(keys)==int(src["baseline_fields"]) and
                    bool(keys)==bool(src["baseline_ref"])==bool(src["baseline_event"]),
                    "命令来源的字段范围或计数不同："+x["ref"])
            # 同名命令会随工程切换而改变所属算例。只承认当前盘点后、复读前的最后一次写入。
            start = int(r["inventory_ref"].split(":")[1]) if r["inventory_ref"] else 0
            for key in actual:
                positions = history[r["pid"],src["pf_class"],src["name"],key]
                j = bisect_left(positions,(x["line"],))
                latest = positions[j-1] if j and positions[j-1][0]>start else None
                require(changed.get(key)==(latest[1] if latest else None),
                        "命令选项来源不是本次盘点后的最近写入："+x["ref"]+"."+key)
            for key,line in changed.items():
                require(type(line) is int and 2<=line<=len(writes)+1,"命令来源的写入行越界："+x["ref"])
                w = writes[line-2]
                pos = int(w["source"].split(":")[1])
                require(w["action"]=="SetAttribute" and w["attribute"]==key and not w["exception_line"]
                        and all(w[k]==src[k] for k in ("pid","status","pf_class","name"))
                        and int(w["read_call"])==int(w["call"])+1 and w["readback_json"]==compact(actual[key])
                        and 0<pos<x["line"] and w["source"]==events[pos-1]["ref"] and events[pos-1]["event"]=="write"
                        and events[pos-1]["key"]==key and events[pos-1]["obj"]==[w["pf_class"],w["name"]]
                        and compact(events[pos-1]["requested"])==w["requested_json"]
                        and same(events[pos-1]["readback"],actual[key]),
                        "命令选项无法回溯到同一进程的写后值："+x["ref"]+"."+key)
            if keys:
                pos = int(src["baseline_ref"].split(":")[1])
                require(0<pos<x["line"] and events[pos-1]["ref"]==src["baseline_ref"] and
                        events[pos-1]["event"]==src["baseline_event"] in ("ldf_fields","verified_baseline"),
                        "未改选项的基线定位不同："+x["ref"])
                base = events[pos-1]
                saved = base["options"] if base["event"]=="verified_baseline" else {
                    k:v["value"] for k,v in base["fields"].items() if v is not None}
                require(all(k in saved and same(actual[k],saved[k]) for k in keys),"未改选项与基线值不同："+x["ref"])
    require(not sources,"命令来源有未归属的复读记录")


def measurement_index(points):
    """保留计算方法和完整端口、相别后缀。同一事实在不同方法下可能有不同的现场说明。"""
    facts = unique(read_csv(ROOT/"facts/pf2024-facts-additions.csv"),"pf_class pf_name")
    # 三个 G2 事实用结果列名作标题，以下取现场说明。电源端电流在 IEC 与潮流下同名。
    descriptions = {("lf","ElmTerm","b:ipat"):"隔离区索引",("lf","ElmTr3","m:P:buslv"):"有功功率",
                    ("lf","ElmTr3","m:Q:buslv"):"无功功率",("iec60909","ElmSym","m:I:bus1"):"短路电流",
                    ("iec60909","ElmGenstat","m:I:bus1"):"短路电流"}
    totals = {m:dict(with_samples=0,complete_solves=0,halt_solves=0,sample_groups=0,read_fields=0,
                     result_fields=0,model_fields=0,zero_fields=0,null_fields=0,primary_fields=0,primary_zeros=0)
              for m in ("lf","iec60909","complete")}
    channels,events = {},defaultdict(set)
    by_attribute = defaultdict(dict)
    for line,p in enumerate(points,2):
        r = p["row"]
        if not r["sample_groups"]:
            continue
        method,status = r["method"],r["status"]
        batch = totals[method]
        batch["with_samples"] += 1
        batch[status+"_solves"] += 1
        primary = r["role"]=="主表"
        for x in p["block"]:
            if x["event"] not in SAMPLES:
                continue
            cls,name = x["obj"]
            batch["sample_groups"] += 1
            for key,f in x["fields"].items():
                identity = method,cls,key
                fact = facts.get((cls,key))
                missing = f is None
                require(missing==(fact is None) and not (primary and missing),
                        "测量可见性与增补事实或主表范围不同："+x["ref"]+"."+key)
                if missing:
                    detail = dict(present=False,fact_id="",topic="",value_type="",unit="",description="")
                else:
                    unit = f["unit"].strip()
                    require(f["description"]==descriptions.get(identity,fact["subject"]) and
                            (not unit or unit in fact["note"].split("；")) and fact["topic"] in ("model","result"),
                            "测量说明或单位与计算方法及事实不符："+x["ref"]+"."+key)
                    if method=="iec60909" and key=="m:I:bus1" and cls in ("ElmSym","ElmGenstat"):
                        require(x["event"]=="infeed_angle" and same(f["value"],x["fields"]["m:Ikss:bus1"]["value"]),
                                "IEC 探针电流与同端初始电流不同："+x["ref"])
                    detail = dict(present=True,fact_id=fact["fact_id"],topic=fact["topic"],
                                  value_type=type(f["value"]).__name__,unit=unit,description=f["description"])
                    by_attribute[cls,key][method] = f["description"]
                    batch[fact["topic"]+"_fields"] += 1
                if identity not in channels:
                    channels[identity] = dict(method=method,pf_class=cls,pf_name=key,**detail,
                            events="",complete_count=0,halt_count=0,primary_count=0,zero_count=0,
                            complete_zeros=0,halt_zeros=0,primary_zeros=0,ledger_line="",example_object="",
                            example_ref="",zero_ref="")
                c = channels[identity]
                require(all(c[k]==v for k,v in detail.items()),"同方法测量元数据不同："+x["ref"])
                events[identity].add(x["event"])
                c[status+"_count"] += 1
                c["primary_count"] += int(primary)
                if status=="complete" and not c["example_ref"]:
                    c.update(ledger_line=line,example_object=name,example_ref=x["ref"])
                batch["null_fields" if missing else "read_fields"] += 1
                batch["primary_fields"] += int(primary)
                if not missing and type(f["value"]) in (int,float) and f["value"]==0:
                    c["zero_count"] += 1
                    c[status+"_zeros"] += 1
                    c["primary_zeros"] += int(primary)
                    if status=="complete" and not c["zero_ref"]:
                        c["zero_ref"] = x["ref"]
                    batch["zero_fields"] += 1
                    batch["primary_zeros"] += int(primary)
    table = []
    for key,c in sorted(channels.items()):
        require(c["complete_count"] and c["example_ref"] and bool(c["complete_zeros"])==bool(c["zero_ref"])
                and c["zero_count"]==c["complete_zeros"]+c["halt_zeros"],
                "通道索引缺完成批次原文或零值计数不符："+str(key))
        c["events"] = ";".join(sorted(events[key]))
        table.append(c)
    for method,t in totals.items():
        rows = [p["row"] for p in points if p["row"]["method"]==method]
        require(t["with_samples"]==t["complete_solves"]+t["halt_solves"]==sum(r["valid"]==1 for r in rows)
                and t["read_fields"]==t["result_fields"]+t["model_fields"] and
                all(t[k]==sum(r[k] for r in rows) for k in ("sample_groups","read_fields","null_fields"))
                and t["primary_fields"]==sum(r["read_fields"] for r in rows if r["role"]=="主表"),
                "通道索引与求解台账的测量计数不同："+method)
    summary = dict(keys=len(table),present=sum(r["present"] for r in table),
                   absent=sum(not r["present"] for r in table),distinct_attributes=len({k[1:] for k in channels}),
                   readable_attributes=len(by_attribute),
                   different_descriptions=[dict(pf_class=cls,pf_name=key,descriptions=d)
                      for (cls,key),d in sorted(by_attribute.items()) if len(set(d.values()))>1],
                   methods=totals)
    return table,summary


def main():
    tests = inputs()
    batch = neutral.suite("batch-n08")
    match = batch_equivalents(tests)
    workers = read_csv(FT/"workers.csv")
    requested = {**tests,**batch}
    points = [p for worker in workers for p in attempts(worker,requested)]
    ledger = [p["row"] for p in points]
    unique(ledger,"trace_ref")
    primary,full = {},{}
    for p in points:
        r = p["row"]
        if p["run"] in SOURCES or p["run"]==FULL and r["kind"]=="sc":
            dest = primary if p["run"] in SOURCES else full
            require(r["status"]=="complete" and not r["role"] and r["label"] not in dest,"基准求解重复或来自中止批次")
            dest[r["label"]] = p
            r["role"] = "主表" if dest is primary else "完整法专项"
    options = json.loads((PF/"options.json").read_text(encoding="utf8"))
    require({k:p["row"]["solve_ref"] for k,p in primary.items()}==
            {k:v["solve_ref"] for rows in options.values() for k,v in rows.items()}
            and len(primary)==272 and len(full)==9,"主表求解与选项来源不同")
    more = []
    for p in points:
        r,run = p["row"],p["run"]
        if r["role"]:
            continue
        label = r["label"]
        mapped = LABELS.get(run,{}).get(label,label)
        if run==BATCH and label.removesuffix("-lf") in batch:
            if label not in match:
                r["role"] = "批量其他断面"
                continue
            mapped = match[label]
        if run[0]==11:
            if label not in BASELINES:
                require(label in ("tap","load-u2","tight"),"未识别的调节试验")
                r["role"] = "调节专项"
                continue
            mapped = "N06-C01-lf"
        if run==(1,"motor2"):
            r["role"] = "电机专项"
            continue
        complete = run==EXTRA and r["kind"]=="sc"
        origin = full if complete else primary
        require(mapped in origin,"未登记的同点复测："+r["solve_ref"])
        cid = mapped.split("|")[0].removesuffix("-lf")
        r["role"] = "完整法复测" if complete else "主表同点"
        compare(p,origin[mapped],tests[cid])
        more.append(r)
    audit = json.loads((FT/"audit.json").read_text(encoding="utf8"))
    for status,t in audit["parent"].items():
        require(sum(r["status"]==status for r in ledger)==sum(t.get(k,0) for k in ("lf","sc","invalid","interrupted")),
                "求解汇总与进程审计不符")
    by_file = defaultdict(list)
    for r in more:
        by_file[r["solve_ref"].split(":")[0]].append(r)
    summary = dict(attempts=len(ledger),roles=Counter(r["role"] for r in ledger),**summarize(more),
                   region_changes=[dict(line=i,**{k:r[k] for k in ("label","solve_ref","baseline_ref","region_changes")})
                                   for i,r in enumerate(ledger,2) if r["region_changes"]],
                   plans=len({r["plan_ref"] for r in ledger if r["plan_ref"]}),
                   planned_attempts=sum(bool(r["plan_ref"]) for r in ledger),
                   by_role={role:Counter(r["kind"] for r in ledger if r["role"]==role)
                            for role in sorted({r["role"] for r in ledger})},
                   by_file={name:summarize(rows) for name,rows in by_file.items()},
                   evidence={k:sum(r[k]!="" for r in ledger) for k in
                             ("reset_ref","before_ref","before","window_before_ref","valid_ref","window_ref",
                              "grid_ref","inventory_ref","fault_ref","active_ref","relevant_ref",
                              "first_sample_ref","last_sample_ref")})
    summary["samples"] = {}
    for key,scope in (("complete","status"),("halt","status"),("主表","role")):
        batch = [r for r in ledger if r[scope]==key]
        summary["samples"][key] = dict(with_samples=sum(r["sample_groups"]>0 for r in batch),
                                       **{k:sum(r[k] for r in batch) for k in READ_TOTALS})
    command_links(points)
    channel_rows,summary["channel_index"] = measurement_index(points)
    # 两次早期离网参考源探针只读母线和电源。未读支路的探针不能计入支路覆盖。
    flows = []
    for i,p in enumerate(points,2):
        r = p["row"]
        if r["kind"]!="lf" or r["valid"]!=1:
            continue
        if p["run"]==PROBE:
            require(not any(x["event"]=="lf_branch" or x["event"] in SAMPLES and x["obj"][0] in CLASSES.values()
                            for x in p["block"]), "参考源探针出现未登记的支路量")
            continue
        case = requested[case_id(p["run"],r["label"])]
        flows.append((i,p,case,result_label(p,case)))
    open_rows,loading,summary["branch_checks"] = branch_check.audit(flows)
    write(FT/"open-ports.csv",open_rows)
    write(FT/"branch-loading.csv",loading)
    write(FT/"measurement-channels.csv",channel_rows)
    write(FT/"solve-ledger.csv",ledger)
    dump(FT/"repeats.json",summary)
    print({k:v for k,v in summary.items() if k not in ("by_file","branch_checks")})


if __name__=="__main__":
    main()
