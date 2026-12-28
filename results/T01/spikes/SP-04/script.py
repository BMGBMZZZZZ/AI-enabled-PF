"""逐点 IEC 60909，C01/C02/C04。故障点总量、分相量与电机馈入分列。"""
from contextlib import ExitStack
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import call, check, emit, net, run
from n01 import create_or_open, cases, spec, finish, configure, verify, write
from solve import LF, temporary, execute, loadflow, branches

BASE = dict(iopt_mde=1, iec_pub=2016, iopt_cur=0, iopt_shc="3psc", iopt_allbus=0, shcobj=None,
            iopt_mot=0, iMotor4Min=0, iopt_cdef=0, i_lvtol=10, iopt_tdef=0,
            Rf=0.0, Xf=0.0, iopt_peak="C(1)", Ta=0.1, Tk=1.0)
CHANNELS = {"ikss_ka":"Ikss", "ip_ka":"ip", "ib_ka":"Ib", "ik_ka":"Ik", "ith_ka":"Ith", "skss_mva":"Skss"}


def measure(bus, fault):
    units = {name: "MVA" if name == "Skss" else "kA" for name in CHANNELS.values()}
    notes = ["Ta 取规范默认 0.1 s；Ib 受电机默认极对数影响，仅记录"]
    if fault == "3ph":
        channels = {"m:"+k: v for k, v in units.items()}
        raw = net.read_measurements(bus, " ".join(channels), channels)
        suffix = ""
        impedance = net.inspect(bus, "m:R m:X m:RtoX", "impedance")
        for k, field in impedance.items():
            if field:
                import math
                check(math.isfinite(field["value"]), "等值阻抗非有限")
                if k in ("m:R", "m:X"):
                    check(field["unit"].strip() in ("Ohm", "Ω"), "等值阻抗单位不符")
    else:
        required = {"m:Ikss:"+ph: "kA" for ph in "ABC"}
        raw = net.read_measurements(bus, " ".join(required), required)
        phase = max("ABC", key=lambda ph: raw["m:Ikss:"+ph])
        suffix = ":"+phase
        notes.append("取最大相 "+phase)
        keys = ["m:"+k+suffix for k in units if k != "Ikss"]
        extra = net.read_measurements(bus, " ".join(keys), {})
        for k in extra:
            check(call(bus, "GetAttributeUnit", k).strip() == units[k.split(":")[1]], "相量单位不符")
        raw.update(extra)
        missing = [k for k in keys if k not in raw]
        if missing:
            notes.append("PF 未提供 " + " ".join(missing))
    row = {key: raw.get("m:"+var+suffix, "") for key, var in CHANNELS.items()}
    check(row["ikss_ka"] > 0, "带电母线无故障电流")
    return dict(**row, note="；".join(notes))


def trial(app, pf):
    m = create_or_open(app)
    plan = [cases[cid] for cid in ("N01-C01", "N01-C02", "N01-C04")]
    expected = [(c["case_id"], loc, ft) for c in plan for ft in c["sc_fault_types"].split(";")
                for loc in c["sc_locations"].split(";")]
    emit("plan", cases=plan, keys=expected)
    completed, maximum = [], {}
    with ExitStack() as saved:
        saved.enter_context(temporary(m.lf, LF))
        saved.enter_context(temporary(m.sc, BASE))
        for case in plan:
            cid, outage = case["case_id"], case["outage"]
            minimum = case["sc_minmax"] == "min"
            with ExitStack() as state:
                if outage:
                    obj = m.obj[outage]
                    state.enter_context(temporary(obj, ["outserv"]))
                    write(obj, "outserv", 1)
                topology = {x["name"]: net.get(m.obj[x["name"]], "outserv") for x in spec["lines"]}
                emit("topology", case_id=cid, outserv=topology)
                check(all(v == int(k == outage) for k, v in topology.items()), "线路状态不符")
                if minimum:
                    for name, t in spec["line_types"].items():
                        typ = m.typ[name]
                        state.enter_context(temporary(typ, ["rtemp"]))
                        write(typ, "rtemp", float(t["end_temp_c"]))
                        net.inspect(typ, "rline xline alpha rtemp tmax", "thermal_inputs")
                alive = {r["bus"] for r in loadflow(m, pf, cid)}
                check(alive == {b["name"] for b in spec["buses"]} - ({"F2A"} if outage else set()),
                      "带电拓扑不符")
                branches(m, cid, alive)
                options = dict(BASE, iopt_cur=int(minimum))
                configure(m.sc, **{k:v for k,v in options.items() if k != "shcobj"})
                for ft in case["sc_fault_types"].split(";"):
                    code, fault_id = {"3ph": ("3psc", 0), "1ph_g": ("spgf", 1)}[ft]
                    write(m.sc, "iopt_shc", code)
                    for loc in case["sc_locations"].split(";"):
                        key = (cid, loc, ft)
                        check(loc in alive and key not in completed, "故障位置失电或重复")
                        bus = m.obj[loc]
                        write(m.sc, "shcobj", bus)
                        check(call(m.sc, "GetFaultType") == fault_id, "相制不符")
                        label = "|".join(key)
                        emit("fault", label=label, fault_id=fault_id, path=net.path(m.project, bus))
                        execute(m, pf, "sc", label, dict(options, iopt_shc=code, shcobj=bus))
                        result = measure(bus, ft)
                        current = result["ikss_ka"]
                        if minimum:
                            emit("minmax", label=label, minimum=current, maximum=maximum[loc, ft])
                            check(current <= maximum[loc, ft], "最小短路电流大于最大值")
                        elif not outage:
                            maximum[loc, ft] = current
                        if loc == "F2A" and ft == "3ph":
                            motor = m.obj["M_F2A"]
                            attr = "m:Ikss:bus1"
                            if minimum and not call(motor, "HasAttribute", attr):
                                emit("excluded_motor", label=label, channel_available=False)
                            else:
                                v = net.read_measurements(motor, attr, {attr: "kA"})[attr]
                                check(v == 0 if minimum else v > 0, "电机馈入与参与选项矛盾")
                        row = dict(case_id=cid, location=loc, fault_type=ft, method=case["sc_method"],
                                   minmax=case["sc_minmax"], purpose="保护灵敏度" if minimum else "设备选型",
                                   confidence="B", **result)
                        emit("sc_results", row=row)
                        completed.append(key)
    check(completed == expected, "故障计划有缺口")
    verify(m)
    emit("coverage", planned=len(expected), completed=len(completed), failed=0, unevaluated=0)
    finish(m, pf)


if __name__ == "__main__":
    run(__file__, trial)
