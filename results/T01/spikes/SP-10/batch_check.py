"""N08 批量断面复算。固定输入独立求解、代入实测电压和由实测功率偏差作一步估计分开。"""
import cmath
from collections import Counter
import math
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"SP-07"))
from consolidate import (CASES, ROOT, breakdown, collect, dump, inputs, loadflow, neutral, read, read_csv,
                         require, unique, write)
from loadflow import PRECISION, from_voltages, jacobian, predict, product, solve_linear
from operating import balance, dispatch

OUT = ROOT/"ft/FT-T01-010/output"


def voltage_error(d, case, topology, measured, model):
    """用各端实测功率构造不平衡量，只用输入导纳计算灵敏度。此步不改变任何 PF 结果。"""
    index, branches = topology
    n = len(set(index.values()))
    y = [[0j]*n for _ in range(n)]
    grid, = d["ext_grids"]
    require(not any(d[k] for k in ("motors","sync_gens","converters","shunts","trafos3w")),
            "只适用于本组单外网、恒功率负荷")
    free = [i for i in range(n) if i != index[grid["bus"]]]
    v, mismatch = [None]*n, [0j]*n
    samples = {}
    for b, i in index.items():
        r = measured["lf_bus", b][0]
        samples[b] = cmath.rect(r["u_pu"], math.radians(r["angle_deg"]))
        # 闭合母联在计算灵敏度时合并；对比时仍使用各自的原始相量。
        if v[i] is None:
            v[i] = samples[b]
    for load in d["loads"]:
        mismatch[index[load["bus"]]] -= float(case["load_scale"])*complex(load["p_mw"], load["q_mvar"])
    for name, _, buses, matrix, *_ in branches:
        r = measured["lf_branch", name][0]
        for j, (bus, side) in enumerate(zip(buses, ("from","to"), strict=True)):
            a = index[bus]
            mismatch[a] -= complex(r["p_"+side+"_mw"], r["q_"+side+"_mvar"])
            for k, remote in enumerate(buses):
                y[a][index[remote]] += matrix[j][k]
    jac = jacobian(y, v, product(y, v), free, {})
    dx = solve_linear(jac, [z for i in free for z in (mismatch[i].real,mismatch[i].imag)])
    correction = [0j]*n
    for i, re, im in zip(free, dx[::2], dx[1::2], strict=True):
        correction[i] = complex(re,im)
    errors = {}
    for bus, u in samples.items():
        r = model["lf_bus",bus]
        target = cmath.rect(r["u_pu"], math.radians(r["angle_deg"]))
        errors[bus] = (abs(target-u), abs(target-u-correction[index[bus]]))
    return dict(max_pq_kva=1000*max(abs(mismatch[i]) for i in free),
                before_pu=max(v[0] for v in errors.values()), after_pu=max(v[1] for v in errors.values()))


def run():
    tests = inputs()
    cases = neutral.suite("batch-n08")
    d = neutral.network("N08")
    predictions = {cid:predict(d, case, True) for cid, case in cases.items()}
    reference = unique(read_csv(CASES/"expected/summary-batch-n08.csv"), "case_id")
    data = read(10)
    jobs = collect(data, {**tests, **cases})
    core = collect(read(7, "big"), tests)
    plans = {x["case"]["case_id"]:x for x in data if x["event"]=="plan"}
    timing = unique((x for x in data if x["event"]=="timing"),"case_id")
    require(list(jobs)==[*cases,"N08-C01"] and len(cases)==30,"扫描与批量工况范围不符")
    results, worst, repeats = [], [], []
    counts = Counter()
    for cid, case in cases.items():
        model, stats, topology = predictions[cid]
        lf, = jobs[cid]
        ref = dispatch(d,case,data,plans[cid])
        (power,), _ = balance(d,case,[lf],ref)
        rows = loadflow(cid,d,lf,*breakdown(d,case),{})
        measured = {(k,r["bus" if k=="lf_bus" else "element"]):(r,src) for k,r,src,_ in rows}
        require(measured.keys()==model.keys() and len(rows)==len(model),"批量断面对象不同")
        voltages = {(cid,b):dict(row,line=src) for (k,b),(row,src) in measured.items() if k=="lf_bus"}
        fixed,pairs = from_voltages(cid,topology,voltages)
        delta = voltage_error(d,case,topology,measured,model)
        for field in PRECISION:
            sample = [(k,n,r[field]) for (k,n),r in model.items() if field in r]
            if not sample:
                continue
            counts[field] += len(sample)
            for mode in (["independent","at_pf_voltage"] if sample[0][0]=="lf_branch" else ["independent"]):
                candidates = []
                for k,n,estimate in sample:
                    row,src = measured[k,n]
                    if mode=="at_pf_voltage":
                        estimate = fixed[k,n][field]
                    candidates.append(dict(case_id=cid,mode=mode,field=field,items=len(sample),object=n,
                                           model=estimate,pf=row[field],residual=row[field]-estimate,result_ref=src))
                worst.append(max(candidates,key=lambda x:abs(x["residual"])))
        u = [v["u_pu"] for v in model.values() if "u_pu" in v]
        branches = [r for (kind,_),r in model.items() if kind=="lf_branch"]
        predicted = dict(u_min_pu=round(min(u),6),u_max_pu=round(max(u),6),
                         loading_max_pct=round(max(r["loading_pct"] for r in branches),3),
                         loss_mw=round(sum(r["loss_mw"] for r in branches),6))
        require(all(float(reference[cid,][k])==v for k,v in predicted.items()),"参考断面汇总无法复现："+cid)
        start, = [x for x in data if x["event"]=="state" and x["label"]==cid+"-initial"]
        t = timing[cid,]
        writes = Counter(x["key"] for x in data[start["line"]-1:t["line"]] if x["event"]=="write")
        require(writes==Counter(scale0=2*len(d["loads"])*int(float(case["load_scale"])!=1),
                                on_off=2*len(neutral.split(case["switch_overrides"])),
                                outserv=2*len(neutral.split(case["outage"]))),
                "负荷倍率、开关及停运调整与恢复次数不符")
        results.append(dict(case_id=cid,load_scale=case["load_scale"],tie_closed=bool(pairs),outage=case["outage"],
                            **predicted,**stats,**delta,observed_imbalance_kva=power["residual_kva"],
                            largest_node_kva=power["largest_node_kva"],channels=len(lf["measure"]),
                            writes=sum(writes.values()),scale_writes=writes["scale0"],seconds=t["total_s"],
                            start_ref=start["ref"],solve_ref=lf["solve"]["ref"],end_ref=t["ref"]))
        for other, batch in core.items():
            if all(case[k]==tests[other][k] for k in ("network","switch_overrides","load_scale","gen_scale",
                                                        "reference_source","outage")):
                require({k:v for k,(v,_) in lf["measure"].items()}==
                        {k:v for k,(v,_) in batch[0]["measure"].items()},"同断面实测通道有变化："+cid)
                repeats.append(dict(case_id=cid,core=other,channels=len(lf["measure"]),identical=True,
                                    batch_ref=lf["solve"]["ref"],core_ref=batch[0]["solve"]["ref"]))
    require(len(repeats)==len(core)==2 and len(unique(repeats,"core"))==2,"跨批复测少项")
    require(len(worst)==30*17 and all(math.isfinite(row["residual"]) for row in worst),"复算差值不完整")
    summary = dict(cases=len(results),ref_values=len(results)*4,fields=counts,values=sum(counts.values()),
                   reduced=sum(r["after_pu"]<r["before_pu"] for r in results),
                   repeats=repeats,maxima={k:max(r[k] for r in results) for k in
                   ("max_pq_kva","before_pu","after_pu","observed_imbalance_kva","largest_node_kva")},
                   largest={mode:{field:max((r for r in worst if r["field"]==field and r["mode"]==mode),
                                             key=lambda x:abs(x["residual"])) for field in counts
                                  if any(r["field"]==field and r["mode"]==mode for r in worst)}
                            for mode in ("independent","at_pf_voltage")})
    # 首例含首次查询元数据；按倍率分组只描述随后样本。原 30 例均值及外推仍由 timings.py 核对。
    for changed in (False,True):
        times = [r["seconds"] for r in results[1:] if bool(r["scale_writes"])==changed]
        summary["scaled" if changed else "unscaled"] = dict(cases=len(times),median_s=median(times))
    write(OUT/"batch-model.csv",results)
    write(OUT/"batch-errors.csv",worst)
    dump(OUT/"batch-model.json",summary)
    print({k:v for k,v in summary.items() if k!="largest"})


if __name__=="__main__":
    run()
