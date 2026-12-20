"""离线补采 E-06 两次中止的已有诊断；仅独立补测完成并核实后清理两库。"""
from collections import Counter
import csv
from datetime import datetime
import json
from pathlib import Path
import sys

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parent))
import session as s


def rows(stage):
    return [json.loads(line) for line in (folder / f"output-{stage}.txt").read_text(encoding="utf-8").splitlines()]


def capture(stage, pid):
    raw = rows(stage)
    db = s.p.ROOT / "workspace" / ("E-06-" + stage)
    s.check(raw[0]["workspace"] == db.name and raw[0]["initially_empty"] and
            raw[-1]["event"] == "halt" and raw[-1]["workspace_retained"], "原始记录不符")
    s.check(db.resolve(strict=True) == db and all(not p.is_junction() and not p.is_symlink()
            for p in [db.parent, db, *db.rglob("*")]), "工作库路径异常")
    s.check(Counter(p.suffix for p in db.rglob("*") if p.is_file()) == {".log": 2, ".txt": 1, ".bn": 1},
            "隔离库文件范围有变化")
    start, = [r for r in raw if r["event"] == "start"]
    s.check(start["worker"] == pid and start["label"] == stage + "-1", "工作进程身份不符")
    s.wait_logs(db)
    with (folder / start["calls"]).open(encoding="utf-8") as f:
        trace = list(csv.DictReader(f, delimiter="\t"))
    calls = [(r["method"], int(r["start_unix_ms"]), int(r["end_unix_ms"])) for r in trace]
    s.check(all(a <= b for _, a, b in calls) and all(r["end_source"] == "worker" for r in trace),
            "调用时间不全")
    logs = s.logs(db, pid, calls)
    event = s.windows_event(pid, datetime.fromisoformat(start["at"]), datetime.fromisoformat(raw[-1]["at"]))
    codes = [r["exit_code"] for r in raw if r["event"] == "exit"]
    s.emit("previous_diagnostics", workspace=db.name, worker=pid, calls=len(calls), windows_event=event,
           stderr_counts=s.fault_counts(folder / start["stderr"]), exit_code=codes[0] if codes else None,
           workspace_log=logs, exit_code_recorded=bool(codes))
    s.check(not any(event.values()) and logs["lines"] == {"pair": 19, "lf": 16}[stage]
            and all(not w["stop"] and len(w["calls"]) == 1 for w in logs["warnings"]),
            "原始诊断记录存在疑点")
    expected = Counter({"线路零序阻抗采用正序值": 1})
    if stage == "pair":
        expected.update({"线路零序阻抗采用正序值": 1, "压缩包内文件定位": 2})
    s.check(Counter(w["category"] for w in logs["warnings"]) == expected, "告警分类不一致")
    return db


def main():
    with (folder / "output-recover.txt").open("x", encoding="utf-8", newline="\n") as s.p._log:
        s.preflight()
        old = [capture("pair", 27196), capture("lf", 41260)]
        repeat = rows("repeat")
        s.check(repeat[-1]["event"] == "cleanup" and repeat[-1]["removed"]
                and any(r["event"] == "exit" and r["exit_code"] == 0 and r["done"] for r in repeat),
                "补测未正常完成")
        for stage in ("pair", "repeat"):
            records = rows(stage)
            solves = [r for r in records if r["event"] == "solve"]
            s.check([(r["label"], r["kind"]) for r in solves] ==
                    [(label, kind) for label in ("zero", "specified") for kind in ("lf", "sc")],
                    "对照顺序不符")
            s.check(all(r["rc"] == 0 and r["valid"] and not r["error_count"] and
                        r["warning_count"] == r["zero_warning_count"] == int(r["zero_control"])
                        for r in solves), "有效性或告警计数不符")
            s.check(all(r["matches"] for r in records if r["event"] == "write"), "写入回读差异")
            s.emit("pair_check", stage=stage, solves=len(solves),
                   currents=[r["current_ka"] for r in records if r["event"] == "fault_results"])
        for db in old:
            s.emit("cleanup_target", workspace=db.name)
            s.p.cleanup(db)


if __name__ == "__main__":
    main()
