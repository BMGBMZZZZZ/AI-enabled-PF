"""只在原始记录、重连盘点、进程退出与日志一致时离线清理专用工作库。"""
import csv
from collections import Counter
from pathlib import Path
import sys

folder = Path(__file__).resolve().parent
sys.path[:0] = [str(folder), str(folder.parent)]
import archive as a
import session as s
from session import check, emit

db = s.p.ROOT / "workspace" / "E-10-folders"


def verify():
    check(db.resolve(strict=True) == db and all(not f.is_junction() and not f.is_symlink()
          for f in [db.parent, db, *db.rglob("*")]), "库路径异常")
    check(Counter(f.suffix for f in db.rglob("*") if f.is_file()) == {".log": 3, ".txt": 1, ".bn": 1},
          "隔离库文件范围不符")
    old, new = (a.read(folder / f"output-{name}.txt") for name in ("folders", "verify"))
    for rows, pid, code in [(old, 47768, 1), (new, 14784, 0)]:
        end = a.single(rows, "exit")
        check(end["worker"] == pid and end["exit_code"] == code and a.single(rows, "run")["workspace"] == db.name
              and rows[-1]["workspace_retained"], "样本身份不符")
        with (folder / a.single(rows, "start")["calls"]).open(encoding="utf-8") as f:
            calls = [(r["method"], int(r["start_unix_ms"]), int(r["end_unix_ms"]))
                     for r in csv.DictReader(f, delimiter="\t")]
        check(s.logs(db, pid, calls) == end["workspace_log"] and not end["workspace_log"]["warnings"],
              "工作库日志不符")
        if not code:
            check({x[0] for x in calls} <= {"import powerfactory", "GetApplicationExt", "GetWorkspaceDirectory",
                  "GetInstallationDirectory", "GetCurrentUser", "GetActiveProject", "GetClassName", "GetContents",
                  "GetChildren", "release"}, "复查超出盘点范围")
        emit("previous_diagnostics", workspace=db.name, workers=a.trace_check(folder, rows), log_matches=True)
    prior = a.events(old, "inventory")[0]
    current, result = a.single(new, "inventory"), a.single(new, "recheck")
    check(old[0]["initially_empty"] and a.single(new, "run")["previous_log_matches"] and
          current["count"] == prior["count"] == result["projects"] == 0 and
          current["sorted_names_sha256"] == prior["sorted_names_sha256"] == a.digest(b"") and
          result["same_hash"] and result["no_active_project"] and
          result["containers"] == result["entries"] == result["hidden"] == 0, "复查未确认空库")
    emit("comparison", baseline=prior["sorted_names_sha256"], reopened=current["sorted_names_sha256"],
         **{k: result[k] for k in ("projects", "containers", "entries", "hidden", "no_active_project")})


if __name__ == "__main__":
    if not __debug__:
        sys.exit("需要开启断言")
    with (folder / "output-close.txt").open("x", encoding="utf-8", newline="\n") as s.p._log:
        s.preflight()
        s.wait_logs(db)
        verify()
        emit("cleanup_target", workspace=db.name)
        s.p.cleanup(db)
