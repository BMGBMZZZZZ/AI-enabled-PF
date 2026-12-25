"""专项中止的离线复核：只读已有记录，不加载 PF，不导出工作库日志原文。"""
import csv
from datetime import datetime
import io
import json
import math
from pathlib import Path
import sys

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parent))
import lab


def recompute(values):
    rs, xs, xm, rr, xr = [values[k] for k in ("rstr", "xstr", "xm", "rrtrA", "xrtrA")]

    def z(s):
        return complex(rs, xs) + 1/(1/complex(rr/s, xr) + 1/complex(0, xm))

    # 用独立的二分法对照现场的解析求根。只针对本次单笼、无饱和的实测样本。
    left, right = 1e-12, 1.0
    assert abs(z(left)) > 1 > abs(z(right))
    for _ in range(80):
        mid = (left+right)/2
        if abs(z(mid)) > 1:
            left = mid
        else:
            right = mid
    impedance = z(right)
    hand = impedance.real/abs(impedance)
    return dict(slip=right, hand=hand, pf=values["cosn"], relative=abs(hand/values["cosn"]-1))


def audit():
    lab.p._log = io.StringIO()
    lab.preflight()
    log = folder / "output-motor.txt"
    rows = list(map(json.loads, log.read_text(encoding="utf8").splitlines()))
    end, = [x for x in rows if x["event"] == "exit"]
    assert end["worker"] == 51924 and end["exit_code"] == 1 and not end["timeout"]
    assert rows[49]["event"] == "observation_only" and rows[49]["key"] == "i_mode"
    assert rows[49]["requested"] == 0 and rows[50]["event"] == "worker_error"
    assert lab.sha(folder / end["stderr"]) == end["stderr_sha256_lf"]
    with (folder / end["trace"]).open(encoding="utf8") as stream:
        calls = list(csv.DictReader(stream, delimiter="\t"))
    assert len(calls) == end["calls"] == 427
    assert all(x["end_source"] == "worker" and int(x["id"]) == i
               and int(x["start_unix_ms"]) <= int(x["end_unix_ms"]) for i, x in enumerate(calls, 1))
    assert [x["method"] for x in calls[-2:]] == ["SetAttribute", "SetAttributeModeInternal"]
    error, = end["workspace_log"]["warnings"]
    assert error["level"] == "ERROR" and error["stop"] and not error["calls"]
    timestamp = round(datetime.fromisoformat(error["at"]).timestamp()*1000)
    hits = []
    for file in lab.DB.rglob("*.log"):
        for line in file.read_bytes().splitlines():
            rec = lab.s.classify(line, end["worker"])
            if rec and rec[:3] == (error["at"], error["level"], error["category"]):
                msg = lab.s.HEADER.match(line)[4].decode("utf8")
                hits.append(dict(type_name="AIPF_mode0" in msg, type_class="TypAsmo" in msg,
                                 parameter_issue="参数问题" in msg))
    assert len(hits) == 1 and all(hits[0].values())
    result = dict(source="output-motor.txt:1–55", log_sha256_lf=lab.sha(log),
                  post_exit=json.loads(lab.p._log.getvalue()), trace_sha256_lf=lab.sha(folder / end["trace"]),
                  error=error, classification=hits[0], preceding_call=calls[-2], following_call=calls[-1],
                  ms_after_write=timestamp-int(calls[-2]["end_unix_ms"]),
                  ms_before_restore=int(calls[-1]["start_unix_ms"])-timestamp,
                  i_mode_readback_verified=False, mode_restore_verified=False)
    for n, key in ((38, "M1c"), (43, "M1d")):
        check = recompute(rows[n-1]["values"])
        live, = [r for r in rows if r["event"] == key]
        assert math.isclose(live["hand"], check["hand"], rel_tol=1e-12) and check["relative"] <= 1e-4
        result[key] = check
    ft = lab.ROOT / "ft/FT-T01-001"
    before = b"".join((folder / f"output-{s}.txt").read_bytes().replace(b"\r\n", b"\n")
                      for s in ("fields", "enums"))
    combined = before + log.read_bytes().replace(b"\r\n", b"\n")
    target = ft / "log.txt"
    assert target.read_bytes().replace(b"\r\n", b"\n") in (before, combined)
    target.write_bytes(combined)
    with (ft / "output/motor-stop.json").open("x", encoding="utf8", newline="\n") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(result["classification"], result["ms_after_write"], result["ms_before_restore"])


if __name__ == "__main__":
    if not __debug__:
        sys.exit("本次离线复核要求启用断言")
    audit()
