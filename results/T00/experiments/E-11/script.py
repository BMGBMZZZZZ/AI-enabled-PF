"""E-11 同一空库串行启动。A、C 不额外等待，B 在下次启动前检查独占读取。"""
from collections import Counter
import os
from pathlib import Path
from statistics import mean
import subprocess
import sys
import win32api
import win32process
import win32ts

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import session as s
from session import check, emit


class Direct:
    """Popen 直接运行最小脚本，父进程使用与 A、B 相同的诊断和超时处理。"""
    def __init__(self, write, db, stderr):
        check(db == s.p.ROOT / "workspace" / "E-11", "工作库不符")
        self.pipe = write.fileno()
        self.stderr = stderr

    def start(self):
        info = subprocess.STARTUPINFO()
        info.lpAttributeList = {"handle_list": [self.pipe]}
        # 在 Windows 虚拟环境下绕开重定向进程，确保取得的 PID 就是 PF 工作进程。
        env = dict(os.environ, __PYVENV_LAUNCHER__=sys.executable)
        os.set_handle_inheritable(self.pipe, True)
        try:
            self.proc = subprocess.Popen([sys._base_executable, "-I", "-B", Path(__file__).with_name("direct.py"),
                                          str(self.pipe), self.stderr], startupinfo=info, env=env, close_fds=True)
        finally:
            os.set_handle_inheritable(self.pipe, False)
        self.pid = self.proc.pid

    def join(self, limit):
        try:
            self.proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            return

    def kill(self):
        self.proc.kill()

    def is_alive(self):
        return self.proc.poll() is None

    @property
    def exitcode(self):
        return self.proc.returncode


def quick_check():
    # 组内避免每次启动额外的 PowerShell 进程；只检查界面、引擎和 Python 接口占用。
    processes = win32ts.WTSEnumerateProcesses(win32ts.WTS_CURRENT_SERVER_HANDLE, 1, 0)
    check(any(pid == os.getpid() for _, pid, _, _ in processes), "进程清单不可用")
    for _, pid, exe, _ in processes:
        name = (exe or "").lower()
        check(name not in ("powerfactory.exe", "pfengine.exe"), "出现 PF 界面或引擎")
        if name in ("python.exe", "pythonw.exe"):
            handle = win32api.OpenProcess(0x410, False, pid)
            try:
                check(not any(Path(win32process.GetModuleFileNameEx(handle, mod)).name.lower() == "powerfactory.pyd"
                              for mod in win32process.EnumProcessModules(handle)), "出现其他 Python 引擎")
            finally:
                handle.Close()


def summarize(group, rows):
    times = [x["call_s"] for x in rows if not x["exit_code"]]
    return dict(group=group, attempts=len(rows), successes=len(times), abnormal=len(rows)-len(times),
                mean_success_s=mean(times) if times else None, exit_codes=dict(Counter(x["exit_code"] for x in rows)))


def main(db):
    s.preflight()
    previous_exit = None
    all_trials = []
    for group in "ABC":
        rows, consecutive = [], 0
        for index in range(1, 11):
            label = f"{group.lower()}-{index:02d}"
            quick_check()
            if group == "B":
                s.wait_logs(db)
            emit("trial", label=label, group=group, index=index, occupancy_checked=True,
                 launcher="subprocess" if group == "C" else "multiprocessing", exclusive_check=group == "B")
            result = s.supervise(db, label, None, fast=True, launcher=Direct if group == "C" else None)
            rows.append(result)
            all_trials.append(result)
            consecutive = consecutive+1 if result["exit_code"] else 0
            emit("interval", label=label, consecutive_abnormal=consecutive,
                 previous_exit_to_spawn_ms=result["spawn_ms"]-previous_exit if previous_exit else None)
            previous_exit = result["exit_observed_ms"]
            if consecutive >= 3:
                emit("group_summary", **summarize(group, rows))
                raise RuntimeError("同组连续三次启动异常退出")
            if not result["exit_code"]:
                check(result["workspace_log"]["lines"] > 0 and result["call_s"] is not None,
                      "启动耗时或对应工作库日志缺失")
        emit("group_summary", **summarize(group, rows))
    s.preflight()
    emit("summary", **summarize("ABC", all_trials))


if __name__ == "__main__":
    with s.run(__file__) as workspace:
        main(workspace)
