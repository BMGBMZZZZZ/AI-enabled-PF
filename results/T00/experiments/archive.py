"""停止点 1 之后的离线现场记录。逐进程复核原始文件，不调用 PF。"""
from collections import Counter
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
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
            assert w["calls"] == actual and len(actual) == 1 and not w["stop"]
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


def archive(n, stages):
    folder = root / f"experiments/E-{n:02d}"
    dest = root / f"ft/FT-T00-{n+1:03d}"
    (dest / "output").mkdir(parents=True, exist_ok=True)
    results, log = [], []
    for suffix, rev in stages:
        file = folder / ("output" + ("-" + suffix if suffix else "") + ".txt")
        rows = read(file)
        content = file.read_text(encoding="utf-8")
        record = dict(file=file.name, revision=rev, lines=[len(log)+1, len(log)+len(rows)],
                      sha256_lf=digest(content.encode("utf-8")))
        log.extend(content.splitlines(keepends=True))
        if suffix == "retire":
            record["diagnostic"] = single(rows, "previous_diagnostics")
            assert single(rows, "cleanup")["removed"]
        elif suffix == "inspect" and n == 5:
            record["halt"] = single(rows, "halt")["line"]
        else:
            assert single(rows, "cleanup")["removed"]
            record["workers"] = trace_check(folder, rows)
            if n == 5 and not suffix:
                record.update(check_e05(rows))
            if n == 6 and suffix == "complete":
                record["complete"] = check_complete(rows)
        scripts = [f"{folder.name}/" + ("retire.py" if suffix == "retire" else "script.py"),
                   "probe.py", "session.py", "network.py"]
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
