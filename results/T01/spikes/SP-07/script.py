"""对冻结工况表分组执行，避免把重试的部分结果误并入主表。"""
from functools import partial
from contextlib import ExitStack
import json
from pathlib import Path
import sys

sys.path[:0] = [str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1])]
import lab
import neutral
from lab import check, emit, net
from models import construct, project
from readback import audit
from n01 import write
from solve import temporary
from study import calculate, commands, sequence


BUILD = {"radial": ("N03", "N03X"), "station": ("N06", "N07"),
         "big": ("N08",), "island": ("N09", "N10"), "motor": ("N11",)}
SOLVE = dict(BUILD, base=("N01", "N02"))


def run(app, pf, codes):
    rows = list(neutral.suite().values())
    for code in codes:
        with project(app, pf, code) as m:
            audit(m)
            tests = [x for x in rows if x["network"] == m.data["id"] and
                     (x["expect"].startswith("ok") or x["expect"] == "reject:E_GATE_MISSING_CONVERTER_DATA")]
            if code == "N01":
                # 另三例已由 SP-04 执行，沿用其原始量和低压容差。
                tests = [x for x in tests if x["calc"] == "lf"]
            check(tests, "缺少计划")
            emit("network_plan", network=m.data["id"], cases=[x["case_id"] for x in tests],
                 points=sum(len(neutral.faults(m.data, x)) for x in tests))
            results = sequence(m, tests)
            check(len(tests) == len(results), "工况未完成")
            for test,result in zip(tests, results):
                reject = test["expect"].startswith("reject:")
                count = len(neutral.faults(m.data, test))
                check(result["lf_bus"] and len(result["sc_results"]) == (0 if reject else count),
                      "实际覆盖与事先计划不符")
            emit("network_complete", network=m.data["id"], cases=[x["case_id"] for x in tests],
                 points=sum(len(r["sc_results"]) for r in results))


def partition(app,pf):
    """SP-04 当时未取母线岛号。只重读相同运行点的潮流，不再执行或替换 IEC 短路。"""
    raw = (lab.ROOT/"spikes/SP-04/output.txt").read_text(encoding="utf8").splitlines()
    first = list(map(json.loads,raw))
    check(first[-1]["event"]=="complete","历史观察未完成")
    plan, = [r for r in first if r["event"]=="plan"]
    with project(app,pf,"N01") as m:
        audit(m)
        with commands(m,short=False):
            for case in plan["cases"]:
                cid = case["case_id"]
                check(neutral.suite()[cid]==case and float(case["load_scale"])==float(case["gen_scale"])==1
                      and not case["switch_overrides"] and not case["reference_source"],"原工况已改变")
                groups = neutral.islands(m.data,case)
                off, _ = neutral.state(m.data,case)
                lines = {x["name"] for x in m.data["lines"]}
                check(off<=lines and sum(bool(g["reference"]) for g in groups)==1,"停运或电源不符")
                with ExitStack() as changes:
                    for name in sorted(off):
                        changes.enter_context(temporary(m.obj[name],["outserv"]))
                        write(m.obj[name],"outserv",1)
                    check(all(net.get(m.obj[n],"outserv")==int(n in off) for n in lines),"拓扑不符")
                    result = calculate(m,case,groups,lf_only=True,run="island-supplement")
                    for key in ("lf_bus","lf_branch"):
                        old = [r["row"] for r in first if r["event"]==key and r["row"]["case_id"]==cid]
                        new = [dict(r,island="") if key=="lf_bus" else r for r in result[key]]
                        emit("prior_lf", case_id=cid, kind=key, same=old==new, rows=len(new))
                        check(old==new and new,"补测与原潮流结果不同")
                check(all(net.get(m.obj[n],"outserv")==0 for n in lines),"线路状态未恢复")
        audit(m)


if __name__ == "__main__":
    from details import details
    from feeders import feeders
    from ground_trial import ground
    actions = {"build-"+label: partial(construct, codes=codes) for label,codes in BUILD.items()}
    actions.update({"run" if label == "base" else label: partial(run, codes=codes)
                    for label,codes in SOLVE.items()})
    # 分网单独记录因错误中断后的重试。操作范围只允许既定的 T01 网络。
    for code in neutral.NETWORKS:
        if code in ("N04", "N05"):
            continue
        actions[code.lower()] = partial(run, codes=[code])
        if code not in ("N01", "N02"):
            actions["build-"+code.lower()] = partial(construct, codes=[code])
    actions["angles"] = partial(details,codes=("N03","N04","N07","N09","N11"))
    actions["rating"] = partial(details,codes=("N10",))
    lab.stage(__file__, dict(actions,partition=partition,details=details,feeders=feeders,ground=ground))
