"""依次执行 closed、open、verify；在两个阶段间由项目负责人开、关界面。"""
import json
import os
from pathlib import Path
import shutil
import sys
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import probe as p


def find(user, name):
    p.check(name.startswith("AIPF_T00_"), "工程名不属于本实验")
    items = p.call(user, "GetContents", name + ".IntPrj", 0)
    p.check(len(items) <= 1, "工程名不唯一")
    if items:
        obj = items[0]
        p.check(p.call(obj, "GetClassName") == "IntPrj", "对象类型错误")
        full = p.call(obj, "GetFullName")
        p.check(full.rsplit("\\", 1)[-1] == name + ".IntPrj", "工程名回读不匹配")
        return obj
    return None


def create(db, name, mode, gui_open):
    pf = p.load()
    try:
        app = p.connect(pf, db, mode)
    except pf.ExitError as exc:
        if gui_open and exc.code == 4002:
            p.emit("occupied", name=name, mode=mode, **p.error(exc))
            return
        raise
    user = p.call(app, "GetCurrentUser")
    p.check(find(user, name) is None, "已有同名工程")
    project = p.call(user, "CreateObject", "IntPrj", name)
    p.check(project is not None and find(user, name) == project, "新建工程回读不匹配")
    p.emit("project", requested=name, readback=name, class_verified="IntPrj")
    rc = p.call(project, "Activate")
    rss = p.memory()
    active = p.call(app, "GetActiveProject") == project
    p.emit("activated", name=name, rc=rc, active_matches=active, working_set_bytes=rss)
    p.check(rc == 0 and active, "激活结果不一致")
    rc = p.call(project, "Deactivate")
    inactive = p.call(app, "GetActiveProject") is None
    p.emit("deactivated", name=name, rc=rc, inactive=inactive)
    p.check(rc == 0 and inactive, "停用失败")
    del user, project
    with p.timing("release"):
        del app
        p.gc.collect()


def verify(db, *names):
    pf = p.load()
    app = p.connect(pf, db)
    user = p.call(app, "GetCurrentUser")
    for name in names:
        project = find(user, name)
        p.emit("persistence", name=name, present=project is not None)
        if project is not None:
            rc = p.call(project, "Delete")
            absent = find(user, name) is None
            p.emit("delete", name=name, rc=rc, absent=absent)
            p.check(rc == 0 and absent, "工程清理未通过")
        del project
    del user
    with p.timing("release"):
        del app
        p.gc.collect()


def gui_check(db):
    processes = p.engines()
    p.check(len(processes) == 1, "只允许一个实验界面")
    gui = processes[0]
    p.check(gui["visible"] and gui["installation"], "不是指定安装的可见界面")
    os.environ["AIPF_GUI_DB"] = str(db)
    os.environ["AIPF_GUI_PID"] = str(gui["ProcessId"])
    result = p.powershell("""
        $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$env:AIPF_GUI_PID").CommandLine
        $cmd.TrimEnd().EndsWith('/general.workspacedirectory "' + $env:AIPF_GUI_DB + '"',
                      [System.StringComparison]::OrdinalIgnoreCase)
    """)
    p.check(result == "True", "无法确认界面使用本次实验库")
    p.emit("gui_verified", **gui, db_argument_matches=True)
    return gui


def operate(db, phase, resume=False):
    if phase == "verify":
        p.sample(verify, db, *[f"AIPF_T00_open_{m}_{i}" for m in ("normal", "memory") for i in (1, 2)])
        p.check(not p.engines(), "清理前界面未关闭")
        shutil.rmtree(db)
        p.emit("cleanup", removed=not db.exists())
        return
    gui = gui_check(db) if phase == "open" else None
    if resume:
        # 只接受原计划前两次明确拒绝、第三次已退出且没有返回应用对象的中断点。
        rows = [json.loads(s) for s in Path(p._log.name).read_text(encoding="utf-8").splitlines()]
        prior = [r for r in rows if r["event"] == "preflight" and r["sample"] == "create"
                 and r["params"][-1] is True]
        p.check([r["params"][0] for r in prior] == ["AIPF_T00_open_normal_1", "AIPF_T00_open_normal_2",
                                                  "AIPF_T00_open_memory_1"], "中断位置不匹配")
        p.check(all(r["engines"] == [gui] for r in prior), "界面已改变")
        p.check([r["code"] for r in rows if r["event"] == "occupied"] == [4002, 4002],
                "常规组原始结果不符")
        last = [r for r in rows if r["event"] == "exit"][-1]
        p.check(last["exit_code"] == 0xC0000409 and not any(
            r["pid"] == last["worker"] and r["event"] == "connected" for r in rows), "退出状态不符")
        p.emit("resume", retained_failed_worker=last["worker"])
        p.sample(create, db, "AIPF_T00_open_memory_2", "memory", True, gui=gui)
        p.check(gui_check(db) == gui, "实验界面已变化")
        return
    for mode in ("normal", "memory"):
        for i in (1, 2):
            name = f"AIPF_T00_{phase}_{mode}_{i}"
            p.sample(create, db, name, mode, gui is not None, gui=gui)
            if not gui:
                p.sample(verify, db, name)
            else:
                p.check(gui_check(db) == gui, "实验界面已变化")


def main(phase):
    resume = phase == "resume"
    if resume:
        phase = "open"
    db = p.ROOT / "workspace" / "E-02"
    folder = Path(__file__).resolve().parent
    marker = db.with_suffix(".json")
    if phase == "closed":
        p.check(not marker.exists(), "已有未完成的实验")
        db.mkdir(exist_ok=False, parents=True)
        log = folder / "output.txt"
        if log.exists():
            log = folder / "workspace" / datetime.now().strftime("%Y%m%d-%H%M%S") / "output.txt"
            log.parent.mkdir(parents=True)
    else:
        state = json.loads(marker.read_text(encoding="utf-8"))
        log = (folder / state["log"]).resolve()
        p.check(state["next"] == phase and log.is_relative_to(folder) and log.name == "output.txt"
                and log.is_file() and db.is_dir() and not db.is_junction(), "阶段或工作库不符")
    with log.open("x" if phase == "closed" else "a", encoding="utf-8", newline="\n") as p._log:
        p.emit("run", phase=phase, timeout_s=p.LIMIT, database="workspace/E-02",
               command=f"python -I -B experiments/E-02/script.py {sys.argv[1]}")
        try:
            operate(db, phase, resume)
        except Exception as exc:
            p.emit("halt", **p.error(exc))
            raise
        p.emit("phase_complete", phase=phase)
    if phase == "verify":
        marker.unlink()
    else:
        marker.write_text(json.dumps({"log": log.relative_to(folder).as_posix(),
                                     "next": "open" if phase == "closed" else "verify"}), encoding="utf-8")


if __name__ == "__main__":
    p.check(sys.argv[1:] in (["closed"], ["open"], ["verify"], ["resume"]), "参数：closed / open / verify / resume")
    main(sys.argv[1])
