"""E-11 同一空库串行启动。A、C 不额外等待，B 在下次启动前检查独占读取。"""
from collections import Counter
import csv
import ctypes
from datetime import datetime
import json
import os
from pathlib import Path
import re
from statistics import mean
import subprocess
import sys
import win32api
import win32process
import win32ts
import win32file
import winerror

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
    times = [x["call_s"] for x in rows if x["phase"] == "returned"]
    complete = [x["call_s"] for x in rows if x["exit_code"] == 0 and x["done"]]
    return dict(group=group, attempts=len(rows), starts_returned=len(times), startup_crashes=len(rows)-len(times),
                normal_exits=len(complete), abnormal_exits=len(rows)-len(complete),
                release_timeouts=sum(x.get("release_timeout", False) for x in rows),
                mean_start_s=mean(times) if times else None, mean_normal_s=mean(complete) if complete else None,
                exit_codes=dict(Counter(x["exit_code"] for x in rows)))


def main(db, prior=()):
    s.preflight()
    previous_exit = prior[-1]["exit_observed_ms"] if prior else None
    all_trials = list(prior)
    for group in "ABC":
        rows = list(prior) if group == "A" else []
        consecutive = 1 if rows and rows[-1]["exit_code"] else 0
        for index in range(len(rows)+1, 11):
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
                 after_pause=bool(prior and group == "A" and index == len(prior)+1),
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


# 仅限已逐次核实、经负责人确认可继续的两次历史暂停。新样本仍由 supervise 判定。
REVIEWED = (
    ("resume", "a-06", 34820, "2026-12-20 14:07:51.569"),
    ("continue", "a-07", 26864, "2026-12-20 14:42:29.279"),
)
STAGES = ("resume", "continue", "next")


def read_prior(db, folder, stage):
    reviewed = REVIEWED[:STAGES.index(stage)]
    check(db == s.p.ROOT / "workspace" / "E-11" and db.resolve(strict=True) == db and
          all(not f.is_junction() and not f.is_symlink() for f in [db.parent, db, *db.rglob("*")]),
          "原工作库目录异常")
    files = [f for f in db.rglob("*") if f.is_file()]
    counts = Counter(f.suffix for f in files)
    expected = ({".log": 6+len(reviewed), ".txt": 1, ".bn": 1, ".lock": 1} if reviewed else
                {".log": 6, ".txt": 1, ".bn": 1, ".bn-shm": 1, ".bn-wal": 1, ".lock": 1})
    check(counts == expected and all(f.stat().st_nlink == 1 for f in files),
          "原工作库文件范围不符")
    for f in files:
        handle = win32file.CreateFile(str(f), win32file.GENERIC_READ, 0, None,
                                      win32file.OPEN_EXISTING, win32file.FILE_ATTRIBUTE_NORMAL, None)
        handle.Close()
    check(all(f.stat().st_size == 0 for f in files if f.suffix == ".lock"), "标记文件发生变化")
    raw = [json.loads(line) for line in (folder / "output.txt").read_text(encoding="utf-8").splitlines()]
    prior = [x for x in raw if x["event"] == "exit"]
    check(raw[0]["initially_empty"] and raw[0]["workspace"] == db.name and raw[-1]["event"] == "halt"
          and raw[-1]["workspace_retained"] and raw[-4]["event"] == "timeout"
          and raw[-4]["method"] == "release" and raw[-4]["limit_s"] == s.p.LIMIT == 120
          and [x["label"] for x in prior] == [f"a-{i:02d}" for i in range(1, 6)]
          and [x["exit_code"] for x in prior] == [0, 0, 0, 0, -15] and prior[-1]["worker"] == 47844,
          "非预期中止位置")
    for suffix, label, pid, stamp in reviewed:
        path = folder / f"output-{suffix}.txt"
        previous = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        sample, = [x for x in previous if x["event"] == "exit"]
        warning, = sample["workspace_log"]["warnings"]
        check(previous[-1]["event"] == "halt" and previous[-1]["workspace_retained"]
              and not any(x["event"] == "timeout" for x in previous)
              and sample["label"] == label and sample["worker"] == pid and sample["done"]
              and sample["exit_code"] == 0 and sample["workspace_log"]["warning_count"] == 1
              and warning["at"] == stamp and warning["stop"] and warning["calls"] == [[3, "release"]],
              "历史样本与中止记录不符")
        prior.append(sample)
    if reviewed:
        active = {pid for _, pid, _, _ in win32ts.WTSEnumerateProcesses(win32ts.WTS_CURRENT_SERVER_HANDLE, 1, 0)}
        check(os.getpid() in active and not active.intersection(x["worker"] for x in prior), "历史进程号仍在使用")
        marker, = [f for f in files if f.suffix == ".lock"]
        check(marker.parent == db / "db" / "log" and re.fullmatch(r"User\d+\.log\.lock", marker.name, re.I),
              "日志标记文件范围不符")
        for before, after in zip(prior[4:], prior[5:]):
            emit("prior_check", prior_workers_present=0, log_lock_bytes=marker.stat().st_size,
                 previous_exit_to_spawn_ms=after["spawn_ms"]-before["exit_observed_ms"], after_pause=True,
                 label=after["label"])
    emit("file_check", workspace=db.name, exclusive_read=True, files=counts, empty_lock_marker=True)
    lines = [line for f in files if f.suffix == ".log" for line in f.read_bytes().splitlines()]
    headers = [s.HEADER.match(line) for line in lines]
    check(all(headers), "工作库日志格式不符")
    info = [h for h in headers if h[3] == b"INFO"]
    check(len(headers)-len(info) == len(reviewed) and not any(s.RISK.search(h[4].decode(enc, "replace"))
          for h in info for enc in ("utf-8", "gb18030")), "日志等级或风险检查未通过")
    for _, label, pid, stamp in reviewed:
        h, = [h for h in headers if h[3] == b"WARN" and int(h[2]) == pid]
        text = h[4].decode("utf-8").replace("\\", "/")
        target = re.escape(marker.as_posix())
        check(h[1].decode().replace(",", ".") == stamp
              and re.search(r"\bcannot\s+delete\s+file\b.{0,6}" + target + r"\b.*\berror\s+code\s*[:=]?\s*32\b", text, re.I)
              and ctypes.FormatError(winerror.ERROR_SHARING_VIOLATION).strip() in text
              and not s.RISK.search(re.sub(target, "", text, flags=re.I)), "历史警告与已核实的记录不符")
        emit("prior_warning", label=label, original_stop=True, worker=pid, warning_at=stamp,
             category="删除日志锁文件共享冲突", winerror=32, exclusive_read=True, marker_matches=True)
    check({int(h[2]) for h in headers} == {x["worker"] for x in prior}, "有其他工作进程的日志")
    for row in prior:
        pid = row["worker"]
        with (folder / ("calls-" + row["label"] + ".tsv")).open(encoding="utf-8") as f:
            trace = list(csv.DictReader(f, delimiter="\t"))
        calls = [(x["method"], int(x["start_unix_ms"]), int(x["end_unix_ms"])) for x in trace]
        check([x["method"] for x in trace] == ["import powerfactory", "GetApplicationExt", "release"]
              and row["phase"] == "returned" and row["call_s"] > 0 and
              row["workspace_log"] == json.loads(json.dumps(s.logs(db, pid, calls))) and
              row["faulthandler_counts"] == s.fault_counts(folder / ("stderr-" + row["label"] + ".txt")),
              "历史样本证据不一致")
        release = int(trace[-1]["start_unix_ms"])
        categories, offsets = [], []
        for h in sorted((x for x in headers if int(x[2]) == pid), key=lambda x: x[1]):
            delta = round(datetime.fromisoformat(h[1].decode()).timestamp()*1000)-release
            if delta < 0:
                continue
            body = h[4].lower()
            category = ("删除日志锁文件共享冲突" if h[3] == b"WARN" else
                        "心跳" if b"heartbeat" in body and b"ping" in body else
                        "终止" if b"terminate" in body else "停止" if b"stop" in body else "未分类")
            categories.append(category)
            offsets.append(delta)
        emit("previous_release", label=row["label"], worker=pid, info_lines=sum(int(h[2]) == pid for h in info),
             risk_found=bool(row["workspace_log"]["warning_count"]), release_categories=categories, after_release_begin_ms=offsets,
             exit_code=row["exit_code"], startup_returned=True)
    prior[4]["release_timeout"] = True
    return prior


def resume(stage):
    folder = Path(__file__).resolve().parent
    db = s.p.ROOT / "workspace" / "E-11"
    with (folder / f"output-{stage}.txt").open("x", encoding="utf-8", newline="\n") as s.p._log:
        try:
            s.preflight()
            version = win32api.GetFileVersionInfo(str(s.p.HOME / "PowerFactory.exe"), "\\")
            hi, lo = version["FileVersionMS"], version["FileVersionLS"]
            pf_version = f"{hi >> 16}.{hi & 65535}.{lo >> 16}.{lo & 65535}"
            check(pf_version == "24.0.2.0" and s.p.PY == "3.12" and sys.maxsize > 2**32, "环境不符")
            quick_check()
            prior = read_prior(db, folder, stage)
            emit("resume", command=f"python -I -B experiments/E-11/script.py {stage}", next_label=f"a-{len(prior)+1:02d}",
                 workspace=db.name, python=sys.version.split()[0], python_bits=64, pf_version=pf_version,
                 timeout_s=s.p.LIMIT, prior_release_timeouts=1, same_workspace=True)
            main(db, prior)
            s.wait_logs(db)
            s.p.cleanup(db)
        except Exception as exc:
            emit("halt", **s.p.error(exc), workspace_retained=db.exists())
            raise


if __name__ == "__main__":
    check(len(sys.argv) == 1 or (len(sys.argv) == 2 and sys.argv[1] in STAGES), "参数：resume / continue / next")
    if sys.argv[1:]:
        resume(sys.argv[1])
    else:
        with s.run(__file__) as workspace:
            main(workspace)
