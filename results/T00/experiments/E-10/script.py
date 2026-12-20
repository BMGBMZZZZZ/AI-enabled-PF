"""E-10 专用空库，工程集合只记录数量和名称摘要。"""
import hashlib
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import session as s
from session import call, check, emit

NAME = "AIPF_T00_TMP"


def inventory(user, phase):
    start = time.perf_counter()
    pending, projects, folders = [user], [], 0
    while pending:
        parent = pending.pop()
        projects.extend(call(parent, "GetContents", "*.IntPrj", 0))
        pending.extend(call(parent, "GetContents", "*.IntFolder", 0))
        folders += 1
    elapsed = time.perf_counter() - start
    names = sorted(call(obj, "GetAttribute", "loc_name") for obj in projects)
    fingerprint = hashlib.sha256("".join(names).encode("utf-8")).hexdigest()
    emit("inventory", phase=phase, folders_including_user=folders, count=len(names),
         sorted_names_sha256=fingerprint, listing_s=elapsed, with_hash_s=time.perf_counter()-start)
    return projects, fingerprint


def recycle(user, phase):
    bins = call(user, "GetContents", "*.IntRecycle", 0)
    items = [x for folder in bins for x in call(folder, "GetContents", "*.*", 0)]
    targets = [x for x in items if call(x, "GetClassName") == "IntPrj" and
               call(x, "GetAttribute", "loc_name") == NAME]
    emit("recycle", phase=phase, bins=len(bins), entries=len(items), target_matches=len(targets))
    return len(bins), len(items), len(targets)


def run(app, pf):
    user = call(app, "GetCurrentUser")
    check(call(user, "GetClassName") == "IntUser", "当前用户对象类型不符")
    projects, before = inventory(user, "before")
    check(not projects and call(app, "GetActiveProject") is None, "工作库不是预期的空库")
    initial = recycle(user, "before")
    check(initial[1] == 0, "回收站已有内容")
    project = call(user, "CreateObject", "IntPrj", NAME)
    seen, _ = inventory(user, "created")
    matches = (project is not None and seen == [project] and call(project, "GetParent") == user
               and call(project, "GetClassName") == "IntPrj" and call(project, "GetAttribute", "loc_name") == NAME)
    emit("created", identity_verified=matches, active=call(app, "GetActiveProject") is not None)
    check(matches and call(app, "GetActiveProject") is None, "临时工程身份或状态异常")
    rc = call(project, "Delete")
    emit("delete", rc=rc)
    check(rc == 0, "临时工程删除失败")
    removed, interim = inventory(user, "deleted")
    check(not removed and interim == before, "删除后工程集合不一致")
    deleted = recycle(user, "deleted")
    # 仅在回收站确实从空变为只含本次工程时，才允许调用整个回收站的清理接口。
    if deleted == (1, 1, 1):
        call(app, "ClearRecycleBin")
        cleared = recycle(user, "cleared")
        check(cleared[1] == 0, "清空后仍有内容")
        emit("purge", verified=True)
    else:
        emit("purge", verified=False, reason="未看到唯一直接子项，保留至工作库整体清理")
    final, after = inventory(user, "after")
    emit("comparison", same_count=len(final) == len(projects), same_hash=before == after)
    check(not final and before == after, "操作前后工程集合不同")
    # 本机索引的候选类仅查描述及类 ID 有效性，不创建元件，也不保存内部数字 ID。
    for cls in ("ElmTr2", "ElmTr3", "ElmAsm", "ElmSym", "ElmGenstat", "ElmShnt", "ElmCoup",
                "StaSwitch", "ElmLod", "ComPfdexport", "ComPfdimport", "IntRecycle", "IntFolder"):
        found = call(app, "GetClassId", cls) > 0
        emit("class_probe", cls=cls, found=found, description=call(app, "GetClassDescription", cls) if found else None)


if __name__ == "__main__":
    with s.run(__file__) as db:
        s.sample(db, "inventory", run)
