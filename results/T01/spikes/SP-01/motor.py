"""SP-01 专项：同一新工程、一次连接，按 M1→M2→M3 逐项判定。"""
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import call, check, emit, net

PROJECT = "AIPF_T01_MOTOR"
GRID = "AIPF_MOTOR_GRID"
KEYS = ("i_mode i_optpn i_cage i_sat i_cdisp nppol frequ ugn sgn pgn cosn effic "
        "anend aiazn aiaznshc rtoxshc rstr xstr xm rrtrA xrtrA i_trans")
SPEC = json.loads(lab.SOURCE.read_text(encoding="utf-8-sig"))
MOTOR, = SPEC["motors"]
RATINGS = dict(ugn=float(MOTOR["un_kv"]), pgn=1000*MOTOR["p_mech_mw"], cosn=MOTOR["cos_phi"],
               effic=float(MOTOR["eff_pct"]), aiaznshc=MOTOR["i_lr_pu"], rtoxshc=MOTOR["rx"])
ORDER = "i_mode ugn i_optpn pgn cosn effic aiaznshc rtoxshc".split()


def relative(actual, ref):
    return abs(actual-ref)/abs(ref)


def circuit(values):
    """令 x=Rr/s，D=Xr+Xm，将 |Z|²=1 展开为关于 x 的二次方程。"""
    rs, xs, xm, rr, xr = (values[k] for k in ("rstr", "xstr", "xm", "rrtrA", "xrtrA"))
    d = xr + xm
    a = rs*rs + (xs+xm)**2 - 1
    b = 2*rs*xm*xm
    c = (xs*d + xr*xm)**2 + (rs*rs-1)*d*d
    roots = []
    if a and b*b >= 4*a*c:
        roots = [(-b + sign*math.sqrt(b*b-4*a*c))/(2*a) for sign in (-1, 1)]
    elif not a and b:
        roots = [-c/b]
    slips = sorted(rr/x for x in roots if x and 0 < rr/x <= 1)
    if not slips:
        return dict(slips=[], matches=False)
    slip = slips[0]
    rotor = complex(rr/slip, xr)
    z = complex(rs, xs) + rotor*1j*xm/(rotor+1j*xm)
    hand = z.real/abs(z)
    error = relative(hand, values["cosn"])
    return dict(slips=slips, slip=slip, z_pu=[z.real, z.imag], current_pu=abs(1/z),
                hand=hand, readback=values["cosn"], relative=error, matches=error <= 1e-4)


class Observation:
    """只有在专项工程现建的这三个类型上允许非严格的观察写入。"""
    def __init__(self, m, tag):
        check(net.PROJECT == PROJECT and call(m.app, "GetActiveProject") == m.project
              and net.name(m.project) == PROJECT and tag in ("default", "mode0", "mode2"),
              "观察对象越界")
        self.tag = tag
        self.obj = net.create(m.equip, "TypAsmo", "AIPF_" + tag)
        emit("type_path", tag=tag, path=net.path(m.project, self.obj))
        fields = net.inspect(self.obj, KEYS, "motor_initial")
        self.keys = [key for key, item in fields.items() if item is not None]
        self.initial = {key: fields[key]["value"] for key in self.keys}
        emit("initial", tag=tag, values=self.initial, **{"无此属性": [k for k in fields if k not in self.keys]})
        for key, unit in {"ugn": "kV", "sgn": "kVA", "pgn": "kW", "effic": "%", "frequ": "Hz",
                          "aiaznshc": "p.u.", "cosn": "", "rtoxshc": ""}.items():
            check(fields[key] and fields[key]["unit"].strip() == unit, "额定参数单位不符：" + key)

    def read(self, stage):
        values = {k: net.get(self.obj, k) for k in self.keys}
        emit("motor_readback", tag=self.tag, stage=stage, values=values)
        return values

    def observe(self, key, value):
        allowed = ("cosn", "xm") if self.tag == "default" else ORDER
        check(net.PROJECT == PROJECT and key in allowed and key in self.keys, "专项观察写入越界")
        emit("observation_only", tag=self.tag, key=key, requested=value, mismatch_allowed=True)
        net.write(self.obj, key, value, exact=False)
        return self.read("after_" + key)


def m1(m, pf):
    t = Observation(m, "default")
    check(t.initial["i_mode"] == 1, "本机默认输入模式已变化")
    first = t.observe("cosn", RATINGS["cosn"])
    second = t.observe("cosn", 0.80)
    lab.window(m.app, pf, "M1-b", clear=True)
    required = ("rstr", "xstr", "xm", "rrtrA", "xrtrA")
    if not all(k in t.initial for k in required):
        emit("M1c", matches=False, reason="缺少等值电路实测输入")
        return False
    baseline = {**t.initial, "cosn": second["cosn"]}
    hand = circuit(baseline)
    same = all(row[k] == baseline[k] for row in (first, second) for k in (*required, "i_mode", "cosn"))
    emit("M1c", original_inputs={k: baseline[k] for k in required}, first=first["cosn"],
         same_readback_and_inputs=same, **hand)
    if not (same and hand["matches"]):
        return False
    target = 1.5*t.initial["xm"]
    changed = t.observe("xm", target)
    lab.window(m.app, pf, "M1-d", clear=True)
    calc = circuit(changed)
    effective = (relative(changed["xm"], target) <= 1e-6 and changed["cosn"] != second["cosn"]
                 and all(changed[k] == baseline[k] for k in ("rstr", "xstr", "rrtrA", "xrtrA", "i_mode")))
    emit("M1d", xm=changed["xm"], changed=effective, **calc)
    return effective and calc["matches"]


def rated(t, stage, values):
    errors = {k: relative(values[k], v) for k, v in RATINGS.items()}
    error_s = relative(values["sgn"], 956.938)
    ok = (max(errors.values()) <= 1e-6 and error_s <= 1e-5 and values["i_mode"] == int(t.tag[-1])
          and values["i_optpn"] == 1 and values["nppol"] == t.initial["nppol"])
    emit("rating_check", tag=t.tag, stage=stage, values={k: values[k] for k in
         (*ORDER, "sgn", "nppol", "frequ", "i_trans")}, relative=errors, sgn_relative=error_s,
         reference_kva=956.938, matches=ok)
    return ok


def m2(m, pf):
    candidates = {}
    for mode in (0, 2):
        t = Observation(m, f"mode{mode}")
        targets = dict(i_mode=mode, i_optpn=1, **RATINGS)
        for key in ORDER:
            t.observe(key, targets[key])
        values = t.read("M2-final")
        if rated(t, "M2-final", values):
            candidates[mode] = t
        lab.window(m.app, pf, t.tag, clear=True)
    # 技术参考 1.1.2.1 的额定点输入；本机 Dgs/V7.X/Example1.dgs 在模式 0 给定额定点。
    chosen = candidates.get(0, candidates.get(2))
    emit("M2c", eligible=list(candidates), selected=chosen.tag if chosen else None, order=ORDER)
    return chosen


def minimal_grid(m, t):
    source, = SPEC["ext_grids"]
    m.bus = net.create(m.grid, "ElmTerm", "AIPF_B11")
    m.source = net.create(m.grid, "ElmXnet", "AIPF_GRID")
    m.motor = net.create(m.grid, "ElmAsm", "AIPF_M")
    net.configure(m.grid, frnom=float(SPEC["f_hz"]))
    net.configure(m.bus, uknom=RATINGS["ugn"])
    net.configure(m.source, bustp="SL", usetp=source["u_set_pu"], phiini=0.0,
                  snss=float(source["sk_max_mva"]), snssmin=float(source["sk_min_mva"]),
                  rntxn=source["rx_max"], rntxnmin=source["rx_min"],
                  x0tx1=source["x0x1_max"], r0tx0=source["r0x0_max"],
                  x0tx1min=source["x0x1_min"], r0tx0min=source["r0x0_min"], cmax=1.1, cmin=1.0)
    net.configure(m.motor, typ_id=t.obj, i_mot=1, bustp="PQ", pgini=MOTOR["p_el_mw"],
                  qgini=MOTOR["q_mvar"], iNoShcContr=0)
    for obj in (m.source, m.motor):
        net.connect(m, m.bus, obj, "bus1", net.name(obj) + "_port")
    net.inspect(m.motor, "typ_id i_mot bustp pgini qgini iNoShcContr ngnum outserv")
    net.inspect(m.source, "snss snssmin rntxn rntxnmin x0tx1 x0tx1min r0tx0 r0tx0min cmax cmin")
    for obj in (m.bus, m.source, m.motor):
        check(call(m.app, "GetCalcRelevantObjects", "*."+call(obj, "GetClassName"), 0) == [obj],
              "最小网络对象不唯一")
    m.sc = net.command(m.app, m.case, "ComShc")
    m.options = dict(iopt_mde=1, iec_pub=2016, iopt_cur=0, iopt_shc="3psc", iopt_allbus=0,
                     shcobj=m.bus, iopt_mot=0, iopt_cdef=0, iopt_tdef=0, Rf=0.0, Xf=0.0,
                     iopt_peak="C(1)", Tk=1.0)
    net.inspect(m.sc, " ".join(m.options), "original_options")
    net.configure(m.sc, **m.options)


def contribution(m, pf, t, label, multiple):
    opts = {key: net.get(m.sc, key) for key in m.options}
    fault = call(m.sc, "GetFaultType")
    check(opts == m.options and fault == 0 and net.get(m.motor, "typ_id") == t.obj
          and net.get(t.obj, "aiaznshc") == multiple, "短路命令、类型或堵转倍数不符")
    call(m.app, "ResetCalculation")
    before = call(m.app, "IsShcValid")
    emit("fault", label=label, type_id=fault, valid_before=before, multiple=multiple,
         options={k: net.value(v) for k, v in opts.items()}, location=net.path(m.project, m.bus),
         measurement=net.path(m.project, m.motor), port="bus1")
    check(before == 0, "前次短路未失效")
    lab.window(m.app, pf, label + "-before", clear=True)
    rc = call(m.sc, "Execute")
    valid = call(m.app, "IsShcValid")
    emit("solve", label=label, rc=rc, valid=valid)
    lab.window(m.app, pf, label, clear=True)
    check(rc == 0 and valid == 1, "短路求解无效")
    branch = net.read_measurements(m.motor, "m:Ikss:bus1 m:Ikss", {})
    key = "m:Ikss:bus1" if "m:Ikss:bus1" in branch else "m:Ikss"
    check(key in branch, "电动机贡献缺失")
    unit = call(m.motor, "GetAttributeUnit", key).strip()
    check(unit in ("A", "kA"), "支路电流单位不明")
    amps = branch[key] * (1000 if unit == "kA" else 1)
    total = net.read_measurements(m.bus, "m:Ikss", {"m:Ikss": "kA"})["m:Ikss"]
    rated_a = RATINGS["pgn"]/(RATINGS["effic"]/100*RATINGS["cosn"]*math.sqrt(3)*RATINGS["ugn"])
    hand = 1.10*multiple*rated_a
    target = 331.5 if multiple == 6 else 276.2
    error = relative(amps, target)
    emit("contribution", label=label, variable=key, unit=unit, total_ka=total, motor_a=amps,
         rated_a=rated_a, hand_a=hand, target_a=target, relative=error, multiple=multiple)
    return amps, error <= .01 and relative(amps, hand) <= .01


def m3(m, pf, t):
    minimal_grid(m, t)
    original = t.read("M3-initial")
    if not rated(t, "M3-initial", original):
        return "M3-initial"
    first, ok = contribution(m, pf, t, "M3-b", 6)
    if not ok:
        return "M3-b"
    try:
        net.write(t.obj, "aiaznshc", 5.0)
        reduced, ok = contribution(m, pf, t, "M3-c5", 5)
    finally:
        restored = net.write(t.obj, "aiaznshc", original["aiaznshc"])
        emit("restore", attribute="aiaznshc", readback=restored)
    if not ok:
        return "M3-c5"
    final, ok = contribution(m, pf, t, "M3-c6", 6)
    emit("M3c", first_a=first, reduced_a=reduced, restored_a=final, identical=first == final)
    if not (ok and first == final):
        return "M3-c6"
    after = t.read("M3-final")
    differences = {k: [original[k], after[k]] for k in original if original[k] != after[k]}
    emit("M3d", changed=differences)
    if not rated(t, "M3-final", after) or differences:
        return "M3-d"
    return None


def cleanup_enums(app):
    net.PROJECT, net.GRID = "AIPF_T01_ENUMS", "AIPF_ENUM_GRID"
    user = call(app, "GetCurrentUser")
    old = call(user, "GetContents", net.PROJECT + ".IntPrj", 0)
    emit("previous_project", name=net.PROJECT, count=len(old))
    if old:
        check(len(old) == 1 and call(old[0], "GetParent") == user, "旧试验工程不唯一")
        project = net.verify(old[0], "IntPrj", net.PROJECT)
        check(call(project, "Activate") == 0 and call(app, "GetActiveProject") == project,
              "旧试验工程核查失败")
        grids = call(project, "GetContents", net.GRID + ".ElmNet", 1)
        emit("previous_identity", path=net.path(project, project), grids=[net.path(project, g) for g in grids])
        if len(grids) == 1 and net.name(grids[0]) == net.GRID:
            net.delete(app, project)
        else:
            check(call(project, "Deactivate") == 0 and call(app, "GetActiveProject") is None, "停用失败")
            emit("retained", name=net.PROJECT, reason="未能核实旧工程自建电网，保留")


def trial(app, pf):
    cleanup_enums(app)
    net.PROJECT, net.GRID = PROJECT, GRID
    project, case, grid = net.new_grid(app)
    m = SimpleNamespace(app=app, project=project, case=case, grid=grid,
                        equip=call(app, "GetProjectFolder", "equip", 1))
    stopped = "M1"
    if m1(m, pf):
        chosen = m2(m, pf)
        stopped = m3(m, pf, chosen) if chosen else "M2-c"
    emit("motor_gate", stopped=stopped, passed=stopped is None)
    lab.window(app, pf, "before_delete", clear=True)
    check(call(app, "GetActiveProject") == project and net.name(grid) == GRID
          and call(project, "GetContents", GRID + ".ElmNet", 1) == [grid], "清理前身份不符")
    net.delete(app, project)
