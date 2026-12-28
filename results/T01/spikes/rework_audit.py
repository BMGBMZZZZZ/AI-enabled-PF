"""离线核对路径三的进程、写读、重建与属性证据。"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
from pathlib import Path
import sys

SPIKES = Path(__file__).resolve().parent
sys.path.insert(0, str(SPIKES))
from evidence import ROOT, digest, dump, read_csv
from records import raw, require, same, validate, write


def events(rows, event):
    return [r for r in rows if r["event"] == event]


def one(rows, event):
    items = events(rows, event)
    require(len(items) == 1, "缺失或重复事件：" + event)
    return items[0]


def timing_key(call):
    return (str(call["start_ms"]), str(call["end_ms"]))


def trace_pairs(folder, report, rows):
    pairs = [r for r in rows if r["event"] in ("write", "mode")]
    with (folder / report["trace"]).open(encoding="utf-8", newline="") as f:
        calls = list(csv.DictReader(f, delimiter="\t"))
    require([int(c["id"]) for c in calls] == list(range(1, report["calls"] + 1)), "时序调用号不完整")
    timed = {(c["method"], c["start_unix_ms"], c["end_unix_ms"]): c for c in calls}
    counts = Counter(c["method"] for c in calls)
    require(counts["SetAttribute"] == len(events(rows, "write")) and
            counts["SetAttributeModeInternal"] == len(events(rows, "mode")), "调用与写入记录数量不同")
    receipts = []
    for pair, attempt, got in zip(pairs, events(rows, "write_attempt"),
                                  events(rows, "write_read_returned"), strict=True):
        set_method, get_method = ("SetAttribute", "GetAttribute") if pair["event"] == "write" else (
            "SetAttributeModeInternal", "IsAttributeModeInternal")
        set_call = timed.get((set_method, *timing_key(pair["write"])))
        get_call = timed.get((get_method, *timing_key(pair["read"])))
        require(set_call and get_call and int(get_call["id"]) == int(set_call["id"]) + 1 and
                get_call["end_source"] == set_call["end_source"] == "worker", "写与读之间出现其他调用")
        require(attempt["key"] == got["key"] == pair["key"] and
                attempt["method"] == set_method and got["method"] == get_method and
                same(attempt["requested"], pair["requested"]) and
                same(got["read"], pair["read"]) and same(got["write"], pair["write"]) and
                attempt["line"] < got["line"] < pair["line"], "写入证据错位")
        receipts.append(dict(ref=pair["ref"], set_call=int(set_call["id"]), get_call=int(get_call["id"]),
                             target=pair["key"] or pair["reason"], readback_available=pair["readback_available"],
                             matches=pair["matches"]))
    return calls, receipts


def stage(folder, phase, *, halted=False):
    location = folder / phase
    path = location / "log.txt"
    rows = raw(path)
    run = rows[0]
    require(run["event"] == "run" and run["phase"] == phase and run["pf_version"] == "24.0.2.0"
            and run["python"] == "3.12.10" and run["bits"] == 64 and run["timeout_s"] == 120,
            "现场运行身份或环境不符：" + phase)
    sources = one(rows, "sources")["sha256_lf"]
    require(all(digest(ROOT.parents[1] / name) == sha for name, sha in sources.items()),
            "运行入口或案例摘要不相符：" + phase)
    workspace = one(rows, "workspace")
    require(workspace["identity_verified"] and workspace["new"] == run["fresh"], "工作库身份不明")
    if run["fresh"]:
        require(workspace["initially_empty"] and one(rows, "clean_database")["projects"] == 0,
                "没有空库新建证据")
    exits = events(rows, "exit")
    require(len(exits) in (1, 2), "现场工作进程数量异常")
    for e in exits:
        require(digest(location / e["stderr"]) == e["stderr_sha256_lf"], "标准错误摘要不符")
    if len(exits) == 2:
        first = exits[0]
        require(first["phase"] == "starting" and first["exit_code"] == 0xC0000409
                and all(first["windows_event"].values()) and not first["timeout"]
                and one(rows, "retry")["same_workspace"], "不能作为允许的启动崩溃重试")
    last = exits[-1]
    require(not last["timeout"] and not last["release_timeout"], "不能录用超时工作进程")
    pair_rows = [r for r in rows if r["pid"] == last["worker"]]
    calls, receipts = trace_pairs(location, last, pair_rows)
    original = one(rows, "original_mode")["mode"]
    modes = events(rows, "mode")
    require([(m["reason"], m["requested"], m["readback"], m["matches"]) for m in modes] ==
            [("internal", 1, True, True), ("restore", original, original, True)], "访问模式未核实")
    connected = one(rows, "connected")
    require(all(connected[k] is True for k in ("workspace_matches", "installation_matches", "no_project")),
            "连接身份未核实")
    require(rows[-2]["event"] == "preflight" or not halted, "中止后的进程检查缺失")
    last_preflight = events(rows, "preflight")[-1]
    require(not last_preflight["engines"] and last_preflight["other_python_engines"] == 0,
            "工作进程退出后仍有引擎")
    if halted:
        require(last["exit_code"] == 1 and not last["done"] and rows[-1]["event"] == "halt"
                and not events(rows, "complete"), "预期中止没有失败关闭")
        failure = one(rows, "write_gate_closed")
        failed = [r for r in receipts if not r["matches"]]
        if failed:
            require(len(failed) == 1, "中止前有多个未核实写入")
            last_business = failed[0]["get_call"]
        else:
            last_business = max(r["get_call"] for r in receipts if r["target"] != "restore")
        after = [c["method"] for c in calls[last_business:]]
        require(not set(after) & {"SetAttribute", "Execute", "CommitTransaction", "CreateObject", "Activate", "Delete"}
                and after.count("SetAttributeModeInternal") == 1, "隔离后仍写入或求解")
        require(failure["line"] < modes[-1]["line"], "门禁在访问模式恢复后才关闭")
    else:
        selected = [r for r in rows if len(exits) == 1 or r["pid"] != exits[0]["worker"]]
        selected = [r for r in selected if r is not exits[0] or len(exits) == 1]
        validate(selected)
        require(all(r["matches"] and r["readback_available"] for r in receipts)
                and not events(rows, "write_gate_closed"), "成功阶段存在缺读或隔离")
    summary = dict(file=path.relative_to(ROOT).as_posix(), sha256_lf=digest(path),
                   library=run["work_library"], fresh=run["fresh"], worker=last["worker"],
                   calls=last["calls"], pairs=len(receipts), workspace_warnings=last["workspace_log"]["warnings"],
                   solves=dict(Counter(r["kind"] for r in events(rows, "solve"))),
                   exits=[e["exit_code"] for e in exits], qualified=not halted)
    return rows, summary, receipts


def check_stop(folder):
    rows, result, receipts = stage(folder, "p03-stop", halted=True)
    marker = one(rows, "injected_failure")
    require(marker["kind"] == "command_restore_read" and marker["called_native_get"] is False,
            "不是计划内的命令恢复失败")
    bad, = [r for r in events(rows, "write") if not r["matches"]]
    require(bad["key"] == "iopt_lim" and bad["obj"][0] == "ComLdf" and bad["requested"] == 0
            and not bad["readback_available"] and "failure" not in bad["write"] and "failure" in bad["read"]
            and one(rows, "write_gate_closed")["reason"] == "read_error", "误认其他故障为计划注入")
    require(any(not r["verified"] for r in events(rows, "restore"))
            and any(not r["verified"] for r in events(rows, "restored_state")), "缺少未恢复标记")
    return rows, dict(**result, reason="模拟命令恢复读失败", original_ref=bad["ref"],
                      excluded_solves=len(events(rows, "solve"))), receipts


def unassigned_n04(location):
    """复核父进程拒收的首批 N04；计算返回成功不允许提升结果资格。"""
    path = location / "log.txt"
    rows = raw(path)
    report = one(rows, "exit")
    require(rows[0]["phase"] == "n04-rebuild" and rows[0]["fresh"] and
            rows[-1]["event"] == "halt" and "归属不明" in rows[-1]["message"]
            and report["exit_code"] == 0 and report["done"] and not report["timeout"]
            and not events(rows, "complete"), "不是日志归属导致的 N04 整批拒收")
    require(digest(location / report["stderr"]) == report["stderr_sha256_lf"], "标准错误摘要不符")
    calls, pairs = trace_pairs(location, report, [r for r in rows if r["pid"] == report["worker"]])
    unresolved = [w for w in report["workspace_log"]["warnings"] if len(w["calls"]) != 1]
    require(unresolved and not any(w["stop"] for w in report["workspace_log"]["warnings"]),
            "首批存在不同的停止原因")
    gaps = []
    for warn in unresolved:
        stamp = round(datetime.fromisoformat(warn["at"]).timestamp() * 1000)
        require(not warn["calls"] and not any(int(r["start_unix_ms"]) <= stamp <= int(r["end_unix_ms"])
                                             for r in calls), "不应把告警指派给单一调用")
        before = max((r for r in calls if int(r["end_unix_ms"]) < stamp),
                     key=lambda r: int(r["end_unix_ms"]), default=None)
        after = min((r for r in calls if stamp < int(r["start_unix_ms"])),
                    key=lambda r: int(r["start_unix_ms"]), default=None)
        gaps.append(dict(warning=warn, preceding_call=before, following_call=after,
                         ms_after_preceding_end=None if before is None else stamp - int(before["end_unix_ms"]),
                         ms_before_following_begin=None if after is None else int(after["start_unix_ms"]) - stamp))
    solves = events(rows, "solve")
    require(len(solves) == 14 and all(r["accepted"] for r in solves), "首批实际求解范围不同")
    return dict(file=path.relative_to(ROOT).as_posix(), sha256_lf=digest(path), worker=report["worker"],
                calls=len(calls), pairs=len(pairs), worker_exit_code=report["exit_code"],
                solves_excluded=len(solves), result_admissible=False, unassigned=gaps)


def checkpoints(*logs):
    found = [r for rows in logs for r in events(rows, "baseline_checkpoint")]
    normal = [{k: v for k, v in r.items() if k not in ("at", "pid", "label", "ref", "line")} for r in found]
    require(found and all(same(r, normal[0]) for r in normal), "命令、模型身份、控制或基线状态不相等")
    return [r["ref"] for r in found]


def model_comparisons(rows):
    # 有多个输入回读阶段时，前后每轮都必须完整且逐值一致。
    result, checked = [], []
    for r in rows:
        if r["event"] == "comparison":
            result.append({k: v for k, v in r.items() if k not in ("at", "pid", "ref", "line")})
        elif r["event"] == "readback_summary":
            require(r["checked"] == len(result) and not r["differences"] and all(v["matches"] for v in result),
                    "输入回读条数或结果不符")
            checked.append(result)
            result = []
    require(checked and not result and all(same(v, checked[0]) for v in checked), "输入回读未完全对应")
    return checked[0]


def groups(rows, label):
    cases = []
    for p in events(rows, "plan"):
        if p["run"] != label:
            continue
        cid = p["case"]["case_id"]
        tail = next(r for r in rows[p["line"]:] if r["event"] == "coverage")
        require(tail["case_id"] == cid and tail["completed"] == tail["planned"] == len(p["keys"])
                and tail["failed"] == tail["unevaluated"] == 0, "工况计划与覆盖不符")
        scope = rows[p["line"]:tail["line"] - 1]
        values = [r["row"] for r in scope if r["event"] in ("lf_bus", "lf_branch", "sc_results")]
        channels = [(r["obj"], r["fields"]) for r in events(scope, "measurement")]
        cases.append((cid, values, channels))
    return cases


def check_rebuild(folder):
    stopped, failed, pairs = check_stop(folder)
    rebuilt, solved, new_pairs = stage(folder, "p04-rebuild")
    reopened, later, reopen_pairs = stage(folder, "p04-reopen")
    require(failed["library"] != solved["library"] == later["library"] and solved["fresh"] and not later["fresh"]
            and len({failed["worker"], solved["worker"], later["worker"]}) == 3,
            "失败库参与了重建或重开")
    refs = checkpoints(stopped, rebuilt, reopened)
    wanted = model_comparisons(stopped)
    require(same(wanted, model_comparisons(rebuilt)) and same(wanted, model_comparisons(reopened)),
            "重建前后模型读数不同")
    old = raw(ROOT / "spikes/SP-06/output.txt")
    reference = groups(old, "direct")
    actual = groups(rebuilt, "p04-rebuilt")
    ids = [r[0] for r in actual]
    require(ids == ["N02-C01", "N02-C03", "N02-C05", "N02-C01"] and same(reference, actual)
            and same(actual[0], actual[-1]), "重建后结果与历史 SP-06 有差异")
    require(not events(reopened, "solve") and one(reopened, "delete")["absent"], "重开范围或清理不符")
    return dict(stopped=failed, rebuilt=solved, reopened=later, field_count=len(wanted),
                baseline_refs=refs, exact_against_sp06=True, exact_first_last=True, cases=ids,
                result_rows=[len(r[1]) for r in actual],
                measurements=[sum(len(fields) for _, fields in r[2]) for r in actual]), {
                    "p03-stop": pairs, "p04-rebuild": new_pairs, "p04-reopen": reopen_pairs}


def property_evidence(out):
    ledger = read_csv(ROOT / "ft/write-ledger.csv")
    completed = defaultdict(list)
    for n, row in enumerate(ledger, 2):
        if row["action"] == "SetAttribute" and row["status"] == "complete":
            require(int(row["read_call"]) == int(row["call"]) + 1 and row["source"],
                    "历史完成批属性读写索引无效")
            completed[row["pf_class"], row["attribute"]].append((n, row))
    rows = []
    for fact in read_csv(ROOT / "facts/evidence.csv"):
        key = fact["pf_class"], fact["pf_name"]
        matches = completed[key]
        model = [r for r in matches if r[1]["model_line"]]
        basis = "建模写入" if model else "其他完成批写入" if matches else "无完成批直接写入"
        first = (model or matches)[0] if matches else None
        rows.append(dict(fact_id=fact["fact_id"], pf_class=key[0], attribute=key[1],
                         history=fact["evidence_status"], direct_basis=basis,
                         read_sample=fact["first_direct_complete"],
                         ledger_line=first[0] if first else "", write_sample=first[1]["source"] if first else "",
                         product_write_permission="未授予"))
    require(len(rows) == len({(r["pf_class"], r["attribute"]) for r in rows}) == 623, "候选属性不完整")
    mixed = Counter(r["direct_basis"] for r in rows if r["history"] == "mixed")
    require(mixed == {"建模写入": 78, "其他完成批写入": 25, "无完成批直接写入": 56},
            "混合来源与送审审计不符")
    tag = {(r["pf_class"], r["attribute"]): r for r in rows}
    require(tag["TypSym", "xdss"]["direct_basis"] == "无完成批直接写入"
            and tag["TypSym", "xdsss"]["direct_basis"] == "建模写入", "同步机属性证据串用")
    write(out / "property-evidence.csv", rows)
    return dict(candidates=len(rows), mixed=sum(mixed.values()), mixed_basis=dict(mixed),
                permissions_granted=0, ordinary=tag["TypSym", "xdss"], saturated=tag["TypSym", "xdsss"])


def motor_and_sync(folder):
    rejected, rejection, rejection_pairs = stage(folder, "p01-default", halted=True)
    mismatch, = [r for r in events(rejected, "write") if not r["matches"]]
    require(mismatch["key"] == "cosn" and mismatch["readback_available"] and not events(rejected, "solve"),
            "默认模式工况没有得到可核验的不符")
    motor, trial, trial_pairs = stage(folder, "p01-motor")
    reopened, after, after_pairs = stage(folder, "p01-reopen")
    check_points = checkpoints(motor, reopened)
    require(trial["library"] != rejection["library"] and trial["library"] == after["library"]
            and trial["worker"] != after["worker"] and one(reopened, "delete")["absent"], "电机未独立重开核对")
    require(same(one(motor, "motor_baseline")["fields"], one(reopened, "motor_reopened")["fields"]),
            "重开后类型字段不同")
    observations = events(motor, "motor_contribution")
    require([r["stage"] for r in observations] == ["before", "trial", "restored"] and
            all(r["matches"] for r in observations) and observations[0]["measured_a"] == observations[2]["measured_a"]
            and observations[1]["measured_a"] < observations[0]["measured_a"], "电机自身电流或恢复不符")
    ordinary, sync, sync_pairs = stage(folder, "p02-ordinary", halted=True)
    target, = [r for r in events(ordinary, "write") if r["key"] == "xdss"]
    errors = [w for w in sync["workspace_warnings"] if w["level"] == "ERROR"]
    require(not events(ordinary, "solve") and not any(r["key"] == "xdsss" for r in events(ordinary, "write"))
            and sync["fresh"] and errors and all(w["category"] == "原生模块-5101be85ce07" and w["stop"]
                                              for w in errors), "同步机探针越界或出现计划外故障")
    return dict(default_motor=rejection, default_motor_readback=mismatch["readback"], motor=trial,
                motor_reopened=after, motor_checkpoints=check_points, current=observations,
                ordinary_sync=sync, ordinary_attempt=target,
                ordinary_authorized=False, product_permissions_granted=0), {
                    "p01-default": rejection_pairs, "p01-motor": trial_pairs,
                    "p01-reopen": after_pairs, "p02-ordinary": sync_pairs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("stop", "rebuild", "properties", "machines", "n04-warning", "n04"))
    parser.add_argument("folder", type=Path, help="本轮日志目录，或专项现场证据目录")
    parser.add_argument("out", type=Path, help="新建的离线核查输出目录")
    args = parser.parse_args()
    args.folder = args.folder.resolve()
    require(not args.out.exists(), "离线核查目标应为空")
    if args.action == "stop":
        _, summary, one_stage = check_stop(args.folder)
        receipts = {"p03-stop": one_stage}
    elif args.action == "rebuild":
        summary, receipts = check_rebuild(args.folder)
    elif args.action == "properties":
        summary, receipts = property_evidence(args.out), {}
    elif args.action == "machines":
        summary, receipts = motor_and_sync(args.folder)
    elif args.action == "n04-warning":
        summary, receipts = unassigned_n04(args.folder), {}
    else:
        from rework_n04 import check_n04
        summary, receipts = check_n04(args.folder, args.out)
    dump(args.out / "summary.json", summary)
    for phase, records in receipts.items():
        write(args.out / (phase + "-pairs.csv"), records)
    print("已核对：" + args.action)


if __name__ == "__main__":
    main()
