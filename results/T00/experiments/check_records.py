"""停止点 2 离线检查：按原始进程记录清点诊断文件，保留历史缺口。"""
from collections import Counter
import csv
import json
import re
import sys

from archive import digest, events, read, root, single, trace_check


def diagnostics(folder):
    rows = [dict(row, file=path.name) for path in sorted(folder.glob("output*.txt")) for row in read(path)]
    starts = events(rows, "start")
    exits = events(rows, "exit")
    details = []
    traces = set()
    assert len(starts) == len(events(rows, "diagnostics"))
    for start in starts:
        worker = start["worker"]
        current = [r for r in rows if r["file"] == start["file"]]
        diag, = [r for r in events(current, "diagnostics") if r["pid"] == worker]
        assert diag["faulthandler"]
        stderr = (folder / start["stderr"]).read_bytes()
        counts = Counter(x.decode() for x in re.findall(rb"Windows fatal exception:\s*(?:code )?([^\r\n]+)", stderr))
        reports = [r for r in events(current, "exit") if r["worker"] == worker]
        if not reports:
            reports = [r for r in events(rows, "previous_diagnostics") if r.get("worker") == worker]
        report, = reports
        assert counts == report.get("faulthandler_counts", report.get("stderr_counts"))
        status = report.get("exit_code")
        log = report["workspace_log"]
        assert all(k in log for k in ("lines", "first", "last"))
        if status != 0:
            assert set(report["windows_event"]) == {"TimeCreated", "ExceptionCode", "ModuleName", "FaultingOffset"}
        trace = folder / ("calls-" + start["label"] + ".tsv")
        if trace.is_file():
            with trace.open(encoding="utf-8") as f:
                calls = list(csv.DictReader(f, delimiter="\t"))
            assert len(calls) == report["calls"] and trace not in traces
            traces.add(trace)
        if status != 0 or not trace.is_file():
            details.append(dict(pid=worker, start=f"{start['file']}:{start['line']}",
                                diagnostics=f"{report['file']}:{report['line']}", exit_code=status,
                                has_call_trace=trace.is_file(), windows_event=report.get("windows_event"),
                                lines=log["lines"], first=log["first"], last=log["last"]))
    assert traces == set(folder.glob("calls-*.tsv"))
    assert len(starts) == len(set(h["stderr"] for h in starts)) == len(list(folder.glob("stderr-*.txt")))
    return dict(experiment=folder.name, workers=len(starts), stderr_files=len(starts), traces=len(traces),
                exit_rows=len(exits), exceptions_or_gaps=details,
                cleanup=[f"{r['file']}:{r['line']}" for r in events(rows, "cleanup") if r["removed"]])


def check_gui():
    folder = root / "experiments/E-12"
    rows = read(folder / "output.txt")
    summary = json.loads((root / "ft/FT-T00-013/output/summary.json").read_text(encoding="utf-8"))
    assert [r["phase"] for r in events(rows, "phase_complete")] == ["prepare", "open", "close"]
    assert not events(rows, "halt")
    gui = single(rows, "gui_closed")
    checks = events(rows, "gui_verified")
    assert len(checks) == 3 and not gui["warnings"] and summary["gui"] == gui["verified_pid"]
    assert all(r["ProcessId"] == gui["verified_pid"] and r["visible"] and r["installation"]
               and r["db_argument_matches"] and r["workspace"] == "E-12-gui" and r["log_lines"]
               and not r["warnings"] for r in checks)
    workers = trace_check(folder, rows)
    assert len(workers) == 2 and len({r["worker"] for r in workers}) == 2
    times = []
    for i, (worker, saved, connected, result, done, end) in enumerate(zip(
            workers, summary["workers"], events(rows, "connected"), events(rows, "connection"),
            events(rows, "trial_complete"), events(rows, "exit"), strict=True), 1):
        assert all(saved[k] == v for k, v in worker.items())
        assert result["trial"] == done["trial"] == i and done["gui_unchanged"]
        assert result["pid"] == worker["worker"] == done["worker"] == connected["pid"] == end["worker"]
        assert connected["workspace_matches"] and connected["installation_matches"] and connected["no_project"]
        assert result["mode"] == "normal" and result["workspace"] == "E-12-engine" and result["success"]
        assert done["exit_code"] == 0 and saved["startup_s"] == done["call_s"] == end["call_s"]
        data = (folder / f"stderr-{worker['label']}.txt").read_text(encoding="utf-8")
        assert digest(data.encode()) == saved["stderr_sha256_lf"]
        times.append(done["call_s"])
    assert sum(times)/len(times) == summary["mean_start_s"]
    assert len(events(rows, "cleanup")) == 2 and single(rows, "state_removed")["removed"]


def main():
    if not __debug__:
        sys.exit("请启用 Python 断言")
    records = []
    for n in range(14):
        folder = root / f"experiments/E-{n:02d}"
        ft = root / f"ft/FT-T00-{n+1:03d}"
        assert all((folder / p).is_file() for p in ("script.py", "notes.md", "output.txt"))
        assert all((ft / p).is_file() for p in ("record.md", "input/commands.md", "log.txt", "output/summary.json"))
        if n >= 5:
            records.append(diagnostics(folder))
        if n >= 12:
            log = (ft / "log.txt").read_text(encoding="utf-8")
            assert log == (folder / "output.txt").read_text(encoding="utf-8")
            assert digest(log.encode()) == json.loads((ft / "output/summary.json").read_text(encoding="utf-8"))["sha256_lf"]
    check_gui()
    facts = root / "facts/pf2024-facts.csv"
    assert facts.read_bytes().startswith(b"\xef\xbb\xbf")
    with facts.open(encoding="utf-8-sig", newline="") as f:
        table = list(csv.DictReader(f))
    assert [row["fact_id"] for row in table] == [f"F-{i:03d}" for i in range(1, 141)]
    assert all(len(row) == 10 and row["evidence"] and row["evidence_ref"] and row["pf_name"] for row in table)
    total = {k: sum(r[k] for r in records) for k in ("workers", "stderr_files", "traces", "exit_rows")}
    data = dict(total=total, experiments=records, fact_rows=len(table),
                unresolved=[r["fact_id"] for r in table if r["pf_name"] == "未查到"])
    (root / "diagnostics.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                           encoding="utf-8", newline="\n")
    print(total, data["fact_rows"], data["unresolved"])


if __name__ == "__main__":
    main()
