"""离线故障注入：验证写读顺序、证据与隔离，不启动 PowerFactory。"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from guarded import Isolated, WriteGate


class Writes(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.events = []
        self.value = 0
        self.failure = None
        self.mode = False
        self.identity = object()
        self.gate = WriteGate(self.timed, self.scan, self.encode, self.emit,
                              lambda e: {"exception": type(e).__name__})

    def emit(self, event, **fields):
        self.events.append((event, fields))

    def scan(self):
        self.calls.append("log")
        if self.failure == "async" and self.value is self.identity:
            raise RuntimeError("异步日志错误")

    def encode(self, value):
        if value is self.identity and self.failure == "encode":
            raise RuntimeError("对象身份查询失败")
        return ["ElmTerm", "B11"] if value is self.identity else value

    def timed(self, obj, method, *args, trial=None):
        self.calls.append(method)
        if trial is not None:
            trial.update(start_ms=len(self.calls), end_ms=len(self.calls))
        if method == "SetAttribute":
            self.value = 0 if self.failure == "mismatch" else args[-1]
            if self.failure == "write":
                trial["failure"] = {"exception": "AttributeError"}
        if method == "GetAttribute":
            if self.failure == "read":
                trial["failure"] = {"exception": "RuntimeError"}
                return None
            if self.failure == "nonfinite":
                return float("inf")
            return self.value
        if method == "SetAttributeModeInternal":
            self.mode = bool(args[0])
            if self.failure == "mode_set":
                trial["failure"] = {"exception": "RuntimeError"}
        if method == "IsAttributeModeInternal":
            if self.failure == "mode_get":
                trial["failure"] = {"exception": "RuntimeError"}
                return None
            return self.mode
        return None

    def pair(self, value=1):
        return self.gate.pair(self, value, identity=["ComLdf", "lf"], attribute="iopt_lim")

    def event(self, name):
        return next(fields for event, fields in reversed(self.events) if event == name)

    def verify_isolated(self):
        old = list(self.calls)
        for op in ("Execute", "CommitTransaction", "SetAttribute", "CreateObject"):
            with self.assertRaises(Isolated):
                self.gate.timed(self, op)
        self.assertEqual(self.calls, old)

    def test_regular_pair(self):
        self.assertEqual(self.pair(), 1)
        self.assertEqual(self.calls, ["log", "SetAttribute", "GetAttribute", "log"])
        self.assertTrue(self.event("write")["matches"])

    def test_write_error_may_leave_changed_value(self):
        self.failure = "write"
        with self.assertRaises(Isolated):
            self.pair()
        self.assertEqual(self.event("write")["readback"], 1)
        self.assertTrue(self.event("write")["readback_available"])
        self.assertFalse(self.event("write")["matches"])
        self.assertEqual(self.gate.reason, "write_error")
        self.verify_isolated()

    def test_read_error_is_missing_not_null_reference(self):
        self.failure = "read"
        with self.assertRaises(Isolated):
            self.pair(None)
        self.assertFalse(self.event("write")["readback_available"])
        self.assertEqual(self.event("write_read_returned")["status"], "missing")
        self.verify_isolated()

    def test_null_reference_can_be_verified(self):
        self.assertIsNone(self.pair(None))
        self.assertTrue(self.event("write")["readback_available"])
        self.assertTrue(self.event("write")["matches"])

    def test_mismatch_is_not_a_success(self):
        self.failure = "mismatch"
        with self.assertRaises(Isolated):
            self.pair()
        self.assertEqual(self.event("write")["readback"], 0)
        self.verify_isolated()

    def test_reference_identity_survives_asynchronous_error(self):
        self.failure = "async"
        with self.assertRaisesRegex(RuntimeError, "异步"):
            self.pair(self.identity)
        self.assertEqual(self.event("write")["readback"], ["ElmTerm", "B11"])
        self.assertTrue(self.event("write")["matches"])
        self.assertEqual(self.gate.reason, "workspace_log")
        self.verify_isolated()

    def test_object_decoding_error_is_not_an_empty_reference(self):
        obj = self.identity
        self.failure = "encode"
        original = self.gate.encode
        self.gate.encode = lambda value: ["ElmTerm", "B11"] if value is obj and self.value == 0 else original(value)
        with self.assertRaises(Isolated):
            self.pair(obj)
        self.assertEqual(self.event("write_read_returned")["status"], "reference")
        self.assertFalse(self.event("write")["readback_available"])
        self.verify_isolated()

    def test_nonfinite_readback_is_not_reported_as_a_number(self):
        self.failure = "nonfinite"
        with self.assertRaises(Isolated):
            self.pair()
        self.assertEqual(self.event("write_read_returned")["status"], "nonfinite")
        self.assertFalse(self.event("write")["readback_available"])

    def test_direct_write_is_rejected_before_native_call(self):
        with self.assertRaises(Isolated):
            self.gate.timed(self, "SetAttribute", "iopt_lim", 1)
        self.assertEqual(self.calls, [])
        self.verify_isolated()

    def test_mode_read_follows_failed_switch(self):
        self.failure = "mode_set"
        with self.assertRaises(Isolated):
            self.gate.pair(self, 1, identity=["Application"], mode_reason="internal")
        self.assertEqual(self.calls, ["log", "SetAttributeModeInternal", "IsAttributeModeInternal", "log"])
        self.assertIs(self.event("mode")["readback"], True)
        self.assertFalse(self.event("mode")["matches"])
        self.failure = None
        self.gate.pair(self, False, identity=["Application"], mode_reason="restore")
        self.assertIs(self.event("mode")["readback"], False)
        self.verify_isolated()

    def test_mode_restore_uncertain_after_read_error(self):
        self.gate.pair(self, 1, identity=["Application"], mode_reason="internal")
        self.failure = "mode_get"
        with self.assertRaises(Isolated):
            self.gate.pair(self, False, identity=["Application"], mode_reason="restore")
        self.assertFalse(self.event("mode")["readback_available"])
        self.verify_isolated()


if __name__ == "__main__":
    unittest.main(verbosity=2)
