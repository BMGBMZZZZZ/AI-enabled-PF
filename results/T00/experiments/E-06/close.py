"""新进程复核越界方法的恢复记录，清理原始非法值试验的专用库。"""
import csv
import json
from collections import Counter
from pathlib import Path
import sys

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parent))
import archive as a
import session as s


def main():
    old, new = [a.read(folder / f) for f in ("output.txt", "output-method.txt")]
    end = a.single(old, "exit")
    db = s.p.ROOT / "workspace" / "E-06"
    s.check(old[0]["workspace"] == db.name and old[0]["initially_empty"] and old[-1]["workspace_retained"]
            and end["worker"] == 33248 and end["exit_code"] == 1, "原始试验身份不符")
    s.check(db.resolve(strict=True) == db and all(not p.is_junction() and not p.is_symlink()
            for p in [db.parent, db, *db.rglob("*")]), "工作库路径异常")
    s.check(Counter(p.suffix for p in db.rglob("*") if p.is_file()) == {".log": 2, ".txt": 1, ".bn": 1},
            "旧库文件范围不符")
    with (folder / a.single(old, "start")["calls"]).open(encoding="utf-8") as f:
        calls = [(r["method"], int(r["start_unix_ms"]), int(r["end_unix_ms"]))
                 for r in csv.DictReader(f, delimiter="\t")]
    with (folder / "output-close.txt").open("x", encoding="utf-8", newline="\n") as s.p._log:
        s.preflight()
        s.wait_logs(db)
        log = s.logs(db, end["worker"], calls)
        s.check(json.loads(json.dumps(log)) == end["workspace_log"], "旧库日志发生变化")
        s.emit("previous_diagnostics", workspace=db.name, worker=end["worker"], workspace_log=log,
               calls=len(calls), exit_code=1, windows_event=end["windows_event"])
        workers = a.trace_check(folder, new)
        summary = a.check_method(new)
        s.check(workers[-1]["exit_code"] == 0 and workers[-1]["worker"] != end["worker"]
                and new[-1]["removed"] and summary["within_one_pct"], "方法重测或恢复未确认")
        s.emit("independent_check", workers=workers, **summary)
        s.emit("cleanup_target", workspace=db.name, method="连同首次中止的实验工程删除独立工作库")
        s.p.cleanup(db)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("需要启用断言")
    main()
