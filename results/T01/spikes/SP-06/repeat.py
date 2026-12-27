"""用逐次原始测量核对隔离试验。路径次序固定，时长不参与相等判断。"""
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, dump, source, table
from neutral import require


def compare():
    rows = [dict(line=i, **json.loads(t)) for i,t in enumerate(source(6).read_text(encoding="utf8").splitlines(),1)]
    require(rows[-1]["event"] == "complete", "原始记录未完成")
    trials, raw, initial = [], [], None
    for r in rows:
        event = r["event"]
        if event == "state" and r["label"].endswith("-initial"):
            initial = r
            raw.append([])
        if event == "state" and r["label"].endswith("-restored"):
            require(r["values"] == initial["values"] and initial["scenario"] is None
                    and r["scenario"] is None, "恢复不一致")
        if event == "measurement":
            raw[-1].append([r["obj"], r["fields"]])
        if event == "timing":
            d = {k:v for k,v in r.items() if k not in {"at","pid","event","line"}}
            d.update(index=len(trials)%4+1, rows=f'{initial["line"]}-{r["line"]}',
                     before_after_s=r["setup_s"]+r["teardown_s"],
                     quantities=sum(len(x[1]) for x in raw[-1]),
                     sha256=sha256(json.dumps(raw[-1],sort_keys=True).encode()).hexdigest())
            trials.append(d)
    order = ["N02-C01", "N02-C03", "N02-C05", "N02-C01"]
    require([t["case_id"] for t in trials] == order*2, "计划次序变化")
    require(raw[:4] == raw[4:] and raw[0] == raw[3] == raw[4] == raw[-1] and all(raw),
            "原始量、对象或单位不一致")
    require(len([r for r in rows if r["event"] == "restored_state" and r["verified"]]) == 8, "恢复缺失")
    require(len([r for r in rows if r["event"] == "scenario_discarded" and r["rc"] == r["save"] == 0
                 and r["active"] is None]) == 4, "未丢弃临时运行方式")
    matches = [r for r in rows if r["event"]=="isolation_comparison"]
    require(len(matches) == 1 and matches[0]["same"], "最终结果不一致")
    summary = {"raw_equal": True, "export_equal": True, "order": order,
               "clean_scenario_s": next(r["setup_s"] for r in rows if r["event"]=="clean_scenario")}
    for i,mode in enumerate(("direct","isolated")):
        sub = trials[i*4:(i+1)*4]
        require(all(t["mode"]==mode for t in sub), "隔离标识不符")
        repeat, = [r for r in rows if r["event"]=="repeat" and r["mode"]==mode]
        require(all(repeat["same"].values()), "首尾结果不相同")
        summary[mode] = {"all_s":repeat["elapsed_s"],
                         **{"mean_"+k:mean(t[k] for t in sub)
                            for k in ("before_after_s", "setup_s", "teardown_s", "calculation_and_readout_s")}}
    path = ROOT/"ft/FT-T01-006/output"
    table(path/"trials.csv", " ".join(trials[0]), trials)
    dump(path/"repeat.json", summary)
    print(summary)


if __name__=="__main__":
    compare()
