"""逐进程离线核对包括中止在内的 T01 原文、计时、窗口、回读与清理。只写派生记录。"""
from collections import Counter, defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence import ROOT, CASES, MODEL, diagnostics, digest, dump, lf_bytes, read_csv
from records import matches, raw, require, validate, write

FT = ROOT/"ft"
DATA = FT/"FT-T01-007/output"
WORKERS = 51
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
            all(last[k]==d[k] for k in ("exit_code","done","timeout","release_timeout","phase","worker")),
            "进程首尾与归档不符")
    require(d["exit_code"] in (0,1) and d["done"]==(d["exit_code"]==0) and
            not d["timeout"] and not d["release_timeout"] and
            set(d["windows_event"])=={"TimeCreated","ExceptionCode","ModuleName","FaultingOffset"},
            "进程状态或事件字段不同")
    pref = [x for x in rows if x["event"]=="preflight"]
    require(len(pref)==1+int(complete) and pref[0]["line"]<first["line"]
            and (not complete or pref[-1]["line"]>last["line"]) and all(not x["elevated"] and
            x["integrity"]=="S-1-16-8192" and not x["engines"] and not x["other_python_engines"] for x in pref),
            "普通权限、进程占用或次序不符")
    con = one(rows,"connected")
    require(con["pid"]==d["worker"] and con["workspace_matches"] and con["installation_matches"] and
            con["no_project"] and one(rows,"workspace")["identity_verified"] and
            one(rows,"interface")["path"]=="<PF_HOME>/Python/3.12/powerfactory.pyd" and
            one(rows,"launch")["arguments"]==[None,None,'/general.workspacedirectory "<WORKSPACE>/workspace/'+h["workspace"]+'"'],
            "连接环境不符")
    require(all(x["pid"] in (h["pid"],d["worker"]) for x in rows),"进程号不符")
    cleanup = [{k:v for k,v in x.items() if k not in ("ref","line")} for x in rows
               if x["event"] in ("delete","deactivated","mode","restore","retained")]
    require(cleanup==d["cleanup"],"退出清单与现场不符")
    if h["spike"]>="SP-05" or key==("SP-01","verify-fields"):
        src = one(rows,"sources")["sha256_lf"]
        keys = [*CASES.glob("networks/*.json"),*CASES.glob("suites/*.csv")]
        require(all(src[x.relative_to(CASES.parent).as_posix()]==digest(x) for x in keys),"案例摘要不符")
        require(f"results/T01/spikes/{h['spike']}/script.py" in src,"缺现场脚本摘要")
    if complete and key!=("SP-01","motor2"):
        validate(rows)
    return complete


def ms(timestamp):
    return round(datetime.fromisoformat(timestamp).timestamp()*1000)


def read_trace(folder,d):
    f = folder/d["trace"]
    calls = []
    prior = ms(d["start"])
    for i,row in enumerate(csv.DictReader(lf_bytes(f).decode().splitlines(),delimiter="\t"),1):
        a,b = int(row["start_unix_ms"]),int(row["end_unix_ms"])
        require(int(row["id"])==i and row["end_source"]=="worker" and prior<=a<=b and b-a<=120000,"时序异常："+f.name)
        calls.append((row["method"],a,b))
        prior = b
    require(len(calls)==d["calls"] and prior<=ms(d["end"]) and sum(m=="GetApplicationExt" for m,a,b in calls)==1,
            "调用计数、应用次数或起止不符")
    if d["done"]:
        require(calls[-1][0]=="release" and ms(d["end"])-calls[-1][1]<=120000,"释放耗时不符")
    return calls


def signals(blob):
    return Counter(x.decode("utf8","replace") for x in re.findall(rb"Windows fatal exception:\s*(?:code )?([^\r\n]+)",blob))


def notices(rows,d,folder,calls,workspace,windows):
    diag = one(rows,"diagnostics")
    file = folder/d["stderr"]
    require(diag["faulthandler"] and diag["file"]==d["spike"]+"-"+file.name and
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
            require(not x["zero_substitution"] and not x["risks"],"输出窗口有零序或工作库风险")
            if x["warnings"] or x["errors"]:
                windows.append(dict(pid=d["worker"],status=rows[-1]["event"],label=x["label"],warnings=x["warnings"],
                                    errors=x["errors"],categories=x["categories"],source=x["ref"]))
        if x["event"]=="history_unchanged":
            require(not x["changed"] and x["count"]==one(rows,"log_index")["exclusive_history"],"历史日志改变")


def timestamps(x,key,call):
    if key not in x:
        return 0
    require(x[key]==dict(start_ms=call[1],end_ms=call[2]),"调用时间与逐项事件不符："+x["ref"])
    return 1


def check_writes(rows,calls,d,exceptions,samples):
    counts = Counter()
    h = rows[0]
    trace = f"spikes/{h['spike']}/{d['trace']}:"
    original = one(rows,"original_mode")["mode"]
    for event,method,get in [("write","SetAttribute","GetAttribute"),("mode","SetAttributeModeInternal","IsAttributeModeInternal")]:
        positions = [i for i,t in enumerate(calls) if t[0]==method]
        records = [r for r in rows if r["event"]==event]
        counts[method] = len(positions)
        counts[event] = len(records)
        if event=="mode":
            require(len(positions)==2 and [(x["requested"],x["readback"]) for x in records]==[(1,1),(original,original)][:len(records)],
                    "访问模式切换异常")
        require(len(positions)>=len(records),"存在无对应调用的写入")
        for j,i in enumerate(positions):
            ref = trace+str(i+2)
            if j>=len(records):
                require(i+1==len(calls) or calls[i+1][0]!=get,"丢失已有读操作的原始记录")
                exceptions.append(dict(pid=d["worker"],action=method,call=i+1,field="",issue="无即时回读",
                                       source=one(rows,"worker_error")["ref"],trace_ref=ref))
                continue
            x = records[j]
            require(calls[i+1][0]==get,"写与回读之间有其他调用："+ref)
            counts["timed"] += timestamps(x,"write",calls[i])+timestamps(x,"read",calls[i+1])
            if event=="mode":
                continue
            ok = matches(x["readback"],x["requested"])
            require(x["matches"]==ok,"回读判定与原值不符："+ref)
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
            require(x["rc"]==0,"辅助命令执行异常")
            counts[x["event"]]+=1
            continue
        kind = x.get("kind","sc")
        require(calls[i+1][0]=={"lf":"IsLdfValid","sc":"IsShcValid"}[kind],"本次求解后未立即核对有效性")
        j = x["line"]-1
        pre,begin,end = rows[j-2],rows[j-1],rows[j+1]
        require(pre["label"]==x["label"]==end["label"] and begin["label"]==x["label"]+"-before"
                and begin["event"]==end["event"]=="window","窗口次序异常")
        before = pre["valid_before"] if pre["event"]=="fault" else x["before"]
        require(before==0,"求解前旧结果仍有效")
        if x["rc"] or x["valid"]!=1:
            require(x["observation"] and not x["accepted"] and x["label"]=="one-iteration"
                    and not any(r["event"]=="measurement" for r in rows[j:]),"无效解读数")
            counts["invalid"]+=1
        else:
            require(x.get("accepted",True) and not end["errors"],"未准入")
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
            require(x["rc"]==0 and x["idle"],"未停用")
            projects[db,x["project"]]["deactivated_ref"]=x["ref"]
        elif event in ("delete","retained"):
            p = projects[db,x["name"]]
            if event=="delete":
                require(x["absent"] and x["rc"]==0,"删除后仍存在")
                p.update(outcome="专用库回收站",reason="临时试验结束",action_ref=x["ref"],deactivated_ref="")
            else:
                p.update(outcome="停用保留",reason=x["reason"],action_ref=x["ref"])
        elif event=="removed_type":
            require(x["rc"]==0 and x["absent"],"临时类型未清理")


def main():
    sources = {p:raw(p) for p in (ROOT/"spikes").glob("SP-*/output*.txt")}
    logs = sorted(((diagnostic(p,r),p,r) for p,r in sources.items()),key=lambda x:x[0]["start"])
    require([d for d,p,r in logs]==json.loads((ROOT/"diagnostics.json").read_text(encoding="utf8")),"进程诊断与原文不同")
    require(len(logs)==len({d["worker"] for d,p,r in logs})==WORKERS,"进程遗漏或重复")
    for pattern,k in (("calls-*.tsv","trace"),("stderr-*.txt","stderr")):
        require(set((ROOT/"spikes").glob("SP-*/"+pattern))=={p.parent/d[k] for d,p,r in logs},"诊断文件不完整")
    totals = defaultdict(Counter)
    projects = {}
    errors,workspace,windows,exceptions,workers = [],[],[],[],[]
    samples = {f"spikes/SP-{n:02}/output.txt:{i}":None for n,lines in
               [(1,[60,63,66,77,78,79,129,130]),(3,[23]),(4,[199,201,207,208])] for i in lines}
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
        counts = check_writes(rows,calls,d,exceptions,samples)
        check_solves(rows,calls,counts)
        assets(rows,projects)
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
    require(len(errors)==len(HALTS) and len(exceptions)==6 and all(samples.values()),"诊断缺口或抽查集变化")
    require(len(projects)==27 and sum(x["outcome"]=="停用保留" for x in projects.values())==14,"工程清单不全")
    require(all(x["deactivated_ref"] for x in projects.values() if x["outcome"]=="停用保留"),"缺停用证据")
    require(not ({r["source"].split(":")[0] for r in exceptions} &
                 {r["result_ref"].split(":")[0] for r in read_csv(DATA/"provenance.csv")}),"历史失败混入主表")
    require(not ({r["halt_ref"].split(":")[0] for r in errors} &
                 {r["result_ref"].split(":")[0] for r in read_csv(DATA/"provenance.csv")}),"拒收批次混入主表")
    for sp,body in parts.items():
        folder = FT/("FT-T01-"+sp[-2:].zfill(3))
        target = folder/"log.txt"
        if target.exists():
            if sp=="SP-07" and lf_bytes(target)!=body:
                # 旧拼接件须与前 17 批逐字节相同。只追加本次独立补测，不改历史内容。
                extra = lf_bytes(ROOT/"spikes/SP-07/output-ground.txt")
                require(len(indices[sp])==18 and indices[sp][-1]["source"]=="spikes/SP-07/output-ground.txt"
                        and lf_bytes(target)+extra==body,"SP-07 前序记录不全或已发生变化")
                with target.open("ab") as f:
                    f.write(extra)
            require(lf_bytes(target)==body,"已有 FT 日志与现场原文不同："+sp)
        else:
            with target.open("xb") as f:
                f.write(body)
        write(folder/"input/runs.csv",indices[sp])
    diagnostics()
    for name,rows in (("workers",workers),("halts",errors),("workspace-warnings",workspace),("windows",windows),
                      ("projects",list(projects.values())),("write-exceptions",exceptions),("write-sample",list(samples.values()))):
        write(FT/(name+".csv"),rows)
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
               window_entries={k:sum(x[k] for x in windows) for k in ("warnings","errors")},sample=len(samples))
    dump(FT/"audit.json",summary)
    print(summary)


if __name__=="__main__":
    main()
