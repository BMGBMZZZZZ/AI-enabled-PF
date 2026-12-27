"""逐进程离线核对包括中止在内的 T01 原文、计时、窗口、回读与清理。只写派生记录。"""
from collections import Counter, defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence import ROOT, CASES, MODEL, diagnostics, digest, dump, lf_bytes, read_csv
from records import matches, raw, require, same, validate, write

FT = ROOT/"ft"
DATA = FT/"FT-T01-007/output"
WORKERS = 51
PARENT_EVENTS = {"run","preflight","workspace","start","pipe_closed","worker_exit","archive_retry",
                 "exit","halt","logs_available","complete","sources"}
CHANGES = {"SetAttribute","SetAttributeModeInternal","Activate","Deactivate","Delete","CreateObject",
           "CreateProject","ResetCalculation","Execute","SaveAsScenario","CommitTransaction","release"}
# 这些批次保持原有的 halt，禁止加入任何基准结果。按批次定位，不能按退出码选取。
HALTS = {
    ("SP-01","fields"): ("归档首次打开失败，已离线补查","SP-01/audit-fields.json"),
    ("SP-01","enums"): ("cosn 不符，停止写入","SP-01/output-motor.txt:20"),
    ("SP-01","motor"): ("M2 参数错误，缺写后值及访问模式恢复回读","SP-01/output-motor2.txt:16-19"),
    ("SP-05","enums"): ("普通次暂态电抗探针报错，缺即时回读","SP-05/output-enums-sat.txt:24-26"),
    ("SP-05","audit"): ("同母线调压冲突，命令恢复未核验","SP-05/output-joint.txt:198-205"),
    ("SP-07","island"): ("调度越限 WARN 无唯一调用归属","SP-07/output-island-checked.txt:1295-1297"),
    ("SP-07","details"): ("补测 WARN 无唯一调用归属，整批排除","SP-07/output-rating.txt:350-352"),
    ("SP-11","limit"): ("限次观察未收敛，拒读结果","SP-11/output-tight.txt:266-302"),
}


def one(rows,event):
    x, = [x for x in rows if x["event"]==event]
    return x


def diagnostic(path,rows):
    """由 exit 重建一条记录，单独核对首轮归档补查。"""
    row = one(rows,"exit")
    d = dict(spike=path.parent.name,source=path.name+":"+str(row["line"]),
             **{k:v for k,v in row.items() if k not in ("ref","line")})
    if (d["spike"],rows[0]["stage"])==("SP-01","fields"):
        a = path.with_name("audit-fields.json")
        b = json.loads(a.read_text(encoding="utf8"))
        require(b["offline"] and b["worker"]==d["worker"] and b["log_sha256_lf"]==digest(path)
                and b["calls"]==d["calls"],"首次归档补证不符")
        d.update(offline_supplement=a.name,**{k:b[k] for k in ("workspace_log","faulthandler_counts","stderr_sha256_lf")})
    return d


def environment(rows,d):
    h = rows[0]
    key = h["spike"],h["stage"]
    complete = rows[-1]["event"]=="complete"
    require(h["event"]=="run" and h["spike"]==d["spike"] and h["model_sha256_lf"]==digest(MODEL)
            and (h["pf_version"],h["python"],h["bits"],h["timeout_s"])==("24.0.2.0","3.12.10",64,120),
            "运行版本或输入不符")
    require(rows[-1]["event"]==("halt" if key in HALTS else "complete"),"批次状态不同："+str(key))
    require(h["workspace"]==("t01-import" if key in [("SP-08","load"),("SP-08","recalculate")] else "t01-pf"),
            "工作库范围不符")
    first = one(rows,"start")
    last = one(rows,"worker_exit")
    require(first["worker"]==d["worker"] and first["label"]==d["label"] and first["stderr"]==d["stderr"]
            and first["calls"]==d["trace"] and last["observed"]==d["end"] and
            all(same(last[k],d[k]) for k in ("exit_code","done","timeout","release_timeout","phase","worker")),
            "进程首尾与归档不符")
    require(type(d["exit_code"]) is int and d["exit_code"] in (0,1) and d["done"] is (d["exit_code"]==0) and
            d["timeout"] is False and d["release_timeout"] is False and
            (d["phase"],d["pipe_error"])==(("release",None) if d["done"] else ("returned","EOFError")) and
            set(d["windows_event"])=={"TimeCreated","ExceptionCode","ModuleName","FaultingOffset"},
            "进程状态或事件字段不同")
    pref = [x for x in rows if x["event"]=="preflight"]
    require(len(pref)==1+int(complete) and pref[0]["line"]<first["line"]
            and (not complete or pref[-1]["line"]>last["line"]) and all(x["elevated"] is False and
            x["integrity"]=="S-1-16-8192" and x["engines"]==[] and same(x["other_python_engines"],0) for x in pref),
            "普通权限、进程占用或次序不符")
    con = one(rows,"connected")
    require(con["pid"]==d["worker"] and con["workspace_matches"] is True and con["installation_matches"] is True and
            con["no_project"] is True and one(rows,"workspace")["identity_verified"] is True and
            one(rows,"interface")["path"]=="<PF_HOME>/Python/3.12/powerfactory.pyd" and
            one(rows,"launch")["arguments"]==[None,None,'/general.workspacedirectory "<WORKSPACE>/workspace/'+h["workspace"]+'"'],
            "连接环境不符")
    require(all(x["pid"] in (h["pid"],d["worker"]) for x in rows),"进程号不符")
    if h["spike"]>="SP-05" or key==("SP-01","verify-fields"):
        src = one(rows,"sources")["sha256_lf"]
        keys = [*CASES.glob("networks/*.json"),*CASES.glob("suites/*.csv")]
        require(all(src[x.relative_to(CASES.parent).as_posix()]==digest(x) for x in keys),"案例摘要不符")
        require(f"results/T01/spikes/{h['spike']}/script.py" in src,"缺现场脚本摘要")
    if complete and key!=("SP-01","motor2"):
        validate(rows)
    return complete


def ms(timestamp):
    value = datetime.fromisoformat(timestamp)
    require(value.tzinfo is not None,"事件时间未记录时区")
    return round(value.timestamp()*1000)


def event_order(rows,d,calls,counts):
    """按两个进程各自的记录顺序检查，跨进程只以启动、退出和共同调用为界。"""
    parent,worker = rows[0]["pid"],d["worker"]
    first,last = one(rows,"start")["line"],one(rows,"worker_exit")["line"]
    lo,hi = ms(d["start"]),ms(d["end"])
    prior = {parent:0,worker:lo}
    require(parent!=worker and first<last,"父子进程身份或次序异常")
    require([x["event"] for x in rows if x["event"] in ("worker_error","pipe_closed","done")]==
            (["done"] if d["done"] else ["worker_error","pipe_closed"]),"工作进程结束事件不符")
    if not d["done"]:
        pipe = one(rows,"pipe_closed")
        require(pipe["worker"]==worker and pipe["exception"]==d["pipe_error"],"进程通信结束记录不符")
    for x in rows:
        stamp = ms(x["at"])
        child = x["event"] not in PARENT_EVENTS
        who = worker if child else parent
        require(type(x["pid"]) is int and x["pid"]==who and prior[who]<=stamp and
                (not child or first<x["line"]<last and stamp<=hi), "事件进程归属或先后次序不符："+x["ref"])
        prior[who] = stamp
        counts["worker_events" if child else "parent_events"] += 1
    methods = [calls[0][0],"GetApplicationExt"]+(["release"] if d["done"] else [])
    stages = [x for x in rows if x["event"] in ("begin","end")]
    require(methods[0] in ("import powerfactory","load_powerfactory_module_from_path") and
            [(x["method"],x["event"]) for x in stages]==[(m,e) for m in methods for e in ("begin","end")],
            "接口加载、连接或释放记录不全")
    for i,name in enumerate(methods):
        start,end = stages[2*i:2*i+2]
        matching = [(a,b) for m,a,b in calls if m==name]
        require(matching==[(ms(start["at"]),ms(end["at"]))] and start["line"]+1==end["line"],
                "进程阶段与逐调用时间不符："+start["ref"])
        counts["lifecycle"] += 1


def recovery(rows,counts,groups):
    """按同对象后进先出核对 saved → 逐项写回及回读 → 整组复读 → restore。"""
    pending = defaultdict(list)
    for i,x in enumerate(rows):
        event = x["event"]
        if event in ("context","inventory"):
            require(not any(pending.values()),"保存组跨越工程或盘点："+x["ref"])
        if event=="saved":
            stack = pending[tuple(x["obj"])]
            groups.append(dict(pid=x["pid"],status=rows[-1]["event"],pf_class=x["obj"][0],name=x["obj"][1],
                               depth=len(stack)+1,fields=len(x["values"]),attributes=";".join(x["values"]),
                               saved_ref=x["ref"],verified=False,first_write_line="",last_write_line="",
                               options_ref="",restore_ref="",later_read_ref=""))
            stack.append((x,groups[-1]))
            counts["saved_groups"] += 1
        if event=="restore" and "verified" in x:
            prev = rows[i-1]
            require(prev["event"]=="options" and prev["label"]=="restored" and x["verified"] is True
                    and prev["command"]==x["obj"],"恢复未核验："+x["ref"])
        if event!="options" or x["label"]!="restored":
            continue
        stack = pending[tuple(x["command"])]
        require(stack and not x["differences"],"恢复缺原值或存在差异："+x["ref"])
        original,group = stack.pop()
        values = original["values"]
        edits = rows[i-len(values):i]
        final = rows[i+1]
        require(values and original["line"]<=i-len(values) and same(values,x["current"])
                and final["event"]=="restore" and final["verified"] is True and final["obj"]==x["command"]
                and all(w["event"]=="write" and w["obj"]==x["command"] and w["key"]==key
                        and w["matches"] is True and same(w["requested"],v) and same(w["readback"],v)
                        for w,(key,v) in zip(edits,values.items(),strict=True)),
                 "恢复写入、回读与整组原值不符："+x["ref"])
        group.update(verified=True,options_ref=x["ref"],restore_ref=final["ref"])
        counts["restored_groups"] += 1
        counts["restored_fields"] += len(values)
    remaining = [x["ref"] for stack in pending.values() for x,_ in stack]
    expected = ["spikes/SP-05/output-audit.txt:200"] if (rows[0]["spike"],rows[0]["stage"])==("SP-05","audit") else []
    require(remaining==expected,"未核验恢复的保存组与历史记录不同")
    counts["unverified_groups"] += len(remaining)


def command_checks(rows,counts,origins):
    """逐命令区分写后值、未改的数值设置和原值。切换工程后不沿用同名命令。"""
    known = defaultdict(dict)
    for i,x in enumerate(rows):
        event = x["event"]
        if event in ("context","inventory"):
            known.clear()
        if event in ("write","saved","ldf_fields","verified_baseline"):
            if event=="verified_baseline":
                obj, = [o for o in known if o[0]=="ComLdf"]
                values = x["options"]
            else:
                obj = tuple(x["obj"])
                if obj[0] not in ("ComLdf","ComShc"):
                    continue
                if event=="write":
                    known[obj][x["key"]] = (x["readback"],x)
                    continue
                values = x["values"] if event=="saved" else {k:v["value"] for k,v in x["fields"].items() if v}
            for key,value in values.items():
                old,_ = known[obj].setdefault(key,(value,x))
                require(same(value,old),"保存值或基线与此前命令值不同："+x["ref"]+"."+key)
            continue
        if event=="fault" and "options" in x:
            obj, = [o for o in known if o[0]=="ComShc"]
            current = x["options"]
        elif event=="options" and x["label"] not in ("restored","after_failed_probe"):
            obj = tuple(x["command"])
            if obj[0] not in ("ComLdf","ComShc"):
                continue
            current = x["current"]
            require(not x["differences"],"命令复读记录有差异："+x["ref"])
        else:
            continue
        init = x["label"].endswith("-initialization")
        counts["initializations" if init else "attempts"] += 1
        following = rows[i+1] if init else x
        require(current and (not init or obj[0]=="ComLdf" and following["event"]=="options" and
                following["command"][0]=="ComShc" and following["label"]+"-initialization"==x["label"] and
                same(following["current"].get("iopt_mde"),3)), "完整法初始化与短路复读不相邻："+x["ref"])
        sources = {}
        for key,value in current.items():
            prior,record = known[obj].get(key,(None,{}))
            source = record.get("event")
            require(source in ("write","ldf_fields","verified_baseline") and same(value,prior)
                    and (source=="write" or rows[0]["spike"]=="SP-11" and obj[0]=="ComLdf")
                    and record["line"]<x["line"] and record["pid"]==x["pid"],
                    "求解选项与写后值或未改动的基线不符："+x["ref"]+"."+key)
            counts["initialization_fields" if init else "written_fields" if source=="write" else "baseline_fields"] += 1
            sources[key] = record
        origins.append((x,obj,following,rows[-1]["event"],sources))


def reopened_command(sources):
    """SP-05 失败进程没有完成恢复。只对照后来首次更改前同一命令的实读值。"""
    folder = ROOT/"spikes/SP-05"
    failed,again = (sources[folder/("output-"+s+".txt")] for s in ("audit","joint"))
    old = one(failed,"saved")
    later = one(again,"options")
    a,b = (one(rows,"context") for rows in (failed,again))
    earlier,latter = (next(x for x in rows if x["event"]=="inventory") for rows in (failed,again))
    require(failed[-1]["event"]=="halt" and again[-1]["event"]=="complete" and a["pid"]!=b["pid"]
            and ms(one(failed,"exit")["end"])<=ms(one(again,"exit")["start"])
            and all(a[k]==b[k] for k in ("project","case_path","scenario"))
            and earlier["paths"]["lf"]==latter["paths"]["lf"]==a["case_path"]+"\\"+old["obj"][1]+".ComLdf"
            and earlier["line"]<old["line"] and latter["line"]<later["line"] and old["obj"]==later["command"]
            and later["label"]=="after_failed_probe" and not later["differences"]
            and not any(x["event"] in ("write","solve") for x in again[:later["line"]-1])
            and same(later["current"],old["values"]), "重开命令与中断前保存值或对象不同")
    return dict(saved=old["ref"],reopened=later["ref"],equal_fields=len(old["values"]),restoration_verified=False)


def read_trace(folder,d):
    f = folder/d["trace"]
    calls = []
    prior = ms(d["start"])
    reader = csv.DictReader(lf_bytes(f).decode().splitlines(),delimiter="\t",strict=True)
    require(reader.fieldnames==["id","method","start_unix_ms","end_unix_ms","end_source"],"时序列名不同："+f.name)
    for i,row in enumerate(reader,1):
        require(len(row)==5 and all(row.values()),"时序列数或内容不符："+f.name)
        a,b = int(row["start_unix_ms"]),int(row["end_unix_ms"])
        require(int(row["id"])==i and row["end_source"]=="worker" and prior<=a<=b and b-a<=120000,"时序异常："+f.name)
        calls.append((row["method"],a,b))
        prior = b
    require(len(calls)==d["calls"] and prior<=ms(d["end"]) and sum(m=="GetApplicationExt" for m,a,b in calls)==1
            and sum(m=="release" for m,a,b in calls)==int(d["done"]),
            "调用计数、应用次数或起止不符")
    if d["done"]:
        require(calls[-1][0]=="release" and ms(d["end"])-calls[-1][1]<=120000,"释放耗时不符")
    return calls


def signals(blob):
    return Counter(x.decode("utf8","replace") for x in re.findall(rb"Windows fatal exception:\s*(?:code )?([^\r\n]+)",blob))


def notices(rows,d,folder,calls,workspace,windows):
    diag = one(rows,"diagnostics")
    file = folder/d["stderr"]
    require(diag["faulthandler"] is True and diag["file"]==d["spike"]+"-"+file.name and
            digest(file)==d["stderr_sha256_lf"] and signals(lf_bytes(file))==d["faulthandler_counts"],
            "标准错误归档不符")
    require(sum(d.get("archive_retries",[]))==sum(x["event"]=="archive_retry" for x in rows),"归档重试不符")
    info = d["workspace_log"]
    stamps = info["timestamps"]
    warn = info["warnings"]
    require(len(stamps)==info["lines"] and stamps==sorted(stamps) and
            [stamps[0],stamps[-1]]==[info["first"],info["last"]] and len(warn)==info["warning_count"]
            and [info["warning_first"],info["warning_last"]]==([warn[0]["at"],warn[-1]["at"]] if warn else [None,None]),
            "库日志数量或时间不符")
    zone = datetime.fromisoformat(d["start"]).tzinfo
    for w in warn:
        # 工作库用现场墙钟；离线机所在时区与现场可以不同。区间一毫秒也不扩展。
        stamp = round(datetime.fromisoformat(w["at"]).replace(tzinfo=zone).timestamp()*1000)
        indices = [[i,m] for i,(m,a,b) in enumerate(calls,1) if a<=stamp<=b]
        require(w["at"] in stamps and indices==w["calls"] and w["category"]!="零序参数被替代","工作库告警归属或零序异常")
        require(rows[-1]["event"]=="halt" or (not w["stop"] and len(indices)==1 and w["level"]=="WARN"),
                "完成批次仍有异常")
        i,method = indices[0] if len(indices)==1 else ("","")
        workspace.append(dict(pid=d["worker"],status=rows[-1]["event"],time=w["at"],level=w["level"],category=w["category"],
                              stop=w["stop"],call_id=i,method=method,source=one(rows,"exit")["ref"],
                              trace_ref=("spikes/"+d["spike"]+"/"+d["trace"]+":"+str(i+1)) if i else ""))
    for x in rows:
        if x["event"]=="window":
            total = x["warnings"]+x["errors"]
            require(all(type(x[k]) is int and x[k]>=0 for k in ("messages","warnings","errors","risks"))
                    and x["messages"]>=total==sum(x["categories"].values())
                    and all(type(v) is int and v>0 for v in x["categories"].values()),
                    "窗口计数、分类或类型不符："+x["ref"])
            require(x["zero_substitution"] is False and not x["risks"],"输出窗口有零序或工作库风险")
            if x["warnings"] or x["errors"]:
                windows.append(dict(pid=d["worker"],status=rows[-1]["event"],label=x["label"],warnings=x["warnings"],
                                    errors=x["errors"],categories=x["categories"],source=x["ref"]))
        if x["event"]=="history_unchanged":
            index = one(rows,"log_index")
            require(same(x["changed"],0) and same(x["count"],index["exclusive_history"]) and index["current_pid"]==d["worker"]
                    and index["shared_and_current_every_call"] is True and index["entire_database_at_exit"] is True,
                    "历史日志改变或检查范围不同")


def timestamps(x,key,call):
    if key not in x:
        return 0
    require(same(x[key],dict(start_ms=call[1],end_ms=call[2])),"调用时间与逐项事件不符："+x["ref"])
    return 1


def check_writes(rows,calls,d,exceptions,samples,operations):
    counts = Counter()
    h = rows[0]
    trace = f"spikes/{h['spike']}/{d['trace']}:"
    original = one(rows,"original_mode")["mode"]
    switches = [i for i,c in enumerate(calls) if c[0]=="SetAttributeModeInternal"]
    require(type(original) is bool and len(switches)==2 and switches[0]>0
            and calls[switches[0]-1][0]=="IsAttributeModeInternal"
            and all(switches[0]<i<switches[1] for i,c in enumerate(calls)
                    if c[0] in ("GetAttribute","SetAttribute")), "数值访问发生在内部模式以外："+trace)
    for event,method,get in [("write","SetAttribute","GetAttribute"),("mode","SetAttributeModeInternal","IsAttributeModeInternal")]:
        positions = [i for i,t in enumerate(calls) if t[0]==method]
        records = [r for r in rows if r["event"]==event]
        counts[method] = len(positions)
        counts[event] = len(records)
        if event=="mode":
            require(records and records[0]["reason"]=="internal" and type(records[0]["requested"]) is int
                    and records[0]["requested"]==1 and records[0]["readback"] is True
                    and all(r["reason"]=="restore" and r["requested"] is original and r["readback"] is original
                            for r in records[1:]),
                    "访问模式切换异常")
        require(len(positions)>=len(records),"存在无对应调用的写入")
        for j,i in enumerate(positions):
            ref = trace+str(i+2)
            operations.append((i+1,method,ref,records[j] if j<len(records) else None))
            if j>=len(records):
                require(i+1==len(calls) or calls[i+1][0]!=get,"丢失已有读操作的原始记录")
                exceptions.append(dict(pid=d["worker"],action=method,call=i+1,field="",issue="无即时回读",
                                       source=one(rows,"worker_error")["ref"],trace_ref=ref))
                continue
            x = records[j]
            require(calls[i+1][0]==get,"写与回读之间有其他调用："+ref)
            cutoff = next((calls[k][1] for k in range(i+2,len(calls)) if calls[k][0] in CHANGES),None)
            stamp = ms(x["at"])
            require(("write" in x)==("read" in x) and x["pid"]==d["worker"] and
                    calls[i+1][2]<=stamp and (cutoff is None or stamp<=cutoff),
                    "回读事件的进程、时间或时序字段不符："+ref)
            if event=="write" and h["spike"]>="SP-05" and (h["spike"],h["stage"])!=("SP-05","enums"):
                require("write" in x,"写入和回读缺逐项时序："+x["ref"])
            if "start_ms" in x or "end_ms" in x:
                require("write" not in x and same([x.get("start_ms"),x.get("end_ms")],calls[i][1:]),
                        "早期写入时序不符："+x["ref"])
                counts["legacy_write_times"] += 1
            counts["timed"] += timestamps(x,"write",calls[i])+timestamps(x,"read",calls[i+1])
            if event=="mode":
                continue
            ok = matches(x["readback"],x["requested"])
            require(x["matches"] is ok and type(x["readback"]) is type(x["requested"]) and
                    x["description"].strip() and isinstance(x["unit"],str),"回读判定与原值不符："+ref)
            if not ok:
                exceptions.append(dict(pid=d["worker"],action=method,call=i+1,field=x["obj"][0]+"."+x["key"],
                                       issue="写入回读不同",source=x["ref"],trace_ref=ref))
                counts["mismatch"]+=1
            if x["ref"] in samples:
                require(ok and rows[-1]["event"]=="complete","抽查样本不合格")
                samples[x["ref"]] = dict(pf_class=x["obj"][0],name=x["obj"][1],attribute=x["key"],unit=x["unit"].strip(),
                                         requested=x["requested"],readback=x["readback"],matches=ok,source=x["ref"],
                                         write_call=i+1,read_call=i+2,trace_ref=ref+"-"+str(i+3))
    if rows[-1]["event"]=="complete":
        require(counts["write"]==counts["SetAttribute"] and counts["mode"]==2 and not counts["mismatch"],
                "完成批次写入或模式回读不完整")
    return counts


def compact(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False)


def write_index(operations,exceptions,samples):
    """逐次列出调用与原始事件。未回读时不从邻近调用、后续进程或脚本推填对象和值。"""
    model = read_csv(DATA/"model-writes.csv")
    built = {r["write_ref"]:(line,r) for line,r in enumerate(model,2)}
    require(len(built)==len(model),"正式建网写入重复")
    sampled = {ref:i for i,ref in enumerate(samples,2)}
    failed = {r["trace_ref"]:(i,r) for i,r in enumerate(exceptions,2)}
    rows,by_ref,metadata = [],{},{}
    for order,pid,status,call,action,trace,x in operations:
        line = len(rows)+2
        entry = dict(worker=order,pid=pid,status=status,action=action,call=call,read_call="",reason="",
                     pf_class="",name="",attribute="",unit="",requested_json="",readback_json="",
                     relative_error="",outcome="",source="",trace_ref=trace,
                     model_line="",sample_line="",exception_line="",restoration_line="")
        rows.append(entry)
        if trace in failed:
            n,error = failed.pop(trace)
            require(status=="halt" and (pid,call,action)==(error["pid"],error["call"],error["action"]) and
                    (x is None)==(error["issue"]=="无即时回读"),"写入例外与调用不符："+trace)
            entry.update(exception_line=n,outcome=error["issue"],source=error["source"])
        if x is None:
            require(entry["exception_line"],"未登记缺失的回读："+trace)
            continue
        require(x["ref"] not in by_ref and x["pid"]==pid,"回读事件重复或归属不同："+trace)
        by_ref[x["ref"]] = line
        a,b = x["requested"],x["readback"]
        entry.update(read_call=call+1,source=x["ref"],requested_json=compact(a),readback_json=compact(b))
        if x["event"]=="mode":
            entry.update(reason=x["reason"],outcome="模式核实")
            continue
        cls,name = x["obj"]
        pair = cls,x["key"]
        desc = x["unit"],x["description"]
        require(metadata.setdefault(pair,desc)==desc,"同类写入属性的单位或说明变化："+x["ref"])
        entry.update(pf_class=cls,name=name,attribute=x["key"],unit=x["unit"].strip())
        if type(a) is float and a:
            entry.update(relative_error=abs(b-a)/abs(a))
        if x["matches"]:
            if same(a,b):
                entry.update(outcome="原值相同")
            else:
                # 原限差仍由 check_writes 核查。另查差额是否恰好等于转为单精度产生的舍入。
                require(type(a) is float and same(struct.unpack(">f",struct.pack(">f",a))[0],b),
                        "限内非同值回读与单精度舍入不同："+x["ref"])
                entry.update(outcome="与单精度舍入相同")
        else:
            require(entry["exception_line"] and entry["source"]==x["ref"],"写读不符未列例外："+trace)
        if x["ref"] in sampled:
            entry.update(sample_line=sampled.pop(x["ref"]))
        if x["ref"] in built:
            n,r = built.pop(x["ref"])
            require(status=="complete" and x["matches"] and
                    [r[k] for k in ("pf_class","object","attribute","unit","requested","readback")]==
                    [entry[k] for k in ("pf_class","name","attribute","unit","requested_json","readback_json")],
                    "正式建网写入表与逐调用记录不同："+x["ref"])
            entry.update(model_line=n)
    require(not (sampled or failed or built) and len({r["trace_ref"] for r in rows})==len(rows),
            "逐次写入有遗漏或重复")
    return rows,by_ref


def link_operations(writes,by_ref,groups,origins,reopened):
    """复读选项和恢复组均指向同一份写入表。未改的基线直接保留原始事件位置。"""
    for line,r in enumerate(groups,2):
        if not r["verified"]:
            require(r["saved_ref"]==reopened["saved"] and r["status"]=="halt","缺少历史中断证据")
            r.update(later_read_ref=reopened["reopened"])
            continue
        file,end = r["options_ref"].split(":")
        lines = [by_ref.get(f"{file}:{n}") for n in range(int(end)-r["fields"],int(end))]
        require(all(lines) and lines==list(range(lines[0],lines[0]+len(lines))),"恢复写入没有连续的调用记录")
        r.update(first_write_line=lines[0],last_write_line=lines[-1])
        for key,index in zip(r["attributes"].split(";"),lines,strict=True):
            w = writes[index-2]
            require(w["outcome"]=="原值相同" and not w["restoration_line"] and w["attribute"]==key and
                    all(w[k]==r[k] for k in ("pid","status","pf_class","name")), "恢复字段与写入记录不符")
            w.update(restoration_line=line)
    result = []
    for x,(cls,name),following,status,sources in origins:
        changed = {k:by_ref[v["ref"]] for k,v in sources.items() if v["event"]=="write"}
        kept = {k:v for k,v in sources.items() if k not in changed}
        for key,line in changed.items():
            w = writes[line-2]
            require((w["pid"],w["pf_class"],w["name"],w["attribute"])==(x["pid"],cls,name,key)
                    and w["status"]==status and w["read_call"] and not w["exception_line"],
                    "命令选项来源与写入记录不符："+x["ref"])
        base = next(iter(kept.values()),{})
        require(all(v is base for v in kept.values()),"同次未改选项来自不同基线")
        result.append(dict(pid=x["pid"],status=status,kind="solve" if following is x else "initialization",
                           label=x["label"],pf_class=cls,name=name,options_ref=x["ref"],
                           solve_options_ref=following["ref"],fields=len(sources),written_fields=len(changed),
                           baseline_fields=len(kept),write_lines=compact(changed),baseline_keys=";".join(kept),
                           baseline_event=base.get("event",""),baseline_ref=base.get("ref","")))
    return result


def write_summary(writes):
    result = {}
    for status in ("complete","halt"):
        batch = [r for r in writes if r["status"]==status]
        matched = [r for r in batch if r["relative_error"]!="" and not r["exception_line"]]
        largest = max(matched,key=lambda r:r["relative_error"])
        result[status] = dict(actions=len(batch),outcomes=Counter(r["outcome"] for r in batch),
                              model_fields=sum(bool(r["model_line"]) for r in batch),
                              restored_fields=sum(bool(r["restoration_line"]) for r in batch),
                              matched_nonzero_floats=len(matched),max_relative_error=largest["relative_error"],
                              max_error_ref=largest["source"])
    return result


def check_solves(rows,calls,counts):
    events = iter(x for x in rows if x["event"] in ("solve","archive_execute","layout_execute","export_graphic"))
    for i,(method,a,b) in enumerate(calls):
        if method not in ("Execute","ExportGraphicTab"):
            continue
        x = next(events,None)
        if x is None:
            # 首次双机控制冲突：日志门禁触发，现场没有记录 rc/valid，不能补成已知返回码。
            require(rows[-1]["event"]=="halt" and one(rows,"quarantine")["name"]=="AIPF_N04_ISL_SG"
                    and i+1==1187 and not any(r["event"]=="measurement" for r in rows),"执行缺记录")
            counts["interrupted"] += 1
            continue
        counts["timed"] += timestamps(x,"trial",calls[i])
        require((method=="ExportGraphicTab")==(x["event"]=="export_graphic"),"执行类型不符")
        if x["event"]!="solve":
            require(same(x["rc"],0),"辅助命令执行异常")
            counts[x["event"]]+=1
            continue
        kind = x.get("kind","sc")
        require(calls[i+1][0]=={"lf":"IsLdfValid","sc":"IsShcValid"}[kind],"本次求解后未立即核对有效性")
        j = x["line"]-1
        pre,begin,end = rows[j-2],rows[j-1],rows[j+1]
        require(pre["label"]==x["label"]==end["label"] and begin["label"]==x["label"]+"-before"
                and begin["event"]==end["event"]=="window","窗口次序异常")
        before = pre["valid_before"] if pre["event"]=="fault" else x["before"]
        require(type(before) is int and before==0,"求解前旧结果仍有效")
        require(type(x["rc"]) is type(x["valid"]) is int,"求解返回码或有效标志类型不符")
        if x["rc"] or x["valid"]!=1:
            require(x["observation"] is True and x["accepted"] is False and x["label"]=="one-iteration"
                    and (x["rc"],x["valid"])==(1,0)
                    and not any(r["event"]=="measurement" for r in rows[j:]),"无效解读数")
            counts["invalid"]+=1
        else:
            require(x.get("accepted",True) is True and x.get("observation",False) is False
                    and not (end["errors"] or end["categories"].get("未收敛")),"未准入")
            counts[kind]+=1
    require(next(events,None) is None,"求解事件多于调用")


def assets(rows,projects):
    db = rows[0]["workspace"]
    for x in rows:
        event = x["event"]
        if event=="object" and x["readback"][0]=="IntPrj":
            name = x["readback"][1]
            require(x["readback"]==x["requested"] and name.startswith("AIPF_"),"工程名不符")
            projects.setdefault((db,name),dict(workspace=db,project=name,source="新建",first_ref=x["ref"]))
        elif event=="write" and x["obj"][0]=="IntPrj":
            name = x["readback"]
            require(name.startswith("AIPF_T01_RT_") and x["key"]=="loc_name" and x["matches"],"导入改名不符")
            projects[db,name] = dict(workspace=db,project=name,source="导入改名",first_ref=x["ref"])
        elif event=="deactivated":
            require(same(x["rc"],0) and x["idle"] is True,"未停用")
            projects[db,x["project"]]["deactivated_ref"]=x["ref"]
        elif event in ("delete","retained"):
            p = projects[db,x["name"]]
            if event=="delete":
                require(x["absent"] is True and same(x["rc"],0),"删除后仍存在")
                p.update(outcome="专用库回收站",reason="临时试验结束",action_ref=x["ref"],deactivated_ref="")
            else:
                p.update(outcome="停用保留",reason=x["reason"],action_ref=x["ref"])
        elif event=="removed_type":
            require(same(x["rc"],0) and x["absent"] is True,"临时类型未清理")


def main():
    sources = {p:raw(p) for p in (ROOT/"spikes").glob("SP-*/output*.txt")}
    logs = sorted(((diagnostic(p,r),p,r) for p,r in sources.items()),key=lambda x:x[0]["start"])
    require(same([d for d,p,r in logs],json.loads((ROOT/"diagnostics.json").read_text(encoding="utf8"))),"进程诊断与原文不同")
    require(len(logs)==len({d["worker"] for d,p,r in logs})==WORKERS,"进程遗漏或重复")
    for pattern,k in (("calls-*.tsv","trace"),("stderr-*.txt","stderr")):
        require(set((ROOT/"spikes").glob("SP-*/"+pattern))=={p.parent/d[k] for d,p,r in logs},"诊断文件不完整")
    totals = defaultdict(Counter)
    commands = defaultdict(Counter)
    projects = {}
    errors,workspace,windows,exceptions,workers = [],[],[],[],[]
    operations,groups,origins = [],[],[]
    # 保留首轮抽查的顺序，再覆盖离网、恢复、三绕组、异库导入及观察试验。
    selected = [
        (1,"",[60,63,66,77,78,79,129,130]), (3,"",[23]), (4,"",[199,201,207,208]),
        (5,"build",[88,92,214]), (5,"full",[234,235]), (6,"",[450,451]),
        (7,"build-station",range(279,285)), (7,"build-island",[141,143,144]), (7,"build-motor",[68,69]),
        (8,"load",[35]), (9,"",[343]), (10,"",[1487]), (11,"",[402]), (11,"tight",[304]),
    ]
    samples = {f"spikes/SP-{n:02}/output{('-'+stage) if stage else ''}.txt:{i}":None
               for n,stage,lines in selected for i in lines}
    parts,indices = defaultdict(bytearray),defaultdict(list)
    end = 0
    for order,(d,path,rows) in enumerate(logs,1):
        h,tail = rows[0],rows[-1]
        sp = h["spike"]
        require(end<=ms(d["start"]),"工作进程未串行")
        end = ms(d["end"])
        complete = environment(rows,d)
        calls = read_trace(path.parent,d)
        notices(rows,d,path.parent,calls,workspace,windows)
        actions = []
        counts = check_writes(rows,calls,d,exceptions,samples,actions)
        operations.extend((order,d["worker"],tail["event"],*a) for a in sorted(actions))
        event_order(rows,d,calls,counts)
        recovery(rows,counts,groups)
        check_solves(rows,calls,counts)
        opts = Counter()
        command_checks(rows,opts,origins)
        require(opts["attempts"]==sum(counts[k] for k in ("lf","sc","invalid","interrupted")),
                "求解尝试与命令复读数不符："+h["ref"])
        commands[tail["event"]].update(opts)
        assets(rows,projects)
        cleanup = [{k:v for k,v in x.items() if k not in ("ref","line")} for x in rows
                   if x["event"] in ("delete","deactivated","mode","restore","retained")]
        require(same(cleanup,d["cleanup"]),"退出清单与现场不符")
        if not complete:
            reason,follow = HALTS[sp,h["stage"]]
            errors.append(dict(spike=sp,label=d["label"],pid=d["worker"],exit_code=d["exit_code"],
                               reason=reason,halt_ref=tail["ref"],follow_up="spikes/"+follow))
        t = totals[tail["event"]]
        t.update(counts)
        t.update(workers=1,calls=len(calls),windows=sum(x["event"]=="window" for x in rows),
                 preflight=sum(x["event"]=="preflight" for x in rows),release=int(d["phase"]=="release"),
                 history=sum(x["event"]=="history_unchanged" for x in rows))
        start = indices[sp][-1]["last_line"]+1 if indices[sp] else 1
        parts[sp].extend(lf_bytes(path))
        indices[sp].append(dict(order=order,pid=d["worker"],workspace=h["workspace"],revision=h["revision"],
                    command=h["command"].strip(),first_line=start,last_line=start+len(rows)-1,status=tail["event"],
                    exit_code=d["exit_code"],source=path.relative_to(ROOT).as_posix(),sha256_lf=digest(path),
                    calls=d["trace"],calls_sha256_lf=digest(path.parent/d["trace"]),stderr=d["stderr"],
                    stderr_sha256_lf=d["stderr_sha256_lf"]))
        launch, = [b-a for method,a,b in calls if method=="GetApplicationExt"]
        workers.append(dict(order=order,spike=sp,label=d["label"],pid=d["worker"],worker_exit=d["exit_code"],
                status=tail["event"],workspace=h["workspace"],pf=h["pf_version"],python=h["python"],bits=h["bits"],
                start=d["start"],end=d["end"],launch_ms=launch,release_to_exit_ms=end-calls[-1][1] if d["done"] else "",
                calls=len(calls),writes=counts["SetAttribute"],readbacks=counts["write"],different=counts["mismatch"],
                mode_readbacks=counts["mode"],valid_lf=counts["lf"],valid_sc=counts["sc"],invalid=counts["invalid"],
                interrupted=counts["interrupted"],exit_ref=one(rows,"exit")["ref"],terminal_ref=tail["ref"]))
    require(len(errors)==len(HALTS) and len(exceptions)==6 and len(samples)==36 and all(samples.values()),
            "诊断缺口或抽查集变化")
    reopened = reopened_command(sources)
    require(len(projects)==27 and sum(x["outcome"]=="停用保留" for x in projects.values())==14,"工程清单不全")
    require(all(x["deactivated_ref"] for x in projects.values() if x["outcome"]=="停用保留"),"缺停用证据")
    require(not ({r["source"].split(":")[0] for r in exceptions} &
                 {r["result_ref"].split(":")[0] for r in read_csv(DATA/"provenance.csv")}),"历史失败混入主表")
    accepted = {path.relative_to(ROOT).as_posix() for _,path,rows in logs if rows[-1]["event"]=="complete"}
    require(all(r[field].split(":")[0] in accepted for r in read_csv(DATA/"provenance.csv")
                 for field in ("result_ref","island_ref") if r[field]),"未完成批次混入主表或岛号补证")
    writes,by_ref = write_index(operations,exceptions,samples)
    options = link_operations(writes,by_ref,groups,origins,reopened)
    write_stats = write_summary(writes)
    for status,t in totals.items():
        require(write_stats[status]["actions"]==t["SetAttribute"]+t["SetAttributeModeInternal"] and
                write_stats[status]["restored_fields"]==t["restored_fields"] and
                len([r for r in groups if r["status"]==status])==t["saved_groups"],
                "写入或恢复记录与逐批统计不符")
        c = commands[status]
        for phase,count in (("solve","attempts"),("initialization","initializations")):
            subset = [r for r in options if r["status"]==status and r["kind"]==phase]
            require(len(subset)==c.get(count,0) and all(r["fields"]==r["written_fields"]+r["baseline_fields"] for r in subset)
                    and sum(r["written_fields"] for r in subset)==c.get("written_fields" if phase=="solve" else "initialization_fields",0)
                    and sum(r["baseline_fields"] for r in subset)==(c.get("baseline_fields",0) if phase=="solve" else 0),
                    "命令来源与逐批统计不符")
    for sp,body in parts.items():
        folder = FT/("FT-T01-"+sp[-2:].zfill(3))
        target = folder/"log.txt"
        if target.exists():
            require(lf_bytes(target)==body,"已有 FT 日志与现场原文不同："+sp)
        else:
            with target.open("xb") as f:
                f.write(body)
        write(folder/"input/runs.csv",indices[sp])
    diagnostics()
    for name,rows in (("workers",workers),("halts",errors),("workspace-warnings",workspace),("windows",windows),
                       ("write-ledger",writes),("restorations",groups),("command-sources",options),
                       ("projects",list(projects.values())),("write-exceptions",exceptions),("write-sample",list(samples.values()))):
        write(FT/(name+".csv"),rows)
    evidence = {k:{name:v.pop(name,0) for name in ("parent_events","worker_events","lifecycle","saved_groups",
                                                   "restored_groups","restored_fields","unverified_groups","legacy_write_times")}
                for k,v in totals.items()}
    totals = {k:dict(v) for k,v in totals.items()}
    summary = dict(worker_exit=Counter(d["exit_code"] for d,p,r in logs),parent=totals,
               workspace=Counter(w["workspace"] for w in workers),projects=Counter(x["outcome"] for x in projects.values()),
               calls=sum(w["calls"] for w in workers),largest_call_ms=max(int(x["max_ms"]) for x in read_csv(FT/"processes.csv")),
               launch_ms=[f(w["launch_ms"] for w in workers) for f in (min,max)],
               max_release_to_exit_ms=max(w["release_to_exit_ms"] for w in workers if w["release_to_exit_ms"]!=""),
               trace_timestamps_compared=sum(x["timed"] for x in totals.values()),
               historical_halts_after_worker_success=sum(x["exit_code"]==0 for x in errors),
               archive_retries=sum(sum(d.get("archive_retries",[])) for d,p,r in logs),
               archive_supplements=sum("offline_supplement" in d for d,p,r in logs),
               notices=dict(sum((Counter(d["faulthandler_counts"]) for d,p,r in logs),Counter())),
               start_crash=sum(d["phase"]=="starting" and d["exit_code"]==0xC0000409 for d,p,r in logs),
               release_timeout=sum(d["release_timeout"] for d,p,r in logs),
               call_timeout=sum(d["timeout"] and not d["release_timeout"] for d,p,r in logs),
               zero_substitution=sum(x["zero_substitution"] for rows in sources.values() for x in rows if x["event"]=="window"),
               workspace_entries=Counter(x["status"]+"_"+x["level"] for x in workspace),
               workspace_unassigned=sum(not x["call_id"] for x in workspace),
                window_entries={k:sum(x[k] for x in windows) for k in ("warnings","errors")},sample=len(samples),
                 event_and_restore_checks=evidence,command_checks=commands,reopened_command=reopened,
                 write_index=write_stats)
    dump(FT/"audit.json",summary)
    print(summary)


if __name__=="__main__":
    main()
