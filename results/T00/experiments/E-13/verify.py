"""离线核对本次 E-13 中断、重连、原始测量和清理，不加载 PF。"""
import csv
import json
import math
from pathlib import Path
import sys

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parent))
from archive import digest, events, read, single, source, trace_check

REVISION = "5bbbdfd"


def flow(rows, solve):
    assert solve["kind"] == "lf" and solve["rc"] == 0 and solve["valid"] == 1
    # 两个版本都有告警和错误总数，E-05 的旧记录尚无独立风险标志。
    assert solve["error_count"] == solve["warning_count"] == 0
    a, b, line = rows[solve["line"]:solve["line"] + 3]
    assert all(r["event"] == "measurement" and r["pid"] == solve["pid"] for r in (a, b, line))
    assert [r["obj"] for r in (a, b, line)] == [
        ["ElmTerm", "AIPF_A"], ["ElmTerm", "AIPF_B"], ["ElmLne", "AIPF_AB"]]

    def get(row, key, unit):
        item = row["fields"][key]
        assert item["unit"].strip() == unit and math.isfinite(item["value"])
        return item["value"]

    p = get(line, "m:P:bus1", "MW")
    loss = p + get(line, "m:P:bus2", "MW")
    assert math.isclose(loss, get(line, "c:Ploss", "MW"), abs_tol=1e-10, rel_tol=1e-8)
    return dict(u_b_pu=get(b, "m:u", "p.u."), angle_b_deg=get(b, "m:phiu", "deg"),
                p_a_mw=p, q_a_mvar=get(line, "m:Q:bus1", "Mvar"),
                i_a_ka=get(line, "m:I:bus1", "kA"), loss_mw=loss,
                loading_pct=get(line, "c:loading", "%"))


def verify(rows):
    run = single(rows, "run")
    assert run["workspace"] == "E-13" and run["initially_empty"]
    assert not any(events(rows, e) for e in ("halt", "retry", "worker_error", "timeout"))
    workers = trace_check(folder, rows)
    assert len(workers) == len({w["worker"] for w in workers}) == 7
    assert [x["exit_code"] for x in workers] == [0, -15, 0, -15, 0, -15, 0]
    for worker in workers:
        sub = [r for r in rows if r["pid"] == worker["worker"]]
        assert single(sub, "diagnostics")["faulthandler"]
        connected = single(sub, "connected")
        assert connected["installation_matches"] and connected["workspace_matches"] and connected["no_project"]
        window = single(sub, "startup_window")
        assert not window["errors"] and not window["risk_count"]
        assert not worker["warnings"]
    baseline = single(rows, "baseline")
    model = baseline["model"]
    e05 = read(folder.parent / "E-05/output.txt")
    ref = flow(e05, next(x for x in events(e05, "solve") if x["label"] == "balanced"))
    solves = events(rows, "solve")
    assert all(x["risk"] is False for x in solves)
    assert len(solves) == 7 and flow(rows, solves[0]) == baseline["flow"] == ref
    assert all(x["matches"] for x in events(rows, "write"))
    assert all(x["reciprocal"] for x in events(rows, "port")) and len(events(rows, "port")) == 4
    assert all(x["unique"] for x in events(rows, "grid_identity"))
    assert all(len(events(rows, k)) == 6 for k in ("integrity", "reactivated", "additional_cases", "comparison"))
    checks = {}
    for i, solve in enumerate(solves[1:]):
        label = ("before" if i % 2 == 0 else "after") + "-" + str(1 + i // 2)
        sub = [r for r in rows if r["pid"] == solve["pid"]]
        case = single(sub, "reactivated")
        assert case["case_path"] == model["paths"]["case"] and case["no_scenario"]
        assert case["project"] == ["IntPrj", "AIPF_T00_MIN"]
        snapshot = single(sub, "integrity")
        result = single(sub, "comparison")
        assert case["line"] < snapshot["line"] < solve["line"] < result["line"]
        assert snapshot["label"] == result["label"] == solve["label"] == label
        assert snapshot["matches"] and snapshot["model"] == model
        values = flow(rows, solve)
        delta = {k: values[k] - ref[k] for k in ref}
        assert values == result["measured"] and result["difference"] == delta
        assert result["matches"] and result["exact"] and values == ref
        extra = single(sub, "additional_cases")
        assert extra["count"] == 0 and not extra["names"]
        checks[label] = dict(pid=solve["pid"], lines=[case["line"], result["line"]],
                             extra_cases=extra["count"], difference=delta)

    trials = []
    assert len(events(rows, "terminate_sent")) == len(events(rows, "trial_complete")) == 3
    for trial, method in enumerate(("Execute", "Execute", "CreateObject"), 1):
        target, sent, pipe, end, interrupted, recovered, complete = (
            events(rows, k)[i] for k, i in [
                ("target", trial-1), ("terminate_sent", trial-1), ("pipe_closed", trial-1),
                ("exit", 2*trial-1), ("interrupted", trial-1), ("exit", 2*trial), ("trial_complete", trial-1)])
        before, after = checks[f"before-{trial}"], checks[f"after-{trial}"]
        assert target["trial"] == sent["trial"] == complete["trial"] == trial
        assert target["worker"] == sent["worker"] == end["worker"] == interrupted["worker"] == before["pid"]
        assert target["pf_in_worker"] and {"powerfactory.pyd", "digapi.dll", "digcal.dll"} <= set(target["modules"])
        assert target["method"] == sent["method"] == interrupted["pending_call"] == complete["method"] == method
        assert not sent["return_seen_before_request"] and end["interrupted"] and end["exit_code"] == -15
        assert pipe["exception"] == interrupted["pipe"]["exception"] and pipe["observed_s"] >= 0
        assert pipe["observed_s"] <= interrupted["kill_to_observed_exit_s"]
        assert complete["restarted"] and recovered["worker"] == after["pid"] and recovered["exit_code"] == 0
        order = [before["lines"][1], target["line"], sent["line"], pipe["line"], end["line"],
                 interrupted["line"], *after["lines"], recovered["line"], complete["line"]]
        assert order == sorted(set(order))
        with (folder / f"calls-{end['label']}.tsv").open(encoding="utf-8") as stream:
            last = list(csv.DictReader(stream, delimiter="\t"))[-1]
        assert last["method"] == method and int(last["id"]) == sent["call_id"] == end["calls"]
        assert last["end_source"] == "exit_observed"
        assert int(last["start_unix_ms"]) <= sent["sent_ms"] <= int(last["end_unix_ms"])
        trials.append(dict(trial=trial, method=method, last_call=last, sent_ms=sent["sent_ms"],
                           exception=pipe["exception"], pipe_s=pipe["observed_s"],
                           exit_s=interrupted["kill_to_observed_exit_s"], windows_event=end["windows_event"],
                           before=before, after=after, reconnect_s=recovered["call_s"]))
    deleted = single(rows, "delete")
    assert deleted["rc"] == 0 and deleted["absent"] and deleted["name"] == "AIPF_T00_MIN"
    assert single(rows, "cleanup")["removed"] and not events(rows, "preflight")[-1]["engines"]
    files = ["E-13/script.py", "E-13/model.py", "network.py", "session.py", "probe.py"]
    return dict(revision=REVISION, source_sha256={k: digest(source(REVISION, k)) for k in files},
                workers=workers, e05_flow=ref, baseline_line=baseline["line"],
                paths=len(model["paths"]), fields=sum(map(len, model["fields"].values())),
                trials=trials, delete=deleted, cleanup=single(rows, "cleanup"))


if __name__ == "__main__":
    if not __debug__:
        sys.exit("请启用 Python 断言")
    path = folder / "output.txt"
    result = verify(read(path))
    log = path.read_text(encoding="utf-8")
    result["sha256_lf"] = digest(log.encode("utf-8"))
    dest = folder.parents[1] / "ft/FT-T00-014"
    (dest / "output").mkdir(parents=True, exist_ok=True)
    (dest / "log.txt").write_text(log, encoding="utf-8", newline="\n")
    (dest / "output/summary.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                                              encoding="utf-8", newline="\n")
    print("E-13", len(result["workers"]), len(result["trials"]), result["sha256_lf"])
