"""仅用于清理首次中止的 E-05 专用实验库，不加载 PF。"""
from collections import Counter
from datetime import datetime
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import session as s


def main():
    folder = Path(__file__).resolve().parent
    db = s.p.ROOT / "workspace" / "E-05-inspect"
    rows = [json.loads(line) for line in (folder / "output-inspect.txt").read_text(encoding="utf-8").splitlines()]
    s.check(rows[0]["workspace"] == db.name and rows[0]["initially_empty"]
            and rows[2]["worker"] == 41404 and rows[-1]["workspace_retained"], "首次盘点记录不符")
    s.check(db.resolve(strict=True) == db and not db.is_junction() and not db.is_symlink()
            and not db.parent.is_junction() and not db.parent.is_symlink(), "隔离库路径异常")
    files = list(db.rglob("*"))
    s.check(all(not f.is_symlink() and not f.is_junction() for f in files)
            and Counter(f.suffix for f in files if f.is_file()) == {".log": 2, ".bn": 1, ".txt": 1},
            "首次盘点库文件集合有变化")
    with (folder / "output-retire.txt").open("x", encoding="utf-8", newline="\n") as s.p._log:
        s.preflight()
        s.wait_logs(db)
        summary = s.logs(db, 41404)
        event = s.windows_event(41404, datetime.fromisoformat(rows[2]["at"]),
                                datetime.fromisoformat("2026-12-19T20:16:35+08:00"))
        s.emit("previous_diagnostics", workspace=db.name, worker=41404, windows_event=event,
               workspace_log=summary, faulthandler_counts=s.fault_counts(folder / "stderr-inspect-1.txt"),
               attribution="修订前未采集逐调用时间，无法回溯到唯一调用")
        s.check(summary["lines"] == 23 and summary["warning_count"] == 8 and not any(event.values())
                and all(not w["stop"] and w["category"] == "图层辅助模块长度断言"
                        for w in summary["warnings"]), "原始证据有变化")
        s.p.cleanup(db)


if __name__ == "__main__":
    main()
