"""用逐次原始测量核对隔离试验。路径次序固定，时长不参与相等判断。"""
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, dump, table
from neutral import faults, islands, network, require, state, suite
from records import read


def check_cycle(block, case, isolated):
    """按输入独立列出 N02 的开关与停运调整，核对激活、写入、求解、退出、恢复的顺序。"""
    cid = case["case_id"]
    mode = "isolated" if isolated else "direct"
    d = network("N02")
    off, sw = state(d, case)
    changes = [[x["name"],"on_off",int(sw[x["name"]])] for x in d["switches"] if sw[x["name"]]!=x["closed"]]
    changes += [[k,"outserv",1] for k in sorted(off)]
    def events(name):
        return [r for r in block if r["event"]==name]
    a,b,c = events("state")
    plan, = events("plan")
    applied, = events("changes")
    saved, = events("restored_state")
    top, = events("topology")
    end = block[-1]
    require([r["label"] for r in (a,b,c)]==[cid+"-"+k for k in ("initial","applied","restored")]
            and all(r["network"]==case["network"] for r in (a,b,c))
            and applied["mode"]==end["mode"]==plan["run"]==mode and applied["plan"]==changes
            and all(r["case_id"]==cid for r in (top,end,applied,saved)) and saved["changed"]==len(changes)
            and a["line"]<applied["line"]<b["line"]<top["line"]<plan["line"]<c["line"]<saved["line"]
            and top["groups"]==islands(d,case),"隔离试验工况或修改项不符")
    name = "AIPF_SP06_BASE"
    require(b["scenario"]==(["IntScenario",name] if isolated else None) and
            len(events("scenario_active"))==len(events("scenario_discarded"))==int(isolated), "隔离方式不符")
    if isolated:
        active, = events("scenario_active")
        discard, = events("scenario_discarded")
        require(active["name"]==name and active["rc"]==0 and active["case_id"]==discard["case_id"]==cid
                and applied["line"]<active["line"]<b["line"] and events("coverage")[0]["line"]<discard["line"]<c["line"]
                and discard["active"] is None and discard["save"]==discard["rc"]==0, "临时运行方式未正确丢弃")
    settings = {n:dict(v) for n,v in a["values"].items()}
    require(all(settings[x["name"]]["on_off"]==int(x["closed"]) for x in d["switches"])
            and all(not v.get("outserv") for v in settings.values()),"隔离试验初值不符")
    for obj,key,v in changes:
        settings[obj][key] = v
    undo = [] if isolated else [[n,k,a["values"][n][k]] for n,k,_ in reversed(changes)]
    edits = [r for r in events("write") if r["obj"][0] not in ("ComLdf","ComShc")]
    devices = {x["name"]:cls for section,cls in (("lines","ElmLne"),("trafos","ElmTr2")) for x in d[section]}
    devices.update({x["name"]:"ElmCoup" if x["kind"]=="bus_bus" else "StaSwitch" for x in d["switches"]})
    require([[r["obj"][1],r["key"],r["readback"]] for r in edits]==changes+undo and settings==b["values"]
            and all(r["obj"][0]==devices[r["obj"][1]] for r in edits)
            and all((not isolated or active["line"]<r["line"]) and r["line"]<b["line"] for r in edits[:len(changes)])
            and all(events("coverage")[0]["line"]<r["line"]<c["line"] for r in edits[len(changes):]),
            "隔离试验写入、应用或逆序恢复不符")
    points = faults(d,case)
    labels = [cid+"-lf"]+["|".join((cid,n,ft,case["sc_method"])) for n,ft in points]
    require(plan["case"]==case and not plan["complete"] and plan["keys"]==list(map(list,points))
            and [x["label"] for x in events("solve")]==labels and len(events("sc_results"))==len(points),
            "隔离试验求解计划或结果范围不符")
    return [r["row"] if "row" in r else r["values"] for r in block
            if r["event"] in ("lf_bus","lf_branch","sc_results","sources_lf")]


def compare():
    rows = read(6)
    scope, = [r for r in rows if r["event"]=="isolation_scope"]
    clean, = [r for r in rows if r["event"]=="clean_scenario"]
    create = rows[clean["line"]-2]
    require(create["event"]=="object" and create["readback"]==create["requested"]==["IntScenario","AIPF_SP06_BASE"]
            and clean["path"].startswith("<REDACTED>\\AIPF_N02_DUAL.IntPrj\\")
            and clean["path"].endswith("\\AIPF_SP06_BASE.IntScenario") and clean["setup_s"]>0
            and scope["line"]<create["line"], "运行方式创建证据不符")
    require(not scope["active_variations"] and scope["recording_stage"] is None
            and all(scope["scenario_attributes"][k]==1 for k in
                    ("ElmCoup.on_off","StaSwitch.on_off","ElmTr2.outserv","ElmLne.outserv"))
            and scope["scenario_attributes"]["TypLne.rtemp"]==0, "运行方式覆盖证据不符")
    tests, exported = suite(), []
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
            exported.append(check_cycle(rows[initial["line"]-1:r["line"]],tests[r["case_id"]],len(trials)>=4))
            d = {k:v for k,v in r.items() if k not in {"at","pid","event","line","ref"}}
            d.update(index=len(trials)%4+1, rows=f'{initial["line"]}-{r["line"]}',
                     before_after_s=r["setup_s"]+r["teardown_s"],
                     quantities=sum(len(x[1]) for x in raw[-1]),
                     sha256=sha256(json.dumps(raw[-1],sort_keys=True).encode()).hexdigest())
            trials.append(d)
    order = ["N02-C01", "N02-C03", "N02-C05", "N02-C01"]
    require([t["case_id"] for t in trials] == order*2, "计划次序变化")
    require(raw[:4] == raw[4:] and raw[0] == raw[3] == raw[4] == raw[-1] and all(raw),
            "原始量、对象或单位不一致")
    require(exported[:4]==exported[4:] and exported[0]==exported[3] and all(exported), "两路径输出记录不一致")
    require(len([r for r in rows if r["event"] == "restored_state" and r["verified"]]) == 8, "恢复缺失")
    require(len([r for r in rows if r["event"] == "scenario_discarded" and r["rc"] == r["save"] == 0
                 and r["active"] is None]) == 4, "未丢弃临时运行方式")
    matches = [r for r in rows if r["event"]=="isolation_comparison"]
    require(len(matches) == 1 and matches[0]["same"], "最终结果不一致")
    summary = {"raw_equal": True, "export_equal": True, "order": order, "clean_scenario_s": clean["setup_s"]}
    for i,mode in enumerate(("direct","isolated")):
        sub = trials[i*4:(i+1)*4]
        require(all(t["mode"]==mode for t in sub), "隔离标识不符")
        repeat, = [r for r in rows if r["event"]=="repeat" and r["mode"]==mode]
        require(repeat["order"]==order and repeat["elapsed_s"]>=sum(r["total_s"] for r in sub)
                and repeat["same"]==dict(lf_bus=True,lf_branch=True,sources=True,sc_results=True), "首尾结果不相同")
        summary[mode] = {"all_s":repeat["elapsed_s"],
                         **{"mean_"+k:mean(t[k] for t in sub)
                            for k in ("before_after_s", "setup_s", "teardown_s", "calculation_and_readout_s")}}
    path = ROOT/"ft/FT-T01-006/output"
    table(path/"trials.csv", " ".join(trials[0]), trials)
    dump(path/"repeat.json", summary)
    print(summary)


if __name__=="__main__":
    compare()
