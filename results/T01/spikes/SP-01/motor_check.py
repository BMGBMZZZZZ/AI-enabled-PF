"""用归档记录复核 M1 电路、方案 A 的逐步回读和 M3 电机端电流。无需现场库。"""
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, SPEC, digest, dump
from records import logfile, matches, raw, read, require, unique

OUT = ROOT/"ft/FT-T01-001/output"


def single(rows, event):
    found, = [r for r in rows if r["event"] == event]
    return found


def historical():
    """原中止进程只核查已取得的两组观察值，不能据此恢复缺失的写后读数。"""
    source = logfile(1, "motor")
    data = raw(source)
    prior = json.loads((OUT/"motor-stop.json").read_text(encoding="utf8"))
    require(data[-1]["event"] == "halt" and digest(source) == prior["log_sha256_lf"]
            and not prior["i_mode_readback_verified"] and not prior["mode_restore_verified"],
            "历史原文或即时回读状态变化")
    a, b, c = [r for r in data if r["event"] == "motor_readback"]
    failed = [r for r in data if r["event"] == "write" and not r["matches"]]
    require([r["requested"] for r in failed] == [.88, .8]
            and all(r["key"] == "cosn" and r["readback"] == b["values"]["cosn"] for r in failed)
            and a["values"] == b["values"] and b["values"]["xm"] == 4 and c["values"]["xm"] == 6,
            "M1 联动读数不同")
    results = []
    for key, row in (("M1c", b), ("M1d", c)):
        v = row["values"]
        require((v["i_mode"], v["i_sat"], v["i_cage"], v["i_cdisp"]) == (1, 0, 0, 0), "超出 M1 电路范围")
        stator = complex(v["rstr"], v["xstr"])

        def impedance(slip):
            rotor = complex(v["rrtrA"]/slip, v["xrtrA"])
            return stator + 1/(1/rotor + 1/(1j*v["xm"]))

        # 用实测转速直接回代；再按额定电流条件用二分法求解，两者分列。
        speed_slip = 1-v["anend"]*v["nppol"]/(60*v["frequ"])
        low, high = 1e-12, 1.
        require(low < speed_slip < high and abs(impedance(low)) > 1 > abs(impedance(high)), "M1 转差率无解")
        for _ in range(80):
            mid = (low+high)/2
            if abs(impedance(mid)) > 1:
                low = mid
            else:
                high = mid
        z, at_speed = impedance(high), impedance(speed_slip)
        theory, conditional = z.real/abs(z), at_speed.real/abs(at_speed)
        live = single(data, key)
        require(live["readback"] == v["cosn"] == prior[key]["pf"] and live["matches"]
                and math.isclose(theory, live["hand"], rel_tol=1e-12)
                and math.isclose(high, live["slip"], rel_tol=1e-12)
                and theory == prior[key]["hand"] and high == prior[key]["slip"]
                and abs(theory/v["cosn"]-1) <= 1e-4 and matches(1/abs(impedance(1)), v["aiazn"]),
                "M1 电路复算与原记录不符")
        results.append(dict(stage=key, sample=row["ref"], test=live["ref"], slip=high, from_speed=speed_slip,
                            calculated_cos=theory, at_measured_speed=conditional, measured_cos=v["cosn"],
                            equivalent_locked_pu=1/abs(impedance(1)), measured_aiazn_pu=v["aiazn"]))
    return results


def rating(data, motor):
    start = single(data, "motor_initial")
    initial = {k:f["value"] for k,f in start["fields"].items()}
    expected = dict(ugn=motor["un_kv"], i_optpn=1, pgn=1000*motor["p_mech_mw"], aiaznshc=motor["i_lr_pu"],
                    rtoxshc=motor["rx"], i_mode=0, cosn=motor["cos_phi"], effic=motor["eff_pct"])
    units = dict(ugn="kV", pgn="kW", sgn="kVA", cosn="", effic="%", anend="rpm", frequ="Hz",
                 aiaznshc="p.u.", rtoxshc="")
    require(start["obj"] == ["TypAsmo","AIPF_M2_A"] and
            all(start["fields"][k]["unit"].strip() == v for k,v in units.items()), "方案 A 初始对象或量纲不同")
    choice = single(data, "candidate")
    steps = [x for x in data if x["event"] == "write" and x["obj"] == start["obj"]]
    require(choice["choice"] == "A" and choice["eligible"] and not choice["errors"] and not choice["mismatches"]
            and choice["order"] == list(expected) and initial["i_mode"] == 1
            and [x["key"] for x in steps] == [*expected, "aiaznshc", "aiaznshc"]
            and [x["key"] for x in data if x["event"] == "observation_window"] == list(expected),
            "电机类型初始状态或写入顺序不同")
    sample = unique((r for r in data if r["event"] == "motor_readback"), "stage")
    formal = read(1)
    built = unique((r for r in formal if r["event"] == "motor_readback"), "stage")
    compare = []
    for key, row in zip(expected, steps[:len(expected)], strict=True):
        item = sample["after_"+key,]
        counterpart = built["after_"+key,]
        declared, end = data[row["line"]-2], data[item["line"]]
        require(declared["event"]=="observation_only" and end["event"]=="observation_window"
                and declared["key"]==end["key"]==key and declared["requested"]==expected[key]
                and declared["tag"]==end["tag"]==item["tag"]=="A0" and not end["paired_errors"]
                and "failure" not in row, "方案 A 写入观察范围不符："+key)
        require(row["requested"] == expected[key] and row["matches"] and matches(row["readback"], expected[key])
                and row["line"]+1 == item["line"] and item["values"][key] == row["readback"]
                and item["values"].keys() == initial.keys() and item["values"] == counterpart["values"],
                "方案 A 回读与正式工程不同："+key)
        compare.append(dict(key=key, trial=item["ref"], formal=counterpart["ref"], fields=len(item["values"])))
    before = sample["after_rtoxshc",]["values"]
    sync = 60*before["frequ"]/before["nppol"]
    derived = before["sgn"]*before["cosn"]*before["effic"]/100
    transition = single(data,"consistency")
    require(before["i_mode"] == 1 and 0 < before["anend"] < sync and 0 < before["effic"] < 100
            and 0 < before["cosn"] <= 1 and transition["matches"] and matches(derived, expected["pgn"])
            and (transition["sync_rpm"],transition["rpm"],transition["pgn_kw"],transition["efficiency_pct"],
                 transition["derived_kw"],transition["relative"]) ==
                (sync,before["anend"],before["pgn"],before["effic"],derived,abs(derived-before["pgn"])/before["pgn"])
            and sample["after_rtoxshc",]["line"] < transition["line"] < steps[5]["line"],
            "切换前额定点不自洽")
    final = sample["M2-2e",]["values"]
    formal_final = single(formal, "motor_final")
    checks = [x for x in data if x["event"]=="rating_check"]
    require([x["stage"] for x in checks]==["M2-2e","M3-initial","M3-final"], "额定点核对轮次不符")
    for trial in checks:
        values = sample[trial["stage"],]["values"]
        delta = {k:abs(values[k]-v)/v for k,v in expected.items() if k not in ("i_mode","i_optpn")}
        require(trial["matches"] and all(values[k] == v for k,v in trial["values"].items())
                and set(trial["values"]) == set(expected)|{"sgn","nppol","frequ","i_trans"}
                and trial["relative"]==delta and max(delta.values())<=1e-6 and trial["reference_kva"]==956.938
                and trial["sgn_relative"]==abs(values["sgn"]-956.938)/956.938<=1e-5,
                "额定点检查与类型回读不符")
    require(final == sample["after_effic",]["values"] == sample["M3-initial",]["values"]
            == sample["M3-final",]["values"] == {k:x["value"] for k,x in formal_final["fields"].items()}
            and all(matches(final[k], u) for k,u in expected.items()) and abs(final["sgn"]/956.938-1) <= 1e-5
            and initial["nppol"] == final["nppol"] and final["i_trans"] == 0, "方案 A 或恢复值不一致")
    p = single(data, "placeholders")
    require(p["keys"]=="anend aiazn amazn amkzn rstr xstr xm rrtrA xrtrA".split()
            and p["initial"] == {k:before[k] for k in p["keys"]} and not p["switch"]
            and set(p["cosn"]) == set(p["effic"]) == {"amazn"}, "方案 A 占位量范围不同")
    for tag, left, right in (("switch", "rtoxshc", "i_mode"), ("cosn", "i_mode", "cosn"), ("effic", "cosn", "effic")):
        x, y = (sample["after_"+k,]["values"] for k in (left, right))
        require(p[tag] == {k:[x[k], y[k]] for k in p["keys"] if x[k] != y[k]}, "占位量变化记录不符")
    return dict(order=compare, fields_per_step=len(initial), consistent_kw=derived, rated_kva=final["sgn"],
                computed_kva=expected["pgn"]/(motor["eff_pct"]/100*motor["cos_phi"]),
                formal_ref=formal_final["ref"], restored_ref=sample["M3-final",]["ref"], restored=True)


def currents(data, motor):
    motor_id = ["ElmAsm", "AIPF_M"]
    bus_id = ["ElmTerm", "AIPF_B11"]
    grid, = SPEC["ext_grids"]
    machine, supply = [r for r in data if r["event"] == "fields"]
    ports = [r for r in data if r["event"] == "port"]
    bus, = [r for r in data if r["event"] == "write" and r["obj"] == bus_id and r["key"] == "uknom"]
    values = {k:x["value"] for k,x in machine["fields"].items()}
    source = {k:x["value"] for k,x in supply["fields"].items()}
    expected = dict(snss=grid["sk_max_mva"], snssmin=grid["sk_min_mva"], rntxn=grid["rx_max"],
                    rntxnmin=grid["rx_min"], x0tx1=grid["x0x1_max"], x0tx1min=grid["x0x1_min"],
                    r0tx0=grid["r0x0_max"], r0tx0min=grid["r0x0_min"], cmax=1.1, cmin=1.)
    require(machine["obj"] == motor_id and supply["obj"] == ["ElmXnet","AIPF_GRID"] and len(ports) == 2
            and all(r["reciprocal"] and r["port"] == "bus1" and r["bus"] == ports[0]["bus"] for r in ports)
            and all(r["bus"].startswith("<REDACTED>\\AIPF_T01_MOTOR2.IntPrj\\")
                    and r["element"].rsplit("\\",1)[0]==r["bus"].rsplit("\\",1)[0]
                    and r["cubicle"]==r["bus"]+"\\"+name+"_port.StaCubic"
                    for r,name in zip(ports,("AIPF_GRID","AIPF_M")))
            and bus["readback"] == motor["un_kv"] and bus["unit"] == "kV" and ports[0]["bus"].endswith("\\AIPF_B11.ElmTerm")
            and [r["element"].split("\\")[-1] for r in ports] == ["AIPF_GRID.ElmXnet","AIPF_M.ElmAsm"]
            and values["typ_id"] == single(data, "motor_initial")["obj"]
            and (values["i_mot"],values["bustp"],values["iNoShcContr"],values["ngnum"],values["outserv"]) == (1,"PQ",0,1,0)
            and matches(values["pgini"],motor["p_el_mw"]) and matches(values["qgini"],motor["q_mvar"])
            and all(matches(source[k],v) for k,v in expected.items()) and grid["rx_max"] == motor["rx"],
            "M3 接线、类型或阻抗不符")
    wanted = dict(iopt_mde=1, iec_pub=2016, iopt_cur=0, iopt_shc="3psc", iopt_allbus=0, shcobj=bus_id,
                  iopt_mot=0, iopt_cdef=0, iopt_tdef=0, Rf=0., Xf=0., iopt_peak="C(1)", Tk=1.)
    command = single(data, "command")
    changes = [r for r in data if r["event"] == "write" and r["obj"] == command["identity"]]
    require(not command["existed"] and len(changes) == len(wanted) and wanted == {r["key"]:r["readback"] for r in changes},
            "M3 命令设置不符")
    rated = 1000*motor["p_mech_mw"]/(motor["eff_pct"]/100*motor["cos_phi"]*math.sqrt(3)*motor["un_kv"])
    external = grid["sk_max_mva"]/(math.sqrt(3)*motor["un_kv"])
    cases = []
    require([x["label"] for x in data if x["event"]=="solve"]==["M3-b","M3-c5","M3-c6"]
            and sum(x["event"]=="measurement" for x in data)==6, "M3 试验顺序或测量次数不同")
    for f, k in zip((r for r in data if r["event"] == "fault"), (6, 5, 6), strict=True):
        # 每个工况取最后一次倍数回读，不能用原文中的试验标签代替。
        writes = [r for r in data[:f["line"]-1] if r["event"] == "write" and r["key"] == "aiaznshc"]
        require(writes[-1]["readback"] == k == f["multiple"] and f["options"] == wanted
                and f["port"] == "bus1" and f["location"] == ports[1]["bus"] and f["measurement"] == ports[1]["element"]
                and f["type_id"] == f["valid_before"] == 0, "M3 倍数、选项或故障身份不符")
        items = data[f["line"]:f["line"]+6]
        require([x["event"] for x in items] == ["window","solve","window","measurement","measurement","contribution"],
                "M3 求解与读数次序不符")
        begin, solve, end, br, bus, saved = items
        require(begin["label"] == f["label"]+"-before" and f["label"] == solve["label"] == end["label"] == saved["label"]
                and all(not w["warnings"] and not w["errors"] and not w["risks"] and not w["zero_substitution"]
                        for w in (begin, end))
                and (solve["rc"], solve["valid"]) == (0, 1) and br["obj"] == motor_id and bus["obj"] == bus_id
                and br["fields"]["m:Ikss"] is None, "M3 求解或测量点不符")
        current, total = br["fields"]["m:Ikss:bus1"], bus["fields"]["m:Ikss"]
        observed = current["value"]*1000
        estimate = 1.1*k*rated
        target = 331.5 if k == 6 else 276.2
        require(current["unit"] == total["unit"] == saved["unit"] == "kA" and observed == saved["motor_a"]
                and saved["variable"] == "m:Ikss:bus1" and saved["multiple"] == k and saved["target_a"] == target
                and total["value"] == saved["total_ka"] and estimate == saved["hand_a"] and rated == saved["rated_a"]
                and saved["relative"] == abs(observed-target)/target
                and math.isfinite(total["value"]) and total["value"] > 0
                and abs(observed/estimate-1) <= .01 and abs(observed/target-1) <= .01, "M3 电流复算不同")
        # 本单母线两路输入 R/X 相同，按同相叠加。合量差只用于解释。
        cases.append(dict(label=f["label"], multiple=k, rated_a=rated, computed_a=estimate, observed_a=observed,
                          estimate_total_ka=external+estimate/1000, observed_total_ka=total["value"],
                          total_residual_ka=total["value"]-(external+estimate/1000),
                          write_ref=writes[-1]["ref"], motor_ref=br["ref"], bus_ref=bus["ref"]))
    restore = single(data, "restore")
    result = single(data,"M3c")
    require(restore["attribute"] == "aiaznshc" and restore["readback"] == 6 and result["identical"]
            and [result[k] for k in ("first_a","reduced_a","restored_a")] == [r["observed_a"] for r in cases]
            and not single(data,"M3d")["changed"] and cases[0]["observed_a"] == cases[-1]["observed_a"] and
            cases[0]["observed_total_ka"] == cases[-1]["observed_total_ka"], "M3 恢复后电流不同")
    return cases


def main():
    motor, = SPEC["motors"]
    data = raw(logfile(1, "motor2"))
    status = single(data, "exit")
    gate = single(data,"motor_gate")
    require(data[-1]["event"] == "complete" and gate["passed"] and gate["stopped"] is None
            and status["exit_code"] == 0 and status["done"] and not status["timeout"] and not status["release_timeout"]
            and all(w["level"] == "WARN" and not w["stop"] and len(w["calls"]) == 1
                    for w in status["workspace_log"]["warnings"])
            and all(r["matches"] and matches(r["readback"],r["requested"]) for r in data if r["event"] == "write")
            and all(not r["errors"] and not r["warnings"] and not r["risk"]
                    for r in data if r["event"] == "observation_window"), "方案 A 未结束或有异常")
    result = dict(historical_m1=historical(), m2=rating(data,motor), m3=currents(data,motor))
    events = {"consistency","placeholders","rating_check","candidate","contribution","M3c","M3d","motor_gate"}
    dump(OUT/"motor2.json", [dict(source=r["line"], **{k:v for k,v in r.items() if k not in ("line","ref")})
                              for r in data if r["event"] in events])
    dump(OUT/"motor-check.json", result)
    print(result)


if __name__ == "__main__":
    main()
