"""仅复核停止点 1 的已有记录；不导入 PF。行号指向各实验 output.txt。"""
from datetime import datetime
import json
from pathlib import Path
import statistics

root = Path(__file__).resolve().parents[1]


def read(path):
    return [dict(json.loads(s), line=i) for i, s in
            enumerate(path.read_text(encoding="utf-8").splitlines(), 1)]


def events(rows, event):
    return [r for r in rows if r["event"] == event]


def single(rows, event):
    row, = events(rows, event)
    return row


def launches(rows, kind):
    results = []
    for header in events(rows, "preflight"):
        if header["sample"] != kind:
            continue
        index = header["line"]
        tail = rows[index:]
        end = next(r["line"] for r in tail if r["event"] == "exit")
        sample = rows[index:end]
        worker = sample[-1]["worker"]
        assert all(r["pid"] == worker for r in sample[:-1])
        timings = [r for r in sample if r.get("method") == "GetApplicationExt"
                   and r["event"] in ("end", "exception")]
        assert len(timings) <= 1
        result = {"lines": [index, end], "worker": worker, "params": header["params"],
                  "exit_code": sample[-1]["exit_code"],
                  "call_s": timings[0]["seconds"] if timings else None}
        if events(sample, "connected"):
            location = single(sample, "location")
            assert location["workspace_matches"] and location["installation_matches"]
            assert result["exit_code"] == 0 and timings[0]["event"] == "end"
            result.update(status="connected", working_set_bytes=location["working_set_bytes"])
        elif events(sample, "occupied"):
            assert single(sample, "occupied")["code"] == 4002
            result.update(status="occupied", error=4002)
        else:
            assert result["exit_code"] != 0 and not timings
            result.update(status="abnormal_exit", hex_exit=hex(result["exit_code"]))
        if kind == "create":
            name = header["params"][0]
            persisted, = [r for r in events(rows, "persistence") if r["name"] == name]
            result["recheck_line"] = persisted["line"]
            result["present_on_recheck"] = persisted["present"]
            if result["status"] == "connected":
                project = single(sample, "project")
                active = single(sample, "activated")
                assert project["requested"] == project["readback"] == name == active["name"]
                assert active["rc"] == 0 and active["active_matches"]
                assert single(sample, "deactivated")["inactive"]
                result["active_working_set_bytes"] = active["working_set_bytes"]
                result["persistent"] = persisted["present"]
            else:
                assert not events(sample, "project")
                result["persistent"] = None
            if persisted["present"]:
                deleted, = [r for r in events(rows, "delete") if r["name"] == name]
                assert deleted["rc"] == 0 and deleted["absent"]
                result["deleted_line"] = deleted["line"]
        results.append(result)
    return results


def summarize(n, rows, folder):
    if n == 1:
        samples = launches(rows, "start")
        assert [r["params"] for r in samples] == [[i] for i in range(1, 6)]
        assert len({r["worker"] for r in samples}) == len(samples)
        times = [r["call_s"] for r in samples if r["status"] == "connected"]
        recovery = read(folder / "recovery.txt")
        assert len(events(recovery, "cleanup")) == 2 and all(r["removed"] for r in events(recovery, "cleanup"))
        return dict(attempts=len(samples), successes=len(times), mean_success_s=statistics.mean(times),
                    samples=samples, independent_recovery=launches(recovery, "start"))
    if n == 2:
        samples = launches(rows, "create")
        assert sorted(s["params"][0] for s in samples) == sorted(
            f"AIPF_T00_{phase}_{mode}_{i}" for phase in ("closed", "open")
            for mode in ("normal", "memory") for i in (1, 2))
        assert len({r["ProcessId"] for r in events(rows, "gui_verified")}) == 1
        assert all(r["db_argument_matches"] and r["visible"] for r in events(rows, "gui_verified"))
        return dict(attempts=len(samples), samples=samples, halts=events(rows, "halt"))
    if n == 3:
        rejected = events(rows, "same_process_rejected")
        initial = [r for r in events(rows, "acquired") if r["stage"] == "initial"]
        new = [r for r in events(rows, "acquired") if r["stage"] == "new_process"]
        assert len(initial) == len(rejected) == len(new) == 3
        assert len(events(rows, "exit")) == 6
        for i, (a, b, c) in enumerate(zip(initial, rejected, new), 1):
            assert a["trial"] == b["trial"] == c["trial"] == i
            assert a["pid"] == b["pid"] != c["pid"] and b["code"] == 7000
            assert single([r for r in rows if r.get("worker") == b["pid"]], "exit")["line"] < c["line"]
        return dict(same_process=rejected, new_process=new)
    targets = events(rows, "target")
    disconnects = [r for r in rows if r.get("exception") == "BrokenPipeError"]
    recovered = events(rows, "reconnected")
    assert len(targets) == len(disconnects) == len(recovered) == 2
    for i, (a, b, c) in enumerate(zip(targets, disconnects, recovered), 1):
        assert a["call_pending"] and a["pf_in_worker"] and a["line"] < b["line"] < c["line"]
        assert c["trial"] == i and a["worker"] != c["pid"]
    delta = datetime.fromisoformat(disconnects[0]["at"]) - datetime.fromisoformat(targets[0]["at"])
    assert single(rows, "cleanup")["removed"]
    return dict(targets=targets, disconnects=disconnects, reconnected=recovered,
                first_target_to_exception_ms=delta.total_seconds()*1000,
                second_disconnect_ms=disconnects[1]["observed_s"]*1000,
                second_termination=single(rows, "terminated"))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("请启用 Python 断言")
    for n in range(5):
        folder = root / f"experiments/E-{n:02d}"
        source = folder / "output.txt"
        rows = read(source)
        if n in (0, 4):
            assert single(rows, "cleanup")["removed"]
        for r in events(rows, "exit"):
            before = events(rows[:r["line"]], "preflight")[-1]
            assert r["engines"] == before["engines"] and not r.get("python_engines")
            if before["engines"]:
                assert n == 2 and before["params"][-1] is True
        if n in (2, 3):
            assert json.loads((folder / "cleanup.json").read_text())["removed"]
        dest = root / f"ft/FT-T00-{n+1:03d}"
        (dest / "output").mkdir(parents=True, exist_ok=True)
        result = (dest / "output/summary.json")
        if n:
            summary = summarize(n, rows, folder)
            result.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        else:
            assert single(rows, "startup")["license"]["script_start"]
            assert single(rows, "location")["workspace_matches"]
            result.write_bytes((root / "env.json").read_bytes())
        (dest / "log.txt").write_bytes(source.read_bytes())
        print(folder.name, len(rows), "rows")
