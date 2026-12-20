"""停止点 1 之后的离线现场记录。逐进程复核原始文件，不调用 PF。"""
from collections import Counter
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import mean
import subprocess
import sys

from collect import root, read, events, single


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source(rev, path):
    return subprocess.check_output(["git", "show", f"{rev}:results/T00/experiments/{path}"],
                                   cwd=root, timeout=20)


def trace_check(folder, rows):
    result = []
    for start in events(rows, "start"):
        label = start["label"]
        end, = [r for r in events(rows, "exit") if r["label"] == label]
        assert end["worker"] == start["worker"]
        stderr = (folder / start["stderr"]).read_bytes()
        signals = re.findall(rb"Windows fatal exception:\s*(?:code )?([^\r\n]+)", stderr)
        assert dict(Counter(x.decode() for x in signals)) == end["faulthandler_counts"]
        with (folder / start["calls"]).open(encoding="utf-8") as stream:
            trace = list(csv.DictReader(stream, delimiter="\t"))
        assert len(trace) == end["calls"]
        for i, call in enumerate(trace, 1):
            assert int(call["id"]) == i
            assert int(call["start_unix_ms"]) <= int(call["end_unix_ms"])
            assert call["end_source"] == "worker" or end["exit_code"] != 0
        log = end["workspace_log"]
        assert log["warning_count"] == len(log["warnings"])
        for w in log["warnings"]:
            stamp = round(datetime.fromisoformat(w["at"]).timestamp() * 1000)
            actual = [[int(c["id"]), c["method"]] for c in trace
                      if int(c["start_unix_ms"]) <= stamp <= int(c["end_unix_ms"])]
            assert w["calls"] == actual
            if w.get("expected_rejection"):
                write = single(rows, "invalid_write_time")
                ref = trace[w["linked_write"]-1]
                assert ref["method"] == "SetAttribute" and w["level"] == "ERROR" and not w["stop"]
                assert int(ref["start_unix_ms"]) == write["start_ms"] and int(ref["end_unix_ms"]) == write["end_ms"]
                assert write["start_ms"]-1000 <= stamp <= write["end_ms"]+1000
            elif w["stop"] and folder.name == "E-11":
                assert events(rows, "halt") and w["level"] == "WARN" and end["done"]
                assert end["exit_code"] == 0 and actual == [[3, "release"]]
            elif w["stop"]:
                # PR #5 之前中止的原样本：只有两个调用之间的 ERROR，保留未归属事实。
                assert end["exit_code"] != 0 and events(rows, "halt") and w["level"] == "ERROR"
                assert not actual and any(int(l["end_unix_ms"]) < stamp < int(r["start_unix_ms"])
                    and (l["method"], r["method"]) == ("SetAttribute", "GetAttribute")
                    for l, r in zip(trace, trace[1:]))
            else:
                assert len(actual) == 1
        if end["exit_code"]:
            assert set(end["windows_event"]) == {"TimeCreated", "ExceptionCode", "ModuleName", "FaultingOffset"}
        else:
            assert end["done"]
        result.append(dict(label=label, worker=start["worker"], exit_code=end["exit_code"],
                           calls=len(trace), warnings=log["warning_count"], stderr=end["faulthandler_counts"]))
    return result


def check_e05(rows):
    inventories = events(rows, "grid_inventory")
    assert [g["role"] for g in inventories].count("created") == 2
    assert all(g["unique"] for g in events(rows, "grid_identity"))
    assert all(g["classes"] == {"IntRef": 1} and g["refs_to_created"] == [True]
               for g in inventories if g["role"] == "summary")
    before, after = [g for g in inventories if g["role"] == "created"]
    assert before["recursive"] == 0 and before["calc_relevant"] and before["listed"]
    assert before["line"] < min(r["line"] for r in events(rows, "object") if r["requested"][0] == "ElmTerm")
    assert after["classes"] == {"ElmTerm": 2, "ElmLne": 1, "ElmXnet": 1, "ElmLod": 1, "StaCubic": 4}
    assert len(events(rows, "port")) == 4 and all(r["reciprocal"] for r in events(rows, "port"))
    assert all(r["matches"] for r in events(rows, "write"))
    lf, sc = events(rows, "solve")
    assert all(r["rc"] == 0 and r["valid"] and not r["warning_count"] and not r["error_count"]
               for r in (lf, sc))
    assert {"IEC", "60909", "最大", "三相"} <= set(sc["markers"])
    a, b, branch, fault_a, fault_b = events(rows, "measurement")
    assert lf["line"] < a["line"] < b["line"] < branch["line"] < sc["line"] < fault_a["line"] < fault_b["line"]
    assert a["obj"] == fault_a["obj"] == ["ElmTerm", "AIPF_A"]
    assert b["obj"] == fault_b["obj"] == ["ElmTerm", "AIPF_B"]
    assert branch["obj"] == ["ElmLne", "AIPF_AB"]
    def get(row, key, unit):
        info = row["fields"][key]
        assert info["unit"] == unit and math.isfinite(info["value"])
        return info["value"]
    loss = get(branch, "c:Ploss", "MW")
    assert math.isclose(loss, get(branch, "m:P:bus1", "MW") + get(branch, "m:P:bus2", "MW"),
                        abs_tol=1e-10, rel_tol=1e-8)
    values = {"u_b_pu": get(b, "m:u", "p.u."), "angle_b_deg": get(b, "m:phiu", "deg"),
              "p_a_mw": get(branch, "m:P:bus1", "MW"), "q_a_mvar": get(branch, "m:Q:bus1", "Mvar"),
              "i_a_ka": get(branch, "m:I:bus1", "kA"), "loss_mw": loss,
              "loading_pct": get(branch, "c:loading", "%"), "ikss_a_ka": get(fault_a, "m:Ikss", "kA"),
              "ikss_b_ka": get(fault_b, "m:Ikss", "kA")}
    comparisons = events(rows, "comparison")
    assert len(comparisons) == len(values) and {r["quantity"] for r in comparisons} == set(values)
    for r in comparisons:
        k = r["quantity"]
        assert r["pf"] == values[k]
        delta = values[k] - r["reference"]
        tolerance = {"pu": 0.001, "mw": 0.005, "mvar": 0.005, "ka": 0.01}.get(k.split("_")[-1])
        error = abs(delta / r["reference"]) if k.endswith("_ka") else abs(delta)
        assert r["difference"] == delta and r["error"] == error and r["tolerance"] == tolerance
        assert r["within"] == (None if tolerance is None else error <= tolerance)
    return dict(comparisons=comparisons, measured_loss_mw=loss, verified_connections=4,
                within_tolerance=sum(r["within"] is True for r in comparisons),
                without_tolerance=sum(r["within"] is None for r in comparisons))


def check_complete(rows):
    """从回读值独立构造两组外网阻抗。潮流电压不另乘 c。"""
    writes = events(rows, "write")
    assert all(w["matches"] for w in writes)
    def field(key):
        values = {w["readback"] for w in writes if w["key"] == key}
        value, = values
        return value
    prefault = single(rows, "prefault")
    check = single(rows, "complete_check")
    fault, = [r for r in events(rows, "fault") if r["label"] == "complete"]
    assert fault["type_id"] == 0 and fault["options"]["iopt_mde"] == 3
    solves = events(rows, "solve")
    assert len(solves) == 24 and all(s["rc"] == 0 and s["valid"] == 1 and
           not s["risk"] and not s["error_count"] and
           sum(s["warning_categories"].values()) == s["warning_count"] for s in solves)
    assert solves[-2]["kind"] == "lf" and solves[-1]["label"] == "complete"
    assert prefault["valid"] == 1 and solves[-2]["line"] < prefault["line"] < fault["line"] < solves[-1]["line"]
    assert {"完整", "三相", "最大"} <= set(solves[-1]["markers"])
    assert all(x["consistent"] for x in events(rows, "min_max_check"))
    measured = {}
    for m in events(rows, "measurement"):
        if solves[-1]["line"] < m["line"] < check["line"]:
            item = m["fields"]["m:Ikss"]
            assert item["unit"] == "kA" and math.isfinite(item["value"]) and item["value"] > 0
            measured[m["obj"][1]] = item["value"]
    assert measured == check["current_ka"] and measured["AIPF_A"] > measured["AIPF_B"]
    assert check["within"] == (23.86 <= measured["AIPF_A"] <= 26.24)
    un, sn, rx = field("uknom"), field("snss"), field("rntxn")
    u = {name: v["m:u"]*un for name, v in prefault["voltage"].items()}
    line = complex(field("rline"), field("xline")) * field("dline")
    load = u["AIPF_B"]**2 / complex(field("plini"), -field("qlini"))
    cases = {}
    for name, multiplier in [("c_Un2_S", field("cmax")), ("Un2_S", 1.0)]:
        source_z = multiplier*un**2/sn * complex(rx, 1)/math.hypot(rx, 1)
        z = {"AIPF_A": 1/(1/source_z + 1/(line+load)), "AIPF_B": 1/(1/(source_z+line) + 1/load)}
        ka = {bus: u[bus]/math.sqrt(3)/abs(z[bus]) for bus in u}
        cases[name] = dict(source_ohm=abs(source_z), predicted_ka=ka,
                           pf_minus_predicted_ka={k: measured[k]-ka[k] for k in u})
    return dict(prefault_kv=u, pf_ka=measured, interval_ka=check["interval_ka"], within=check["within"],
                load_ohm=[load.real, load.imag], line_ohm=[line.real, line.imag], hypotheses=cases,
                closer_by_bus={k: min(cases, key=lambda m: abs(cases[m]["pf_minus_predicted_ka"][k])) for k in u})


def check_method(rows):
    request, write, readback, window, current, restore, final = [
        single(rows, key) for key in ("invalid_request", "invalid_write_time", "invalid_readback",
        "invalid_window", "invalid_results", "invalid_restore", "restoration_check")]
    assert request["key"] == write["key"] == restore["key"] == "iopt_mde"
    assert request["before"] == restore["restored"] == 1 and request["requested"] == write["requested"] == 99
    assert write["start_ms"] <= write["end_ms"] <= readback["start_ms"] <= readback["end_ms"]
    assert "failure" in readback or readback["readback"] is not None
    if window["error_count"]:
        assert write["start_ms"]-1000 <= window["observed_ms"] <= write["end_ms"]+1000
    baseline, test, recovery = [x for x in events(rows, "solve") if x["kind"] == "sc"]
    assert baseline["line"] < request["line"] < write["line"] < readback["line"] < test["line"]
    assert test["line"] < current["line"] < restore["line"] < recovery["line"] < final["line"]
    assert all(x["valid"] == 1 and x["rc"] == x["error_count"] == 0 for x in events(rows, "solve"))
    assert {"IEC", "60909", "三相", "最大"} <= set(recovery["markers"])
    assert current["type_id"] == single(rows, "invalid_after_solve")["type_id"]
    for start, stop, expected in [(test, current, current["ka"]), (recovery, final, final["current_ka"])]:
        measured = {}
        for x in events(rows, "measurement"):
            if start["line"] < x["line"] < stop["line"]:
                v = x["fields"]["m:Ikss"]
                assert v["unit"] == "kA" and math.isfinite(v["value"]) and v["value"] > 0
                measured[x["obj"][1]] = v["value"]
        assert measured == expected
    refs = {"AIPF_A": 26.2432, "AIPF_B": 11.7887}
    pct = {k: (final["current_ka"][k]-v)/v*100 for k, v in refs.items()}
    assert final["within_one_pct"] and all(abs(d) <= 1 for d in pct.values())
    return dict(write_exception=write.get("failure", {}).get("exception"), readback=readback["readback"],
                current_ka=current["ka"], restored=restore["restored"], restored_ka=final["current_ka"],
                relative_pct=pct, within_one_pct=final["within_one_pct"])


def check_currents(rows):
    cases = {x["label"]: x for x in events(rows, "fault_results")}
    assert len(cases) == len(events(rows, "fault_results")) == 16
    assert all(w["matches"] for w in events(rows, "write"))
    assert all(s["rc"] == 0 and s["valid"] == 1 and not s["error_count"] for s in events(rows, "solve"))
    refs = events(rows, "reference")
    assert len(refs) == 44
    for i, token in enumerate(("3psc", "spgf", "2psc", "2pgf")):
        for prefix in ("max", "min", "min20", "min80"):
            row = cases[prefix+"-"+token]
            assert row["type_id"] == i
            if i == 3:
                assert row["quantity"] == "3I0"
            for bus, v in row["current_ka"].items():
                assert 0 < v <= cases["max-"+token]["current_ka"][bus]
        assert cases["min-"+token]["current_ka"] == cases["min80-"+token]["current_ka"]
    for x in refs:
        bus = "AIPF_A" if x["reference_row"].endswith("_a") else "AIPF_B"
        v = cases[x["label"]]["current_ka"][bus]
        error = (v-x["reference_ka"])/x["reference_ka"]
        assert v == x["actual_ka"] and x["relative_pct"] == 100*error and x["analyze"] == (abs(error) >= .01)
    return dict(cases=len(cases), default_equals_80=True, comparisons=len(refs),
                differences_at_least_one_pct=[x for x in refs if x["analyze"]])


def check_units(rows):
    expected = [("display-M", False, "MW", 3), ("internal-M", True, "MW", 3),
                ("display-k", False, "kW", 3000), ("internal-k", True, "MW", 3),
                ("after-internal-write", False, "kW", 3000), ("restored", False, "MW", 3)]
    samples = events(rows, "snapshot")
    assert [(x["label"], x["internal"], x["power"]["unit"], x["power"]["value"])
            for x in samples] == expected
    assert all(x["length"]["unit"] == "km" and x["length"]["value"] == 2 for x in samples)
    assert [x["readback"] for x in events(rows, "write") if x["key"] == "cspqexp"] == ["k", "M"]
    assert all(x["matches"] for x in events(rows, "write"))
    assert all(x["requested"] == x["readback"] for x in events(rows, "mode"))
    assert single(rows, "project_after")["fields"]["cspqexp"]["value"] == "M"
    flow = single(rows, "solve")
    assert flow["line"] > samples[-1]["line"] and flow["valid"] == 1 and flow["rc"] == flow["error_count"] == 0
    return samples


def check_series(rows):
    begin, end = single(rows, "series_begin"), single(rows, "series_end")
    solves, voltages = events(rows, "solve"), events(rows, "measurement")
    assert len(solves) == len(voltages) == begin["planned"] == end["completed"] == 100
    assert end["failed"] == end["unevaluated"] == 0
    samples = []
    for i, (solve, measurement) in enumerate(zip(solves, voltages), 1):
        assert solve["pid"] == measurement["pid"] == begin["pid"] == end["pid"]
        assert solve["label"] == str(i) and solve["kind"] == "lf" and solve["elapsed_s"] > 0
        assert solve["rc"] == solve["error_count"] == 0 and solve["valid"] == 1
        assert begin["line"] < solve["line"] < measurement["line"] < end["line"]
        assert measurement["obj"] == ["ElmTerm", "AIPF_B"]
        v = measurement["fields"]["m:u"]
        assert v["unit"] == "p.u." and abs(v["value"] - .99003) <= .001
        samples.append(v["value"])
    assert (min(samples), max(samples)) == (end["min_u_pu"], end["max_u_pu"])
    total = math.fsum(x["elapsed_s"] for x in solves)
    assert total == end["execute_total_s"] and total/len(solves) == end["execute_mean_s"]
    assert end["monitored_total_s"]/len(solves) == end["monitored_mean_s"]
    assert end["working_set_bytes"]-begin["working_set_bytes"] == end["delta_bytes"]
    return dict(begin=begin, end=end)


def check_inventory(folder, rows, suffix):
    if suffix == "close":
        assert len(events(rows, "previous_diagnostics")) == 2 and single(rows, "cleanup")["removed"]
        comparison = single(rows, "comparison")
        assert comparison["reopened"] == comparison["baseline"] == digest(b"")
        return dict(verified=comparison)
    workers = trace_check(folder, rows)
    inventory = events(rows, "inventory")
    if suffix == "verify":
        check = single(rows, "recheck")
        assert check["same_hash"] and check["no_active_project"] and workers[-1]["exit_code"] == 0
        assert check["projects"] == check["containers"] == check["entries"] == check["hidden"] == 0
        assert len(inventory) == 1 and inventory[0]["sorted_names_sha256"] == digest(b"")
        assert single(rows, "inspection_complete")["workspace_retained"]
    else:
        assert [x["count"] for x in inventory] == ([0, 1, 0] if suffix else [0, 1, 0, 0])
        for r in inventory:
            assert r["sorted_names_sha256"] == digest(b"AIPF_T00_TMP" if r["count"] else b"")
        assert single(rows, "created")["identity_verified"] and single(rows, "delete")["rc"] == 0
        if suffix == "folders":
            initial, deleted, after = events(rows, "recycle")
            assert initial["entries"] == 0 and deleted["target_matches"] == 1 and deleted["deleted_flags"] == [1]
            assert deleted["containers"][0]["depth"] == 1 and after["containers"][0]["depth"] == 3
            assert after["entries"] == 1 and workers[-1]["exit_code"] == 1 and single(rows, "halt")["workspace_retained"]
        else:
            assert single(rows, "cleanup")["removed"] and all(x["found"] for x in events(rows, "class_probe"))
    return dict(workers=workers, inventory=inventory, recycle=events(rows, "recycle"),
                recheck=events(rows, "recheck"), halt=events(rows, "halt"))


def startup_trials(folder, rows, previous):
    trials, starts, exits = (events(rows, key) for key in ("trial", "start", "exit"))
    assert len(trials) == len(starts) == len(exits)
    offset = previous[-1]["exit_observed_ms"] if previous else None
    samples = []
    for trial, start, end in zip(trials, starts, exits):
        group, label = trial["group"], trial["label"]
        assert label == start["label"] == end["label"] == f"{group.lower()}-{trial['index']:02d}"
        assert trial["occupancy_checked"] and trial["exclusive_check"] == (group == "B")
        assert trial["launcher"] == ("subprocess" if group == "C" else "multiprocessing")
        if group == "B":
            wait = rows[trial["line"]-2]
            assert wait["event"] == "logs_available" and wait["files"] > 0
        else:
            wait = {}
        block = rows[start["line"]-1:end["line"]]
        assert single(block, "diagnostics")["faulthandler"]
        assert single(block, "worker_exit")["exit_code"] == end["exit_code"]
        assert single(block, "launch")["arguments"] == [None, None, '/general.workspacedirectory "<WORKSPACE>"']
        with (folder / start["calls"]).open(encoding="utf-8") as stream:
            trace = list(csv.DictReader(stream, delimiter="\t"))
        returned = end["phase"] == "returned"
        methods = ["import powerfactory", "GetApplicationExt"] + (["release"] if returned else [])
        assert [t["method"] for t in trace] == methods
        begin, finish = (int(trace[1][key]) for key in ("start_unix_ms", "end_unix_ms"))
        assert end["spawn_ms"] <= begin <= finish <= end["exit_observed_ms"]
        assert offset is None or offset <= end["spawn_ms"]
        wall = None if offset is None else end["spawn_ms"]-offset
        offset = end["exit_observed_ms"]
        pause = bool(previous and not samples)
        intervals = [x for x in events(rows, "interval") if x["label"] == label]
        if intervals:
            interval, = intervals
            assert interval["previous_exit_to_spawn_ms"] == wall and interval.get("after_pause", False) == pause
        else:
            assert events(rows, "halt") and end == exits[-1]
        timeout = events(block, "timeout")
        if timeout:
            assert len(timeout) == 1 and timeout[0]["method"] == "release" and timeout[0]["limit_s"] == 120
            assert trace[-1]["end_source"] == "exit_observed" and end["exit_code"] == -15
        if returned:
            assert trace[1]["end_source"] == "worker"
            assert math.isfinite(end["call_s"]) and end["call_s"] > 0
            assert any(x["method"] == "GetApplicationExt" and x["seconds"] == end["call_s"]
                       for x in events(block, "end"))
            assert end["done"] or timeout
        else:
            assert end["phase"] == "starting" and end["exit_code"] and end["call_s"] is None
            assert trace[1]["end_source"] == "exit_observed" and not end["done"]
        log = end["workspace_log"]
        timestamps = log["timestamps"]
        assert log["lines"] == len(timestamps) and timestamps == sorted(timestamps)
        if timestamps:
            assert (log["first"], log["last"]) == (timestamps[0], timestamps[-1])
        # 只用启动调用内的时间戳，避免把释放期间的心跳计入启动间隔。
        times = [round(datetime.fromisoformat(t).timestamp()*1000) for t in timestamps]
        times = [x for x in times if begin <= x <= finish]
        gaps = [b-a for a, b in zip(times, times[1:])]
        samples.append(dict(label=label, group=group, worker=end["worker"], line=end["line"],
                            exit_code=end["exit_code"], exit_observed_ms=offset, after_pause=pause,
                            previous_exit_to_spawn_ms=wall, wait_for_logs_s=wait.get("wait_s"),
                            call_s=end["call_s"], begin_to_exit_s=end["begin_to_exit_s"],
                            release_timeout=bool(timeout), warning_count=log["warning_count"],
                            startup_log_lines=len(times), return_observed=returned,
                            to_first_log_ms=times[0]-begin if times else None,
                            longest_gap_ms=max(gaps) if gaps else None,
                            gap_after_row=gaps.index(max(gaps))+1 if gaps else None,
                            last_log_to_return_ms=finish-times[-1] if returned and times else None))
    return samples


def startup_summary(samples, rows):
    assert [x["label"] for x in samples] == [f"{g}-{i:02d}" for g in "abc" for i in range(1, 11)]
    assert len(events(rows, "group_summary")) == 3 and single(rows, "cleanup")["removed"]
    result = []
    for summary in events(rows, "group_summary") + [single(rows, "summary")]:
        group = summary["group"]
        batch = [x for x in samples if x["group"] in group]
        times = [x["call_s"] for x in batch if x["return_observed"]]
        normal = [x["call_s"] for x in batch if not x["exit_code"]]
        codes = Counter(str(x["exit_code"]) for x in batch)
        assert summary["attempts"] == len(batch) and summary["exit_codes"] == codes
        assert summary["starts_returned"] == len(times) and summary["startup_crashes"] == len(batch)-len(times)
        assert summary["normal_exits"] == len(normal) and summary["abnormal_exits"] == len(batch)-len(normal)
        assert summary["mean_start_s"] == mean(times) and summary["mean_normal_s"] == mean(normal)
        assert summary["release_timeouts"] == sum(x["release_timeout"] for x in batch)
        result.append(dict(summary, min_start_s=min(times), max_start_s=max(times),
                           warnings=sum(x["warning_count"] for x in batch),
                           pauses=sum(x["after_pause"] for x in batch)))
    assert [x["group"] for x in result] == ["A", "B", "C", "ABC"]
    return result


def startup_gaps(samples):
    """按本轮观察到的间隔分段描述，不用分段筛选计算样本。"""
    bands = []
    for lo, hi in [(0, 10000), (10000, 15000), (15000, math.inf)]:
        batch = [x for x in samples if x["longest_gap_ms"] is not None and lo <= x["longest_gap_ms"] < hi]
        if batch:
            entry = dict(count=len(batch), groups=Counter(x["group"] for x in batch),
                         labels=[x["label"] for x in batch])
            for key in ("longest_gap_ms", "call_s", "to_first_log_ms", "last_log_to_return_ms"):
                values = [x[key] for x in batch if x[key] is not None]
                entry[key] = [min(values), max(values)] if values else None
            bands.append(entry)
    return dict(bands=bands, longest_after=Counter(x["gap_after_row"] for x in samples),
                startup_log_counts=Counter(x["startup_log_lines"] for x in samples))


def archive(n, stages):
    folder = root / f"experiments/E-{n:02d}"
    dest = root / f"ft/FT-T00-{n+1:03d}"
    (dest / "output").mkdir(parents=True, exist_ok=True)
    results, log, samples = [], [], []
    for suffix, rev in stages:
        file = folder / ("output" + ("-" + suffix if suffix else "") + ".txt")
        rows = read(file)
        content = file.read_text(encoding="utf-8")
        record = dict(file=file.name, revision=rev, lines=[len(log)+1, len(log)+len(rows)],
                      sha256_lf=digest(content.encode("utf-8")))
        log.extend(content.splitlines(keepends=True))
        if n == 7:
            index, catalog, manual = (single(rows, x) for x in ("index", "catalog", "manual"))
            assert index["outside_repo"] and manual["searchable"] and manual["pages"] > 0
            assert sum(x[3] for x in catalog["builds"]) == catalog["rows"]
            assert all(re.fullmatch("[0-9a-f]{64}", x["sha256"]) for x in [catalog, manual])
            record.update(index=index, catalog=catalog, manual=manual)
        elif n == 10:
            record.update(check_inventory(folder, rows, suffix))
        elif n == 11:
            record["workers"] = trace_check(folder, rows)
            record["trials"] = startup_trials(folder, rows, samples)
            samples.extend(record["trials"])
            if events(rows, "halt"):
                assert single(rows, "halt")["workspace_retained"]
                record["halt"] = single(rows, "halt")["line"]
            else:
                record["summary"] = startup_summary(samples, rows)
                record["startup_gaps"] = startup_gaps(samples)
        elif suffix in ("retire", "close"):
            record["diagnostic"] = single(rows, "previous_diagnostics")
            assert single(rows, "cleanup")["removed"]
        elif n == 6 and suffix == "recover":
            record["diagnostic"] = events(rows, "previous_diagnostics")
            assert len(events(rows, "cleanup")) == 2 and all(x["removed"] for x in events(rows, "cleanup"))
        elif n == 6 and suffix in ("lf", "pair", "options", ""):
            record["halt"] = single(rows, "halt")["line"]
            if suffix != "pair":
                record["workers"] = trace_check(folder, rows)
            else:
                assert not events(rows, "exit") and events(rows, "done")
                record["exit_code_missing"] = True
                repeated = read(folder / "output-repeat.txt")
                for event, key in (("fault_results", "current_ka"), ("unbalanced_results", "buses"),
                                   ("line_inputs", "fields"), ("source_inputs", "fields")):
                    assert [r[key] for r in events(rows, event)] == [r[key] for r in events(repeated, event)]
        elif suffix == "inspect" and n == 5:
            record["halt"] = single(rows, "halt")["line"]
        else:
            assert single(rows, "cleanup")["removed"]
            record["workers"] = trace_check(folder, rows)
            if n == 8 and not suffix:
                record["snapshots"] = check_units(rows)
            if n == 9:
                record["series"] = check_series(rows)
            if n == 5 and not suffix:
                record.update(check_e05(rows))
            if n == 6 and suffix == "complete":
                record["complete"] = check_complete(rows)
            if n == 6 and suffix == "method":
                record["method"] = check_method(rows)
            if n == 6 and suffix == "currents":
                record["currents"] = check_currents(rows)
            if n == 6 and suffix == "modes":
                assert len(events(rows, "trial_result")) == len(events(rows, "solve")) == 19
                assert all(w["matches"] for w in events(rows, "write"))
                assert all(s["rc"] == 0 and s["valid"] == 1 and not s["error_count"] for s in events(rows, "solve"))
        script = suffix if suffix in ("retire", "recover", "close", "verify") else "script"
        scripts = [f"{folder.name}/{script}.py"]
        if n != 7:
            scripts.extend(["probe.py", "session.py"])
        if n in (5, 6, 8, 9, 13):
            scripts.append("network.py")
        if n == 6 and suffix == "retire":
            scripts.append("E-06/recover.py")
        if n == 10 and suffix == "verify":
            scripts.append("E-10/script.py")
        if n == 11:
            scripts.append("E-11/direct.py")
        if suffix in ("close", "verify"):
            scripts.extend(["archive.py", "collect.py"])
        record["source_sha256"] = {k: digest(source(rev, k)) for k in scripts}
        results.append(record)
    (dest / "log.txt").write_text("".join(log), encoding="utf-8", newline="\n")
    (dest / "output/summary.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8", newline="\n")
    print(folder.name, [(r["file"], r["lines"]) for r in results])


if __name__ == "__main__":
    if not __debug__:
        sys.exit("请启用 Python 断言")
    archive(5, [("inspect", "02613ba"), ("grid", "d2c0951"), ("retire", "1c28c67"),
                ("fields", "1c28c67"), ("", "f940097")])
    archive(6, [("defaults", "261a526"), ("lf", "261a526"), ("pair", "7e75d2d"),
                ("repeat", "a454d38"), ("recover", "a454d38"), ("modes", "a454d38"),
                ("currents", "c7e5b74"), ("options", "41564fd"), ("complete", "61307bf"),
                ("retire", "f342d78"), ("", "45d9ab4"), ("method", "d2227d5"), ("close", "836b203")])
    archive(7, [("", "836b203")])
    archive(8, [("inspect", "9f4567f"), ("", "7c12ae0")])
    archive(9, [("", "7c12ae0")])
    archive(10, [("", "c401f78"), ("folders", "23bd88f"), ("verify", "a6181f6"), ("close", "2135e11")])
    archive(11, [("", "5e35097"), ("resume", "20d303d"), ("continue", "2f12f0e"), ("next", "6affe8e")])
