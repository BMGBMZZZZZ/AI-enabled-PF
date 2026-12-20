"""E-12 异库共存。界面由负责人启动、登录和正常关闭。"""
import json
import os
from pathlib import Path
import sys

import win32api

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parent))
import session as s
from session import check, emit

base = s.p.ROOT / "workspace"
desktop, engine = base / "E-12-gui", base / "E-12-engine"
state = base / "E-12.json"


def identities():
    result = {}
    for db in (desktop, engine):
        check(db.is_dir() and db.resolve(strict=True) == db and
              all(not x.is_symlink() and not x.is_junction() for x in (db, *db.rglob("*"))),
              "实验库路径异常")
        stat = db.stat()
        check(stat.st_ino and all(f.stat().st_nlink == 1 for f in db.rglob("*") if f.is_file()),
              "实验库文件链接异常")
        result[db.name] = [stat.st_dev, stat.st_ino]
    check(result[desktop.name] != result[engine.name], "两个库未隔离")
    return result


def gui_check():
    processes = s.p.engines()
    check(len(processes) == 1, "只允许一个实验界面")
    gui = processes[0]
    check(gui["visible"] and gui["installation"], "无法确认指定安装的可见界面")
    os.environ["AIPF_GUI_DB"] = str(desktop)
    os.environ["AIPF_GUI_PID"] = str(gui["ProcessId"])
    match = s.p.powershell("""
        $ErrorActionPreference='Stop'
        $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$env:AIPF_GUI_PID").CommandLine
        $cmd.TrimEnd().EndsWith('/general.workspacedirectory "' + $env:AIPF_GUI_DB + '"',
                                [System.StringComparison]::OrdinalIgnoreCase)
    """)
    check(match == "True", "界面启动参数不指向本次专用库")
    log = s.logs(desktop, gui["ProcessId"])
    check(log["lines"] > 0, "界面进程与专用库日志未能关联")
    emit("gui_verified", **gui, db_argument_matches=True, workspace=desktop.name,
         log_lines=log["lines"], warnings=log["warnings"])
    check(not any(w["stop"] for w in log["warnings"]), "界面库日志达到停止条件")
    return gui


def connected(app, pf, trial):
    # session.worker 已回读工作目录、安装位置及活动工程。此处不创建或激活工程。
    emit("connection", trial=trial, success=True, mode="normal", workspace=engine.name)


def operate(phase, log, saved):
    if phase == "prepare":
        s.preflight()
        check(not any(f.exists() for f in (desktop, engine, state)), "专用库或阶段记录已存在")
        desktop.mkdir()
        engine.mkdir()
        saved["ids"] = identities()
        check(all(not any(f.iterdir()) for f in (desktop, engine)), "实验库初始非空")
        emit("prepared", gui=desktop.name, script=engine.name, both_empty=True, distinct=True)
        saved["next"] = "open"
    elif phase == "open":
        check(not any(engine.iterdir()), "脚本库应为空")
        gui = gui_check()
        saved["gui_pid"] = gui["ProcessId"]
        for trial in (1, 2):
            emit("trial", trial=trial, gui_pid=gui["ProcessId"], mode="normal")
            result = s.sample(engine, f"normal-{trial}", connected, trial, gui=gui)
            check(gui_check() == gui and identities() == saved["ids"], "界面或目录发生变化")
            emit("trial_complete", trial=trial, worker=result["worker"], call_s=result["call_s"],
                 exit_code=result["exit_code"], gui_unchanged=True)
        saved["next"] = "close"
    else:
        s.preflight()
        trials = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        check([r["trial"] for r in trials if r["event"] == "trial_complete"] == [1, 2]
              and not any(r["event"] == "halt" for r in trials), "实验记录不完整")
        log_gui = s.logs(desktop, saved["gui_pid"])
        emit("gui_closed", verified_pid=saved["gui_pid"], lines=log_gui["lines"], warnings=log_gui["warnings"])
        check(log_gui["lines"] and not any(w["stop"] for w in log_gui["warnings"]), "界面退出日志不符")
        for db in (desktop, engine):
            s.wait_logs(db)
        check(identities() == saved["ids"], "清理前实验库身份不符")
        for db in (engine, desktop):
            emit("cleanup_target", workspace=db.name)
            s.p.cleanup(db)
            check(not db.exists(), "清理不完整")
        state.unlink()
        emit("state_removed", removed=not state.exists())
        return
    with state.open("x" if phase == "prepare" else "w", encoding="utf-8") as stream:
        json.dump(saved, stream)


def main(phase):
    check(base.resolve() == base and not base.is_symlink() and not base.is_junction(), "工作目录异常")
    version = win32api.GetFileVersionInfo(str(s.p.HOME / "PowerFactory.exe"), "\\")
    hi, lo = version["FileVersionMS"], version["FileVersionLS"]
    pf_version = f"{hi >> 16}.{hi & 65535}.{lo >> 16}.{lo & 65535}"
    check(pf_version == "24.0.2.0" and s.p.PY == "3.12" and sys.maxsize > 2**32
          and (s.p.INTERFACE / "powerfactory.pyd").is_file(), "版本或接口不符")
    if phase == "prepare":
        base.mkdir(exist_ok=True)
        log = folder / "output.txt"
        if log.exists():
            log = folder / "workspace" / s.datetime.now().strftime("%Y%m%d-%H%M%S") / "output.txt"
            log.parent.mkdir(parents=True)
        saved = {"log": log.relative_to(folder).as_posix()}
    else:
        check(state.is_file() and state.resolve() == state and state.stat().st_nlink == 1, "阶段记录异常")
        saved = json.loads(state.read_text(encoding="utf-8"))
        log = (folder / saved["log"]).resolve(strict=True)
        check(log.is_relative_to(folder) and log.name == "output.txt" and saved["next"] == phase
              and saved["ids"] == identities(), "阶段或目录不符")
    with log.open("x" if phase == "prepare" else "a", encoding="utf-8", newline="\n") as s.p._log:
        emit("run", experiment="E-12", phase=phase, timeout_s=s.p.LIMIT, python=sys.version.split()[0],
             python_bits=64, pf_version=pf_version, command=f"python -I -B experiments/E-12/script.py {phase}")
        try:
            operate(phase, log, saved)
            emit("phase_complete", phase=phase)
        except Exception as exc:
            emit("halt", **s.p.error(exc), retained=[db.name for db in (desktop, engine) if db.exists()])
            raise


if __name__ == "__main__":
    check(len(sys.argv) == 2 and sys.argv[1] in ("prepare", "open", "close"), "参数：prepare / open / close")
    main(sys.argv[1])
