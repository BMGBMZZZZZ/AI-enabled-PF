"""同一进程记录 N08 各批量潮流耗时及逐点全母线扫描耗时。"""
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import check, emit
from models import project
from neutral import suite
from readback import audit
from study import sequence


def run(app, pf):
    start = perf_counter()
    with project(app, pf, "N08") as m:
        audit(m)
        rows = list(suite("batch-n08").values())
        check([x["case_id"] for x in rows] == [f"N08-B{i:02}" for i in range(1,31)] and
              all(x["calc"]=="lf" and x["expect"]=="ok" for x in rows), "耗时计划不同")
        t0 = perf_counter()
        trials = sequence(m, rows, run="batch")
        t1 = perf_counter()
        check(len(trials)==30 and all(len(r["lf_bus"])==51 and not r["sc_results"] for r in trials),
              "缺少批量断面或结果混入")
        for x,trial in zip(rows,trials):
            buses = trial["lf_bus"]
            branches = trial["lf_branch"]
            emit("batch_result", case_id=x["case_id"], u_min_pu=min(b["u_pu"] for b in buses),
                 u_max_pu=max(b["u_pu"] for b in buses), loading_max_pct=max(r["loading_pct"] for r in branches),
                 loss_mw=sum(r["loss_mw"] for r in branches), buses=len(buses), branches=len(branches))
        scan = suite()["N08-C01"]
        t2 = perf_counter()
        one, = sequence(m,[scan],run="scan")
        t3 = perf_counter()
        check(len(one["sc_results"])==51 and {r["location"] for r in one["sc_results"]}==
              {b["name"] for b in m.data["buses"]}, "全母线扫描不完整")
        emit("benchmark", cases=len(trials), faults=len(one["sc_results"]), open_and_audit_s=t0-start,
             batch_s=t1-t0, batch_mean_s=(t1-t0)/len(trials), estimated_1000_lf_s=1000*(t1-t0)/len(trials),
             lf_and_scan_s=t3-t2, estimated_1000_scans_s=1000*(t3-t2))


if __name__ == "__main__":
    lab.stage(__file__, {"run":run})
