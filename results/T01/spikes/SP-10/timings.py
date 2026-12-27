"""复核 N08 的批量工况、全部母线扫描、耗时分解及外推口径。"""
from collections import Counter
import csv
from datetime import datetime
import math
from pathlib import Path
from statistics import fmean, median
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from evidence import CASES, ROOT, dump, read_csv
from neutral import inputs, network, require, suite
from records import read, same, unique, write

OUT = ROOT/"ft/FT-T01-010/output"


def group(rows,cid):
    start, = [x["line"] for x in rows if x["event"]=="plan" and x["case"]["case_id"]==cid]
    stop, = [x["line"] for x in rows if x["event"]=="timing" and x["case_id"]==cid]
    return rows[start-1:stop]


def core(rows):
    return [{k:v for k,v in x.items() if k not in ("at","line","pid","ref")}
            for x in rows if x["event"] in ("lf_bus","lf_branch","island","measurement","sources_lf",
                                              "sc_results","sc_observation","fault","options")]


def execute_times(data, trace, job, tests, scan):
    """逐次对齐求解与调用时序；外层耗时和整毫秒时间戳独立留存。"""
    solves = [x for x in data if x["event"]=="solve"]
    calls = [(i,x) for i,x in enumerate(trace) if x["method"]=="Execute"]
    labels = [cid+"-lf" for cid in tests]+["N08-C01-lf"]+[x["label"] for x in scan]
    require(len(calls)==len(solves)==len(set(labels)) and [x["label"] for x in solves]==labels,
            "批量、基准潮流与扫描的执行范围不同")
    paired = {}
    for s,(i,call) in zip(solves,calls,strict=True):
        kind = "lf" if s["label"].endswith("-lf") else "sc"
        valid = "IsLdfValid" if kind=="lf" else "IsShcValid"
        a,b = int(call["start_unix_ms"]),int(call["end_unix_ms"])
        require(s["pid"]==job["worker"] and s["kind"]==kind and type(s["seconds"]) is float
                and 0<s["seconds"]<=120 and same(s.get("trial"),dict(start_ms=a,end_ms=b))
                and int(call["id"])==i+1 and call["end_source"]=="worker" and 0<=b-a<=120000
                and 0<i<len(trace)-1 and trace[i-1]["method"]=="GetOutputWindow" and trace[i+1]["method"]==valid,
                "求解和逐调用计时不对应："+s["ref"])
        paired[s["label"]] = dict(solve_ref=s["ref"],trace_ref=f"spikes/SP-10/{job['trace']}:{i+2}",
                                  trace_s=(b-a)/1000,elapsed_minus_trace_s=s["seconds"]-(b-a)/1000)

    def total(group):
        return dict(calls=len(group),elapsed_s=math.fsum(s["seconds"] for s in group),
                    trace_s=math.fsum(paired[s["label"]]["trace_s"] for s in group))

    # 基准潮流属于单列的扫描试验，不能计入 30 个工况或 51 个短路点。
    baseline = solves[len(tests)]
    summary = dict(paired=len(paired),batch_lf=total(solves[:len(tests)]),
                   scan_lf=dict(elapsed_s=baseline["seconds"],**paired[baseline["label"]]),
                   scan_sc=total(scan))
    for key,fn in (("min",min),("max",max)):
        label = fn(paired,key=lambda k:paired[k]["elapsed_minus_trace_s"])
        summary[key+"_difference"] = dict(label=label,**paired[label])
    return paired,summary


def audit():
    inputs()
    data = read(10)
    d = network("N08")
    tests = suite("batch-n08")
    expected = unique(read_csv(CASES/"expected/summary-batch-n08.csv"),"case_id")
    times,checkpoints = [],[]
    results = unique((x for x in data if x["event"]=="batch_result"),"case_id")
    require(list(expected)==list(results)==[(cid,) for cid in tests] and len(tests)==30,
            "工况与汇总计划不一致")
    require([x["case"] for x in data if x["event"]=="plan"]==[*tests.values(),suite()["N08-C01"]],
            "耗时批次顺序不符")
    for cid,test in tests.items():
        rows = group(data,cid)
        timing = rows[-1]
        solve, = [x for x in rows if x["event"]=="solve"]
        require(solve["kind"]=="lf" and solve["label"]==cid+"-lf" and
                0<solve["seconds"]<=timing["calculation_and_readout_s"] and
                any(x["event"]=="restored_state" and x["verified"] for x in rows),"潮流或恢复不符")
        u = [x["row"] for x in rows if x["event"]=="lf_bus"]
        b = [x["row"] for x in rows if x["event"]=="lf_branch"]
        require(len(unique(u,"bus"))==51 and all(r["case_id"]==cid for r in u+b)
                and len(unique(b,"element"))==len(d["lines"])+len(d["trafos"])-int(bool(test["outage"])),
                "断面覆盖不符："+cid)
        values = dict(u_min_pu=min(x["u_pu"] for x in u),u_max_pu=max(x["u_pu"] for x in u),
                      loading_max_pct=max(x["loading_pct"] for x in b),loss_mw=sum(x["loss_mw"] for x in b))
        require(all(results[cid,][k]==v and math.isfinite(v) for k,v in values.items())
                and results[cid,]["buses"]==len(u) and results[cid,]["branches"]==len(b),"汇总复算不符")
        ref = expected[cid,]
        require(ref["lf_converged"]=="True","参考不收敛")
        delta = {"delta_"+k:v-float(ref[k]) for k,v in values.items()}
        checkpoints.append(dict(case_id=cid,buses=len(u),branches=len(b),**values,**delta,
                                result_ref=results[cid,]["ref"]))
        times.append(dict(case_id=cid,setup_s=timing["setup_s"],lf_execute_s=solve["seconds"],
                          calculation_and_readout_s=timing["calculation_and_readout_s"],
                          teardown_s=timing["teardown_s"],total_s=timing["total_s"],timing_ref=timing["ref"]))
    bench, = [x for x in data if x["event"]=="benchmark"]
    sample = group(data,"N08-C01")
    other = group(read(7,"big"),"N08-C01")
    require(same(core(sample),core(other)),"扫描与独立核心样本不同")
    scan = [x for x in sample if x["event"]=="solve" and x["kind"]=="sc"]
    require(len(scan)==51 and [x["label"] for x in scan]==["N08-C01|"+b["name"]+"|3ph|iec60909" for b in d["buses"]],
            "扫描范围不完整")
    elapsed = bench["batch_s"]
    loop = sum(x["total_s"] for x in times)
    require(bench["cases"]==len(tests) and bench["faults"]==len(scan) and
            all(math.isfinite(v) and v>0 for k,v in bench.items() if k.endswith("_s")) and
            all(0<x["seconds"]<=120 for x in scan) and
            sum(x["seconds"] for x in sample if x["event"]=="solve")<=sample[-1]["calculation_and_readout_s"] and
            bench["lf_and_scan_s"]>=sample[-1]["total_s"] and
            elapsed>=loop and elapsed/len(tests)==bench["batch_mean_s"] and
            1000*elapsed/len(tests)==bench["estimated_1000_lf_s"] and
            bench["lf_and_scan_s"]*1000==bench["estimated_1000_scans_s"],"估时复算失败")
    job, = [x for x in data if x["event"]=="exit"]
    duration = (datetime.fromisoformat(job["end"])-datetime.fromisoformat(job["start"])).total_seconds()
    require(bench["open_and_audit_s"]+elapsed+bench["lf_and_scan_s"]<=duration,"批量分段耗时超过工作进程")
    require(job["trace"]=="calls-run-1.tsv","批量调用时序文件不同")
    with (Path(__file__).parent/job["trace"]).open(encoding="utf8") as stream:
        trace = list(csv.DictReader(stream,delimiter="\t"))
    require(len(trace)==job["calls"],"逐调用记录缺失")
    paired, execution = execute_times(data,trace,job,tests,scan)
    for t in times:
        t.update(paired[t["case_id"]+"-lf"])
    call_counts = Counter(x["method"] for x in trace)
    total = [x["total_s"] for x in times]
    summary = dict(benchmark_ref=bench["ref"],batch_s=elapsed,loop_total_s=loop,command_context_s=elapsed-loop,
                   first_s=total[0],following_mean_s=fmean(total[1:]),median_s=median(total),
                   min_s=min(total),max_s=max(total),mean_including_commands_s=elapsed/len(tests),
                   **{"mean_"+k:fmean(x[k] for x in times) for k in ("setup_s","calculation_and_readout_s",
                                                                    "lf_execute_s","teardown_s","total_s")},
                   open_and_audit_s=bench["open_and_audit_s"],lf_and_scan_s=bench["lf_and_scan_s"],
                   scan_points=len(scan),core_repeat_exact=True,
                   scan_execute_total_s=sum(x["seconds"] for x in scan),scan_first_execute_s=scan[0]["seconds"],
                   estimated_1000_lf_s=bench["estimated_1000_lf_s"],estimated_1000_lf_h=bench["estimated_1000_lf_s"]/3600,
                   estimated_1000_scans_h=bench["estimated_1000_scans_s"]/3600,
                   sample_worker_s=duration,
                   calls=len(trace),top_methods=call_counts.most_common(8),
                    max_abs_difference_from_batch_summary={k:max(abs(x["delta_"+k]) for x in checkpoints) for k in values},
                    execute_windows=execution)
    write(OUT/"timings.csv",times)
    write(OUT/"batch.csv",checkpoints)
    write(OUT/"scan.csv",[dict(label=x["label"],execute_s=x["seconds"],rc=x["rc"],valid=x["valid"],ref=x["ref"],
                               **{k:v for k,v in paired[x["label"]].items() if k!="solve_ref"})
                          for x in scan])
    dump(OUT/"benchmark.json",summary)
    print(summary)


if __name__=="__main__":
    audit()
