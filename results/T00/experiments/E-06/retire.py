"""核对完整法重测与旧样本后，只清理上次中止的隔离库；不加载 PF。"""
from collections import Counter
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recover import folder, rows, s


def main():
    old, new = rows("options"), rows("complete")
    db = s.p.ROOT / "workspace" / "E-06-options"
    start, = [x for x in old if x["event"] == "start"]
    end, = [x for x in old if x["event"] == "exit"]
    s.check(start["worker"] == end["worker"] == 45468 and end["exit_code"] == 1 and
            old[0]["initially_empty"] and old[0]["workspace"] == db.name and old[-1]["workspace_retained"],
            "中止样本身份不符")
    s.check(db.resolve(strict=True) == db and all(not p.is_junction() and not p.is_symlink()
            for p in [db.parent, db, *db.rglob("*")]), "隔离库路径异常")
    s.check(Counter(p.suffix for p in db.rglob("*") if p.is_file()) == {".log": 2, ".txt": 1, ".bn": 1},
            "隔离库文件范围有变化")
    with (folder / start["calls"]).open(encoding="utf-8") as f:
        calls = [(r["method"], int(r["start_unix_ms"]), int(r["end_unix_ms"]))
                 for r in csv.DictReader(f, delimiter="\t")]
    with (folder / "output-retire.txt").open("x", encoding="utf-8", newline="\n") as s.p._log:
        s.preflight()
        s.wait_logs(db)
        log = s.logs(db, start["worker"], calls)
        s.emit("previous_diagnostics", workspace=db.name, worker=start["worker"], calls=len(calls),
               workspace_log=log, windows_event=end["windows_event"], exit_code=end["exit_code"],
               faulthandler_counts=s.fault_counts(folder / start["stderr"]))
        s.check(len(calls) == end["calls"] and log["timestamps"] == end["workspace_log"]["timestamps"]
                and all(not w["stop"] and len(w["calls"]) == 1 for w in log["warnings"])
                and Counter(w["category"] for w in log["warnings"]) ==
                {"压缩包内文件定位": 4, "输出格式占位符不足": 1}, "原库诊断不一致")
        s.check(new[-1]["event"] == "cleanup" and new[-1]["removed"] and
                any(x["event"] == "exit" and x["exit_code"] == 0 and x["done"] for x in new)
                and any(x["event"] == "complete_check" and x["b_less_than_a"] for x in new),
                "新库未完成核对")
        for event, key in (("write", "readback"), ("measurement", "fields"), ("fault_results", "current_ka")):
            original = [r[key] for r in old if r["event"] == event]
            repeat = [r[key] for r in new if r["event"] == event]
            same = bool(original) and original == repeat[:len(original)]
            s.emit("repeat_check", record=event, original=len(original), repeated=len(repeat), same=same)
            s.check(same, "复测与原记录不符")
        s.emit("cleanup_target", workspace=db.name, method="移除中止样本的独立工作库及其中实验工程")
        s.p.cleanup(db)


if __name__ == "__main__":
    main()
