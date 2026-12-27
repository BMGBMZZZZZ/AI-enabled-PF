"""离线整理停止点 1 的现场证据。只读各 SP 的 JSON 行与原案例，不连接 PF。"""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INITIAL = ROOT/"history/sp01-04"
CASES = ROOT.parents[1] / "cases"
MODEL = CASES / "networks/N01_RAD.json"
SUITE = CASES / "suites/core.csv"
SPEC = json.loads(MODEL.read_text(encoding="utf-8-sig"))
IDS = ("N01-C01", "N01-C02", "N01-C04")
HEADERS = {
    "lf_bus": "case_id bus un_kv u_pu u_kv angle_deg island",
    "lf_branch": ("case_id element class from_bus to_bus p_from_mw q_from_mvar p_to_mw q_to_mvar "
                  "i_ka loading_pct loss_mw third_bus p_third_mw q_third_mvar"),
    "sc_results": ("case_id location fault_type method minmax ikss_ka ip_ka ib_ka ik_ka ith_ka "
                   "skss_mva purpose confidence note")}


def lf_bytes(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


def digest(path):
    return hashlib.sha256(lf_bytes(path)).hexdigest()


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def table(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns.split(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n",
                    encoding="utf8", newline="\n")


def source(n):
    return ROOT/f"spikes/SP-{n:02}/output.txt"


def record(n):
    src = source(n)
    rows = [dict(line=i, **json.loads(text)) for i, text in enumerate(lf_bytes(src).splitlines(), 1)]
    start = rows[0]
    assert start["model_sha256_lf"] == digest(MODEL) and rows[-1]["event"] == "complete"
    writes = [x for x in rows if x["event"] == "write"]
    for x in writes:
        v, u = x["requested"], x["readback"]
        assert x["matches"] and (abs(v-u) <= 1e-6*abs(v) if isinstance(v, float) else v == u)
    solves = [x for x in rows if x["event"] == "solve"]
    assert all((x["before"], x["rc"], x["valid"]) == (0, 0, 1) for x in solves)
    for x in solves:
        pos = x["line"]-1
        assert [r["event"] for r in rows[pos-2:pos+2]] == ["options", "window", "solve", "window"]
        assert rows[pos-2]["label"] == rows[pos+1]["label"] == x["label"]
    windows = [x for x in rows if x["event"] == "window"]
    assert all(not (x["errors"] or x["risks"] or x["zero_substitution"]) for x in windows)
    exit_row, = [x for x in rows if x["event"] == "exit"]
    assert exit_row["exit_code"] == 0 and exit_row["done"] and not exit_row["timeout"]
    mode, = [x["mode"] for x in rows if x["event"] == "original_mode"]
    assert [(x["requested"], x["readback"]) for x in rows if x["event"] == "mode"] == [(1, 1), (mode, mode)]
    saved = {tuple(x["obj"]): x["values"] for x in rows if x["event"] == "saved"}
    restored = {tuple(x["command"]): x["current"] for x in rows
                if x["event"] == "options" and x["label"] == "restored"}
    assert restored == saved and all(x["verified"] for x in rows if x["event"] == "restore")
    assert all(not x["differences"] for x in rows if x["event"] == "options")
    inventory = next(x for x in rows if x["event"] == "inventory")
    ft = ROOT/f"ft/FT-T01-{n:03}"
    out = ft/"output"
    out.mkdir(exist_ok=True, parents=True)
    history,after = b"",b""
    if n == 1:
        history = b"".join(lf_bytes(src.with_name(f"output-{k}.txt")) for k in ("fields","enums","motor","motor2"))
        after = lf_bytes(src.with_name("output-verify-fields.txt"))
    target = ft/"log.txt"
    body = history + lf_bytes(src) + after
    if target.exists():
        previous = lf_bytes(target)
        assert previous in (history, history + lf_bytes(src), body)
        if previous!=body:
            with target.open("ab") as stream:
                stream.write(body[len(previous):])
    else:
        target.write_bytes(body)
    brief = dict(run=start, suite_sha256_lf=digest(SUITE), log_sha256_lf=digest(src), worker=exit_row["worker"],
                 calls=exit_row["calls"], counts=Counter(x["event"] for x in rows),
                 inventory={k:inventory[k] for k in ("elements", "types", "cubicles", "reciprocal")},
                 settings_restored=len(restored),
                 solves_by_kind=Counter(x["kind"] for x in solves), mismatches=sum(not x["matches"] for x in writes),
                 window_warnings=sum(x["warnings"] for x in windows), workspace=exit_row["workspace_log"]["warnings"],
                 zero_substitution=any(x["zero_substitution"] for x in windows))
    if n == 2:
        checks = [x for x in rows if x["event"] == "comparison"]
        keys = {(s, r["name"], k) for s, v in SPEC.items() if isinstance(v, list) for r in v for k in r}
        keys |= {(s, name, k) for s, v in SPEC.items() if isinstance(v, dict) for name, r in v.items() for k in r}
        keys |= {("network", SPEC["id"], k) for k in ("id", "f_hz")}
        assert keys == {(x["section"],x["name"],x["field"]) for x in checks} and len(keys) == len(checks)
        assert all(x["matches"] for x in checks)
        mapping = read_csv(INITIAL/"modelling-map.csv")
        fields = {(s,k) for s,_,k in keys} | {("network",k) for k in SPEC}
        assert len(fields) == len(mapping) and fields == {(x["json_section"],x["json_field"]) for x in mapping}
        brief.update(mapping_rows=len(mapping), checked=len(checks), differences=sum(not x["matches"] for x in checks))
        columns = "line section name field cls attributes conversion raw units expected actual matches"
        table(out/"readback.csv", columns, [{k:x[k] for k in columns.split()} for x in checks])
    if solves:
        options = []
        for r in rows:
            if r["event"] not in ("saved","write","options","restore","fault","solve","thermal_inputs","topology"):
                continue
            item = {k:v for k,v in r.items() if k not in ("at","pid")}
            options.append(item)
        dump(out/"options.json", dict(sources={"calculation":"cases/README.md §7", "case":"cases/suites/core.csv",
             "rtemp":"cases/networks/N01_RAD.json line_types.end_temp_c", "Ta":"docs/03-design-spec.md §9"},
             records=options))
    dump(out/"summary.json", brief)
    return rows


def extract(rows, event, cid):
    return [r["row"] for r in rows if r["event"] == event and r["row"]["case_id"] == cid]


def export(lf, sc):
    plan, = [r for r in sc if r["event"] == "plan"]
    tests = [r for r in read_csv(SUITE) if r["case_id"] in IDS]
    assert plan["cases"] == tests
    expect = [(x["case_id"],loc,ft) for x in tests for ft in x["sc_fault_types"].split(";")
              for loc in x["sc_locations"].split(";")]
    currents = [r["row"] for r in sc if r["event"] == "sc_results"]
    assert [(x["case_id"],x["location"],x["fault_type"]) for x in currents] == expect
    assert len(set(expect)) == len(expect)
    for x in currents:
        if x["case_id"] == "N01-C02" and x["location"] == "LV1":
            x["note"] += "；负责人确认保留低压 +10% 标准模式结果（1.10/0.90），见 questions.md"
    table(INITIAL/"pf-results/sc_results.csv", HEADERS["sc_results"], currents)
    consistency = {}
    for event, key in (("lf_bus", "bus"), ("lf_branch", "element")):
        batch = extract(lf, event, IDS[0])
        assert batch == extract(sc, event, IDS[0])
        assert [dict(r, case_id=IDS[1]) for r in batch] == extract(sc, event, IDS[1])
        consistency[event] = dict(rows=len(batch), compared_fields=list(batch[0].keys())[1:],
                                  sp03_vs_sp04_c01_equal=True, c01_vs_c02_equal=True)
        rows = batch + extract(sc, event, IDS[1]) + extract(sc, event, IDS[2])
        names = {e["name"] for section in (["buses"] if key == "bus" else ["lines","trafos"])
                 for e in SPEC[section]}
        targets = {(cid, name) for cid in IDS for name in names}
        targets.remove((IDS[2], "F2A" if key == "bus" else "L_F2"))
        assert len(rows) == len(targets) and {(x["case_id"],x[key]) for x in rows} == targets
        table(INITIAL/f"pf-results/{event}.csv", HEADERS[event], rows)
    dump(ROOT/"ft/FT-T01-004/output/consistency.json", consistency)


def diagnostics():
    stats = []
    for job in json.loads((ROOT/"diagnostics.json").read_text(encoding="utf8")):
        folder = ROOT/"spikes"/job["spike"]
        assert digest(folder/job["stderr"]) == job["stderr_sha256_lf"]
        trace = list(csv.DictReader(lf_bytes(folder/job["trace"]).decode().splitlines(), delimiter="\t"))
        assert len(trace) == job["calls"] and all(int(x["id"]) == i for i,x in enumerate(trace,1))
        durations = [int(x["end_unix_ms"])-int(x["start_unix_ms"]) for x in trace]
        assert min(durations) >= 0 and all(x["end_source"] == "worker" for x in trace)
        stats.append(dict(spike=job["spike"], label=job["label"], pid=job["worker"], calls=len(trace),
                          max_ms=max(durations), code=job["exit_code"], timeout=job["timeout"],
                          release_timeout=job["release_timeout"], signals=job["faulthandler_counts"],
                          warn=sum(x["level"] == "WARN" for x in job["workspace_log"]["warnings"]),
                          error=sum(x["level"] == "ERROR" for x in job["workspace_log"]["warnings"])))
    table(ROOT/"ft/processes.csv", " ".join(stats[0]), stats)


if __name__ == "__main__":
    build, audit, lf, sc = map(record, range(1, 5))
    export(lf, sc)
    diagnostics()
