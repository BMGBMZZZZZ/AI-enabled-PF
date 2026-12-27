"""对冻结工况表分组执行，避免把重试的部分结果误并入主表。"""
from functools import partial
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
import neutral
from lab import check, emit
from models import construct, project
from readback import audit
from study import sequence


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


if __name__ == "__main__":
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
    lab.stage(__file__, actions)
