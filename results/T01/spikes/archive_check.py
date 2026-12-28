"""从每批出口事件重建诊断，核对历史补证。只使用可公开的归档，不加载 PF。"""
from collections import Counter
import csv
from datetime import datetime
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence import ROOT, digest, lf_bytes, read_csv
from processes import FT, WORKERS, diagnostic, ms
from records import logfile, raw, require

FIRST = FT/"FT-T01-001/output"


def document(file):
    return json.loads(file.read_text(encoding="utf-8-sig"))


def confirm_or_create(file, data):
    """已有归档只查不改；重建时只在空目录新建。"""
    if file.exists():
        require(lf_bytes(file) == data, "与已交件不符："+file.name)
    else:
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("xb") as stream:
            stream.write(data)


def prior_checks(logs):
    supplement = logfile(1).with_name("audit-fields.json")
    info = document(supplement)
    confirm_or_create(FIRST/"audit-fields.json", lf_bytes(supplement))
    require("PermissionError: [Errno 13]" in supplement.with_name("packaging.txt").read_text(encoding="utf8"),
            "首次归档错误记录缺失")
    early = document(FIRST/"enums-stop.json")
    record = logfile(1, "enums")
    row, = [r for r in raw(record) if r["event"] == "write" and not r["matches"]]
    require(early["raw_log_sha256_lf"] == digest(record) and early["source"] == row["ref"]
            and early["write"] == {k:v for k,v in row.items() if k not in ("ref","line")}
            and row["key"] == "cosn"
            and abs(row["readback"]-row["requested"])/abs(row["requested"]) == early["relative_error"]
            and early["relative_error"] > early["limit"] == 1e-6, "首次电机联动证据不符")
    stop = document(FIRST/"motor-stop.json")
    old = document(FIRST/"m2-0.json")
    job = logs["SP-01","motor"]
    trace = logfile(1).with_name(job["trace"])
    with trace.open(encoding="utf8", newline="") as stream:
        calls = list(csv.DictReader(stream, delimiter="\t"))
    error, = job["workspace_log"]["warnings"]
    zone = datetime.fromisoformat(job["start"]).tzinfo
    at = round(1000*datetime.fromisoformat(error["at"]).replace(tzinfo=zone).timestamp())
    require(stop["log_sha256_lf"] == digest(logfile(1, "motor")) and stop["i_mode_readback_verified"] is False
            and stop["mode_restore_verified"] is False and stop["error"] == error
            and old["worker"] == job["worker"] and error["at"] == old["stamp"]
            and error["category"] == old["category"] and error["level"] == "ERROR" and not error["calls"]
            and all(stop["classification"].values()) and old["type_conversion"] and not old["risk"]
            and not old["named_attributes"] and stop["trace_sha256_lf"] == digest(trace)
            and [stop["preceding_call"],stop["following_call"]] == calls[-2:]
            and at-int(calls[-2]["end_unix_ms"]) == stop["ms_after_write"] == 1
            and int(calls[-1]["start_unix_ms"])-at == stop["ms_before_restore"] == 13,
            "电机错误归属或时间有变化")
    for stage, entry in (("fields", info["preflight"]), ("enums", early["post_exit"]), ("motor", stop["post_exit"])):
        require(entry["event"] == "preflight" and not entry["elevated"] and not entry["engines"]
                and not entry["other_python_engines"] and ms(entry["at"]) >= ms(logs["SP-01",stage]["end"]),
                "事后预检记录不符："+stage)
    # 两类标签来自当时的本机原件，公开包中可核对进程、时刻、分类与调用。
    review = document(FT/"FT-T01-004/output/warnings.json")
    job = logs["SP-04",""]
    for item, warn in zip(review, job["workspace_log"]["warnings"], strict=True):
        require(item["pid"] == job["worker"] and not item["storage_or_license_risk"]
                and {k:item[k] for k in warn} == warn, "SP-04 告警补证错位")
    require([x["unsupplied_marker"] for x in review] == [False,False,True,True,True], "失电标记次序不符")


def receipts(jobs, headers):
    """交叉核实已归档的检查记录；实际原件与 Git 对象的核验入口为 originals.py。"""
    copies = read_csv(FT/"originals.csv")
    signals = Counter()
    entries = warnings = 0
    for job, item in zip(jobs, copies, strict=True):
        log = job["workspace_log"]
        require(int(item["pid"]) == job["worker"] and item["workspace"] == headers[job["worker"]]["workspace"]
                and item["signals_equal"] == item["clean_equal"] == item["log_equal"] == "True"
                and int(item["stderr_bytes"]) > 0 and int(item["archive_retries"]) >= 0
                and item["public_sha256_lf"] == job["stderr_sha256_lf"]
                and int(item["log_headers"]) == log["lines"]
                and int(item["log_warnings_and_errors"]) == log["warning_count"], "本机核对记录与现场归档不同")
        entries += log["lines"]
        warnings += log["warning_count"]
        signals.update(job["faulthandler_counts"])
    original = document(FT/"originals.json")
    require(original == dict(archives=len(copies), notices=signals, workspace_log_headers=entries,
                             workspace_warnings_and_errors=warnings, pfd=2, png=4, different=0, started_pf=False),
            "本机原件核对汇总不同")


def history(anchors):
    rows = read_csv(FT/"source-history.csv")
    checked = document(FT/"history-check.json")
    exception, = checked["later_revision"]
    require(exception["source"] == "spikes/SP-07/output-details.txt:2"
            and exception["path"] == "results/T01/spikes/SP-07/consolidate.py"
            and exception["revision"] == "dcad93c82d7eedde28451aac94f22fb8f45af3de"
            and exception["verified_at"] == "fc6e1b96ca0a277897600738e8855edac2a5079c",
            "后续版本补证的范围不同")
    for item, expected in zip(rows, anchors, strict=True):
        require({k:item[k] for k in expected} == expected, "版本核对记录与现场原文不同："+item["source"])
        same = item["revision"] == item["verified_at"]
        require(item["same_revision"] == str(same) and (same or dict(item,same_revision=False) == exception),
                "版本补证不符："+item["source"])
    require(checked["entries"] == len(rows)
            and checked["distinct_inputs"] == len({(x["revision"],x["path"]) for x in rows})
            and checked["recorded_revision"] == sum(x["same_revision"] == "True" for x in rows) == len(rows)-1
            and checked["n01_anchor_only"] == len({x["source"] for x in rows if x["source"].endswith(":1")})
            and checked["source_lists"] == len({x["source"] for x in rows if x["source"].endswith(":2")}),
            "来源统计有变化")
    header = {x["source"]:x["revision"] for x in anchors}
    require(checked["frozen_plan"] == header["spikes/SP-07/output-feeders.txt:2"]+
            ":results/T01/ft/FT-T01-007/output/heat-plan.csv"
            and checked["plan_sha256_lf"] == "40548a50f83ac77513574f68fb19736f08046e6caca0f5596c4aff938a0c531c",
            "补测前版本证据不符")
    require(checked["ground_plan"] == header["spikes/SP-07/output-ground.txt:2"]+
            ":results/T01/ft/FT-T01-007/output/ground-plan.csv"
            and checked["ground_sha256_lf"] == "b40f53da60adf5fc172ddeab096db434b250c3e57884d854e1b51c36e4ca1063",
            "单相补测前版本证据不符")


def main():
    logs, headers, anchors = {}, {}, []
    for path in sorted((ROOT/"spikes").glob("SP-*/output*.txt")):
        rows = raw(path)
        d = diagnostic(path, rows)
        first, second = rows[:2]
        key = first["spike"], first["stage"]
        require(key not in logs and path == logfile(int(key[0][-2:]), key[1]) and d["worker"] not in headers,
                "重复批次、进程或文件名不符："+first["ref"])
        logs[key] = d
        headers[d["worker"]] = first
        if second["event"] == "sources":
            sources, ref = second["sha256_lf"], second["ref"]
        else:
            sources, ref = {"cases/networks/N01_RAD.json":first["model_sha256_lf"]}, first["ref"]
        anchors.extend(dict(source=ref,revision=first["revision"],path=k,sha256_lf=v) for k,v in sources.items())
    jobs = sorted(logs.values(), key=lambda x:x["start"])
    require(len(jobs) == WORKERS, "工作进程数不符")
    receipts(jobs, headers)
    history(anchors)
    prior_checks(logs)
    data = (json.dumps(jobs, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode("utf8")
    confirm_or_create(ROOT/"diagnostics.json", data)
    print(dict(processes=len(jobs), source_entries=len(anchors), local_receipts=len(headers), started_pf=False))


if __name__ == "__main__":
    main()
