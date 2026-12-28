"""路径三实验用的写读门禁。历史实验入口与日志不依赖本模块。"""
import math


class Isolated(RuntimeError):
    pass


# Deactivate 只用于已核对工程或场景的退出。隔离后不保存，不删除工程。
MUTATIONS = {
    "Activate", "CommitTransaction", "CreateObject", "CreateProject", "Delete",
    "GetFromStudyCase", "ResetCalculation", "Save", "SaveAsScenario",
    "SetAttribute", "SetAttributeModeInternal", "Execute",
}


def equal(actual, target):
    if type(target) is float:
        return (type(actual) in (int, float) and math.isfinite(actual)
                and abs(actual - target) <= 1e-6 * abs(target))
    return actual == target


class WriteGate:
    def __init__(self, timed, scan, encode, emit, error):
        self.raw = timed
        self.scan = scan
        self.encode = encode
        self.emit = emit
        self.error = error
        self.reason = None

    def isolate(self, reason):
        if self.reason is None:
            self.reason = reason
            self.emit("write_gate_closed", reason=reason)

    def require_open(self, method):
        if self.reason is not None:
            self.emit("blocked_after_failure", method=method, reason=self.reason)
            raise Isolated("已隔离，拒绝：" + method)

    def guard(self):
        try:
            self.scan()
        except Exception:
            self.isolate("workspace_log")
            raise

    def timed(self, obj, method, *args, trial=None):
        if method in MUTATIONS:
            self.require_open(method)
        if method in ("SetAttribute", "SetAttributeModeInternal"):
            self.isolate("unpaired_write")
            raise Isolated("写入只能经配对入口：" + method)
        try:
            return self.raw(obj, method, *args, trial=trial)
        except Exception:
            self.isolate("pf_call")
            raise

    def pair(self, obj, target, *, identity, attribute=None, description="", unit="",
             mode_reason=None):
        mode = attribute is None
        setting, getter = ("SetAttributeModeInternal", "IsAttributeModeInternal") if mode else (
            "SetAttribute", "GetAttribute")
        if mode_reason != "restore":
            self.require_open(setting)
            self.guard()
        elif not mode:
            raise ValueError("只允许在隔离后尝试恢复访问模式")
        prefix = () if mode else (attribute,)
        requested = self.encode(target)
        details = dict(obj=identity, key=attribute, description=description, unit=unit,
                       requested=requested, reason=mode_reason)
        self.emit("write_attempt", method=setting, **details)
        write, read = {}, {}
        # 不在两次调用之间检查日志或查询身份。正常返回或 Python 异常均保留同次读值。
        self.raw(obj, setting, *prefix, target, trial=write)
        actual = self.raw(obj, getter, *prefix, trial=read)
        read_ok = "failure" not in read
        scalar = actual is None or type(actual) in (bool, int, float, str)
        finite = type(actual) is not float or math.isfinite(actual)
        self.emit("write_read_returned", method=getter, key=attribute, read=read, write=write,
                  status=("missing" if not read_ok else "nonfinite" if not finite else
                          "scalar" if scalar else "reference"),
                  value=actual if read_ok and scalar and finite else None)
        failure = ("write_error" if "failure" in write else "read_error" if not read_ok else None)
        available = read_ok and finite
        try:
            value = self.encode(actual) if read_ok and finite else None
            matches = failure is None and finite and equal(actual, target)
        except Exception as exc:
            self.emit("readback_encoding_error", key=attribute, **self.error(exc))
            failure = failure or "readback_identity"
            available, matches, value = False, False, None
        self.emit("mode" if mode else "write", **details, readback=value, write=write, read=read,
                  readback_available=available, matches=matches)
        if not matches:
            self.isolate(failure or "readback_mismatch")
        self.guard()
        if not matches:
            raise Isolated("写入及回读未核实：" + (attribute or getter))
        return actual
