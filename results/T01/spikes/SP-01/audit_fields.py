"""仅复核 fields 的归档中断。读取既有输出和本机原件，不加载 PF 接口。"""
import csv
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import sys

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parent))
import lab


def audit():
    lab.p._log = io.StringIO()
    lab.preflight()
    path = folder / "output-fields.txt"
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    start, = [x for x in rows if x["event"] == "start"]
    diag, = [x for x in rows if x["event"] == "diagnostics"]
    end, = [x for x in rows if x["event"] == "exit"]
    assert rows[-1]["event"] == "halt" and rows[-1]["exception"] == "PermissionError"
    assert start["worker"] == end["worker"] == diag["pid"] == 49048
    assert end["exit_code"] == 0 and end["done"] and not end["timeout"] and diag["faulthandler"]
    assert end["stderr"] == start["stderr"] == "stderr-fields-1.txt"
    assert diag["file"] == "SP-01-" + start["stderr"]
    with (folder / end["trace"]).open(encoding="utf-8") as stream:
        trace = list(csv.DictReader(stream, delimiter="\t"))
    assert [int(x["id"]) for x in trace] == list(range(1, end["calls"] + 1))
    assert all(x["end_source"] == "worker" for x in trace)
    calls = [(x["method"], int(x["start_unix_ms"]), int(x["end_unix_ms"])) for x in trace]
    assert all(a <= b for _, a, b in calls) and calls[-1][0] == "release"
    logs = lab.s.logs(lab.DB, end["worker"], calls, datetime.fromisoformat(end["start"]))
    assert logs["lines"] and not logs["warnings"]
    assert all(not x["errors"] and not x["warnings"] for x in rows if x["event"] == "window")
    raw = (lab.DB.parent / diag["file"]).read_bytes()
    cleaned = re.sub(rb"\r+\n", b"\n", lab.s.clean_bytes(raw))
    signals = lab.s.count_signals(raw)
    assert signals == lab.s.count_signals(cleaned) and lab.s.clean_bytes(cleaned) == cleaned
    dest = folder / start["stderr"]
    if dest.exists():
        assert dest.read_bytes().replace(b"\r\n", b"\n") == cleaned
    else:
        dest.write_bytes(cleaned)
    result = dict(worker=end["worker"], source="output-fields.txt:67–69", offline=True,
                  preflight=json.loads(lab.p._log.getvalue()), workspace_log=logs, raw_bytes=len(raw),
                  stderr_sha256_lf=hashlib.sha256(cleaned).hexdigest(), faulthandler_counts=signals,
                  stderr_warnings=cleaned.count(b"| WARNING "), calls=len(calls), log_sha256_lf=lab.sha(path))
    out = folder / "audit-fields.json"
    with out.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    records = lab.diagnostics()
    for item in records:
        if item["worker"] == end["worker"] and item["start"] == end["start"]:
            item["offline_supplement"] = out.name
            item["workspace_log"] = logs
            item["faulthandler_counts"] = signals
    (lab.ROOT / "diagnostics.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n",
                                               encoding="utf-8", newline="\n")
    print(end["worker"], len(calls), signals, logs["lines"], logs["warning_count"])


if __name__ == "__main__":
    if not __debug__:
        sys.exit("需启用 Python 断言")
    audit()
