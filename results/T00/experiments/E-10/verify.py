"""仅复查上次中止的专用库，不激活工程，不写对象，不清空回收站。"""
from collections import Counter
import csv
import hashlib
from pathlib import Path
import sys
import win32api

folder = Path(__file__).resolve().parent
sys.path[:0] = [str(folder), str(folder.parent)]
import archive as a
import session as s
from session import check, call, emit
from script import NAME, inventory

db = s.p.ROOT / "workspace" / "E-10-folders"


def validate_source():
    old = a.read(folder / "output-folders.txt")
    end = a.single(old, "exit")
    check(old[0]["workspace"] == db.name and old[0]["initially_empty"] and
          end["worker"] == 47768 and end["exit_code"] == 1 and old[-1]["workspace_retained"],
          "上次运行的工作库或进程身份不符")
    check(db.resolve(strict=True) == db and all(not p.is_junction() and not p.is_symlink()
          for p in [db.parent, db, *db.rglob("*")]), "隔离库路径异常")
    check(Counter(p.suffix for p in db.rglob("*") if p.is_file()) == {".log": 2, ".txt": 1, ".bn": 1},
          "隔离库文件范围不符")
    with (folder / a.single(old, "start")["calls"]).open(encoding="utf-8") as f:
        calls = [(r["method"], int(r["start_unix_ms"]), int(r["end_unix_ms"]))
                 for r in csv.DictReader(f, delimiter="\t")]
    check(len(calls) == end["calls"] and s.logs(db, end["worker"], calls) == end["workspace_log"],
          "原始日志或调用数量不符")
    before, created, deleted = a.events(old, "inventory")
    check([r["count"] for r in (before, created, deleted)] == [0, 1, 0] and
          before["sorted_names_sha256"] == deleted["sorted_names_sha256"] == hashlib.sha256(b"").hexdigest()
          and created["sorted_names_sha256"] == hashlib.sha256(NAME.encode()).hexdigest(),
          "原始工程摘要不符")
    return before["sorted_names_sha256"], created["sorted_names_sha256"]


def children(parent, pattern):
    visible = call(parent, "GetContents", pattern, 0)
    all_items = call(parent, "GetChildren", 1, pattern, 0)
    check(all(x in all_items for x in visible), "两种目录查询不一致")
    return all_items, len(all_items) - len(visible)


def inspect(app, pf, baseline, created):
    user = call(app, "GetCurrentUser")
    check(call(user, "GetClassName") == "IntUser", "用户根对象类型异常")
    projects, digest = inventory(user, "reopened")
    pending = [(user, ["IntUser"])]
    entries = containers = hidden = 0
    while pending:
        parent, route = pending.pop()
        for pattern in ("*.IntFolder", "*.IntPrj", "*.IntRecycle"):
            objects, extra = children(parent, pattern)
            hidden += extra
            for obj in objects:
                if pattern == "*.IntFolder":
                    pending.append((obj, route + ["IntFolder"]))
                elif pattern == "*.IntRecycle":
                    containers += 1
                    items, additional = children(obj, "*.*")
                    entries += len(items)
                    hidden += additional
                    emit("container", depth=len(route)-1, parent_classes=route, cls=call(obj, "GetClassName"),
                         parent_matches=call(obj, "GetParent") == parent, entries=len(items))
                    for item in items:
                        cls = call(item, "GetClassName")
                        matches = None
                        if cls == "IntPrj":
                            name = call(item, "GetAttribute", "loc_name")
                            matches = hashlib.sha256(name.encode()).hexdigest() == created and name == NAME
                        emit("entry", cls=cls, parent_matches=call(item, "GetParent") == obj,
                             is_deleted=call(item, "IsDeleted"), matches_created_name_and_hash=matches)
    emit("recheck", projects=len(projects), same_hash=digest == baseline, containers=containers,
         entries=entries, hidden=hidden, no_active_project=call(app, "GetActiveProject") is None)


def main():
    with (folder / "output-verify.txt").open("x", encoding="utf-8", newline="\n") as s.p._log:
        try:
            s.preflight()
            s.wait_logs(db)
            hashes = validate_source()
            version = win32api.GetFileVersionInfo(str(s.p.HOME / "PowerFactory.exe"), "\\")
            hi, lo = version["FileVersionMS"], version["FileVersionLS"]
            pf_version = f"{hi >> 16}.{hi & 65535}.{lo >> 16}.{lo & 65535}"
            emit("run", experiment="E-10", command="python -I -B experiments/E-10/verify.py",
                 workspace=db.name, previous_log_matches=True, timeout_s=s.p.LIMIT,
                 python=sys.version.split()[0], python_bits=64 if sys.maxsize > 2**32 else 32,
                 pf_version=pf_version)
            check(pf_version == "24.0.2.0", "版本不符")
            s.sample(db, "verify", inspect, *hashes)
            emit("inspection_complete", workspace_retained=db.exists())
        except Exception as exc:
            emit("halt", **s.p.error(exc), workspace_retained=db.exists())
            raise


if __name__ == "__main__":
    main()
