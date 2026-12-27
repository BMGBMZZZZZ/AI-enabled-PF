"""已登记网络的实验建模和对象核对。工程、算例、端口、间隔及类型均在当前工程内定位。"""
from contextlib import contextmanager
from types import SimpleNamespace

import lab
import neutral
from lab import call, check, emit, net
from n01 import configure, existing, finish, motor_keys, same, write

CLASSES = dict(buses="ElmTerm", ext_grids="ElmXnet", trafos="ElmTr2", trafos3w="ElmTr3",
               lines="ElmLne", loads="ElmLod", motors="ElmAsm", shunts="ElmShnt",
               sync_gens="ElmSym", converters="ElmGenstat")
PORTS = {s: {"bus": "bus1"} for s in ("ext_grids", "loads", "motors", "shunts", "sync_gens", "converters")}
PORTS.update(lines={"frm": "bus1", "to": "bus2"}, trafos={"hv": "bushv", "lv": "buslv"},
             trafos3w={"hv": "bushv", "mv": "busmv", "lv": "buslv"},
             switches={"bus": "bus1", "element": "bus2"})
TYPES = dict(line_types="TypLne", trafo_types="TypTr2", trafo3w_types="TypTr3")
INDIVIDUAL = dict(motors="TypAsmo", sync_gens="TypSym")
SWITCH_AT = dict(gen="sync_gens", line="lines", trafo="trafos")


def elements(data):
    for section, cls in CLASSES.items():
        for x in data[section]:
            yield section, cls, x
    for x in data["switches"]:
        if x["kind"] == "bus_bus":
            yield "switches", "ElmCoup", x


def switch_end(m, row):
    section = SWITCH_AT[row["kind"]]
    element, = [x for x in m.data[section] if x["name"] == row["element"]]
    port, = [p for field, p in PORTS[section].items() if element[field] == row["bus"]]
    cub = m.cub[row["element"], port]
    check(call(cub, "GetParent") == m.obj[row["bus"]] and net.get(cub, "obj_id") == m.obj[row["element"]],
          "开关端口不符：" + row["name"])
    return cub


def motor(typ, x, hz):
    initial = net.inspect(typ, motor_keys, "motor_initial")
    check(initial["i_mode"]["value"] == 1, "电动机初始模式不符")
    order = {"frequ": hz} if initial["frequ"]["value"] != hz else {}
    order.update(ugn=float(x["un_kv"]), i_optpn=1, pgn=1000*x["p_mech_mw"],
                 aiaznshc=x["i_lr_pu"], rtoxshc=x["rx"], i_mode=0, cosn=x["cos_phi"], effic=float(x["eff_pct"]))
    for key, value in order.items():
        write(typ, key, value)
        v = {k: net.get(typ, k) for k in motor_keys.split()}
        emit("motor_readback", stage="after_"+key, values=v)
        check(same(v[key], value) and v["nppol"] == initial["nppol"]["value"], "电机设置联动")
        if key == "rtoxshc":
            rpm = 60*hz/v["nppol"]
            p = v["sgn"]*v["cosn"]*v["effic"]/100
            ok = v["i_mode"] == 1 and 0 < v["anend"] < rpm and 0 < v["effic"] < 100 and same(p, v["pgn"])
            emit("consistency", sync_rpm=rpm, rpm=v["anend"], derived_kw=p, pgn_kw=v["pgn"], matches=ok)
            check(ok, "电机额定点不自洽")
    check(all(same(v[k], t) for k, t in order.items()) and v["i_trans"] == 0 and
          same(v["sgn"], 1000*x["p_mech_mw"]/(x["cos_phi"]*x["eff_pct"]/100)), "电机类型终值不符")


def winding2(typ, t, hz):
    high, low = {"Dyn11": ("D", "YN"), "YNd11": ("YN", "D")}[t["vector"]]
    check(t["tap_side"] == "hv" and t["lv_neutral"] == ("solid" if low == "YN" else "isolated"),
          "双绕组接线和中性点不匹配")
    configure(typ, strn=float(t["sn_mva"]), utrn_h=float(t["hv_kv"]), utrn_l=float(t["lv_kv"]), frnom=hz,
              tr2cn_h=high, tr2cn_l=low, nt2ag=11., uktr=t["uk_pct"], pcutr=10*t["sn_mva"]*t["ukr_pct"],
              pfe=float(t["pfe_kw"]), curmg=t["i0_pct"], uk0tr=t["uk0_pct"], ur0tr=t["ukr0_pct"],
              itapch=1, tap_side=0, ntpmn=t["tap_min"], ntpmx=t["tap_max"], nntap0=0, dutap=t["tap_step_pct"])
    check(net.get(typ, "vecgrp") == t["vector"], "双绕组矢量组不符")


def winding3(typ, t):
    check(t["vector"] == "YNyn0d11" and t["tap_side"] == "hv" and "较小" in t["uk_base"], "三绕组定义变化")
    for side, conn, angle in (("h", "YN", 0.), ("m", "YN", 0.), ("l", "D", 11.)):
        for key, v in (("strn3", t[f"sn_{side}v_mva"]), ("utrn3", t[f"{side}v_kv"]),
                       ("tr3cn", conn), ("nt3ag", angle)):
            write(typ, key+"_"+side, float(v) if isinstance(v, int) else v)
    for suffix, pair in [("h", "hm"), ("m", "ml"), ("l", "hl")]:
        base = min(t[f"sn_{s}v_mva"] for s in pair)
        write(typ, "uktr3_"+suffix, t["uk_"+pair+"_pct"])
        write(typ, "pcut3_"+suffix, t["ukr_"+pair+"_pct"]*10*base)
    configure(typ, pfe=float(t["pfe_kw"]), curm3=t["i0_pct"], oltc_h=1, n3tmn_h=t["tap_min"],
              n3tmx_h=t["tap_max"], n3tp0_h=0, du3tp_h=t["tap_step_pct"])
    net.inspect(typ, "vecgrp uktrr3_h uktrr3_m uktrr3_l")


def set_parameters(m, pf):
    d, hz = m.data, float(m.data["f_hz"])
    configure(m.grid, frnom=hz)
    kv = {x["name"]: float(x["un_kv"]) for x in d["buses"]}
    for name, v in kv.items():
        configure(m.obj[name], uknom=v)
    for x in d["ext_grids"]:
        configure(m.obj[x["name"]], bustp="SL", usetp=x["u_set_pu"], phiini=0., snss=float(x["sk_max_mva"]),
                  snssmin=float(x["sk_min_mva"]), rntxn=x["rx_max"], rntxnmin=x["rx_min"],
                  x0tx1=x["x0x1_max"], x0tx1min=x["x0x1_min"], r0tx0=x["r0x0_max"], r0tx0min=x["r0x0_min"],
                  cmax=1.1, cmin=1.)
    for name, t in d["line_types"].items():
        voltage, = {kv[x[end]] for x in d["lines"] if x["type"] == name for end in ("frm", "to")}
        configure(m.typ[name], aohl_={"cable": "cab", "overhead": "ohl"}[t["kind"]], uline=voltage, frnom=hz,
                  sline=t["i_rated_ka"], InomAir=t["i_rated_ka"], rline=t["r1"], xline=t["x1"],
                  cline=t["c1_nf"]/1000, rline0=t["r0"], xline0=t["x0"], cline0=t["c0_nf"]/1000,
                  rtemp=float(t["end_temp_c"]))
        net.inspect(m.typ[name], "alpha tmax rtemp", "temperature")
    for x in d["lines"]:
        configure(m.obj[x["name"]], typ_id=m.typ[x["type"]], dline=float(x["km"]), nlnum=1)
    for name, t in d["trafo_types"].items():
        winding2(m.typ[name], t, hz)
    for x in d["trafos"]:
        t = d["trafo_types"][x["type"]]
        ground = (dict(ignd_l=0, re0tr_l=0., xe0tr_l=0.) if t["lv_neutral"] == "solid" else
                  dict(ignd_l=2, ignd_h=0, re0tr_h=0., xe0tr_h=0.))
        configure(m.obj[x["name"]], typ_id=m.typ[x["type"]], iintgnd=0, **ground, nntap=x["tap_pos"])
    for name, t in d["trafo3w_types"].items():
        winding3(m.typ[name], t)
    for x in d["trafos3w"]:
        configure(m.obj[x["name"]], typ_id=m.typ[x["type"]], n3tap_h=x["tap_pos"])
    lab.window(m.app, pf, "passive", clear=True)
    for x in d["loads"]:
        configure(m.obj[x["name"]], plini=x["p_mw"], qlini=x["q_mvar"])
    for x in d["motors"]:
        typ = m.typ["TYPE_"+x["name"]]
        motor(typ, x, hz)
        configure(m.obj[x["name"]], typ_id=typ, i_mot=1, bustp="PQ", pgini=x["p_el_mw"], qgini=x["q_mvar"],
                  iNoShcContr=0)
    for x in d["shunts"]:
        check(x["kind"] == "capacitor", "未登记的并联补偿模型")
        configure(m.obj[x["name"]], shtype=2, ushnm=float(x["un_kv"]), qcapn=x["q_mvar_rated"],
                  ncapx=1, ncapa=1, tandc=0.)
    for x in d["sync_gens"]:
        typ = m.typ["TYPE_"+x["name"]]
        configure(typ, sgn=x["sn_mva"], ugn=float(x["un_kv"]), frequ=hz, cosn=x["cos_phi_n"],
                  rstr=x["ra_pu"], xdsss=x["xd2_pu"])
        obj = m.obj[x["name"]]
        configure(obj, typ_id=typ, i_mot=0)
        generator(obj, x, True)
    for x in d["converters"]:
        obj = m.obj[x["name"]]
        check(not x["neg_seq_injection"], "无负序注入数据模型")
        configure(obj, sgn=x["sn_mva"], iShcModel=3, iNoShcContr=0)
        if x["k_limit"] is not None:
            configure(obj, imax=x["k_limit"], Ikss3PF=x["i_rated_ka"]*x["k_limit"])
        else:
            emit("missing_limit", name=x["name"], k_limit=None, written=False, sc_allowed=False)
        generator(obj, x, False)
    lab.window(m.app, pf, "sources", clear=True)


def generator(obj, x, synchronous):
    ref = x.get("reference", False)
    configure(obj, bustp="PV" if synchronous or ref else "PQ", ip_ctrl=int(ref), phiini=0.)
    if "u_set_pu" in x:
        write(obj, "usetp", x["u_set_pu"])
    if x["p_mw"] is not None:
        write(obj, "pgini", x["p_mw"])
    if x.get("q_mvar") is not None:
        write(obj, "qgini", x["q_mvar"])
    expected = "SL" if ref else "PV" if synchronous else "PQ"
    check(net.get(obj, "bustp") == expected, "源控制方式不符")
    net.inspect(obj, "bustp ip_ctrl av_mode pgini qgini usetp phiini", "controller")


def station(m, install):
    """同一等电位区的多机恒压必须由唯一站控制器协调，见同步机技术参考 §2.1.1。"""
    sg = m.data["sync_gens"]
    if len(sg) < 2:
        return
    buses = {g["bus"] for g in sg}
    ties = [x for x in m.data["switches"] if x["kind"] == "bus_bus" and {x["bus"], x["element"]} == buses]
    check(len(buses) == 1 or len(ties) == 1, "多机母线未形成共同调压点")
    target, = {g["u_set_pu"] for g in sg}
    name, bus, machines = "AIPF_VCTRL", sg[0]["bus"], [g["name"] for g in sg]
    members = [m.obj[k] for k in machines]
    active = any(x.get("reference") for x in sg)
    if install:
        check(not call(m.grid, "GetContents", "*.ElmStactrl", 0), "已存在站控制器")
        obj = net.create(m.grid, "ElmStactrl", name)
        configure(obj, rembar=m.obj[bus], usetp=target, psym=members, outserv=int(not active))
    else:
        obj = existing(m.grid, "ElmStactrl", name)
    m.obj[name] = obj
    m.controls[name] = dict(bus=bus, machines=machines)
    net.inspect(obj, "rembar usetp psym i_ctrl selBus uset_mode imode i_droop outserv", "joint_control")
    check(net.get(obj, "psym") == members and net.get(obj, "rembar") == m.obj[bus] and
          same(net.get(obj, "usetp"), target) and net.get(obj, "outserv") == int(not active)
          and all(net.get(o, "c_pstac") == obj for o in members), "联合调压引用不符")


def inventory(m):
    net.check_grids(m.app, m.project, m.case, m.grid, call(m.app, "GetProjectFolder", "netdat", 0), empty=False)
    check(call(m.app, "GetActiveScenario") is None, "发现非预期运行方式")
    paths = {k: net.path(m.project, obj) for k, obj in
             {**m.obj, **m.typ, "case": m.case, "grid": m.grid, "lf": m.lf, "sc": m.sc}.items()}
    for section, cls, x in elements(m.data):
        name, obj = x["name"], m.obj[x["name"]]
        typ = "TYPE_"+name if section in INDIVIDUAL else x.get("type")
        if typ:
            check(net.get(obj, "typ_id") == m.typ[typ], "类型不符："+name)
        for field, port in PORTS.get(section, {}).items():
            c = m.cub[name, port]
            check(net.get(obj, port) == c and net.get(c, "obj_id") == obj
                  and call(c, "GetParent") == m.obj[x[field]], "接线不符："+name)
            paths[name+"_"+port] = net.path(m.project, c)
    for x in m.data["switches"]:
        if x["kind"] != "bus_bus":
            check(call(m.obj[x["name"]], "GetParent") == switch_end(m, x), "开关位置变化")
    actual = sorted(net.path(m.project, o) for o in call(m.grid, "GetContents", "*.*", 1))
    check(actual == sorted(p for p in paths.values() if p.startswith(paths["grid"]+"\\")), "网内对象有增减")
    relevant = {}
    for cls in [*CLASSES.values(), "ElmCoup"]:
        objs = [m.obj[x["name"]] for _, kind, x in elements(m.data) if kind == cls]
        if not objs:
            continue
        items = call(m.app, "GetCalcRelevantObjects", "*."+cls, 1)
        check(len(items) == len(objs) and all(items.count(o) == 1 for o in objs), "计算范围异常："+cls)
        relevant[cls] = len(items)
    emit("inventory", network=m.data["id"], paths=paths, elements=len(m.obj), types=len(m.typ),
         cubicles=len(m.cub), scenario=None, reciprocal=True, relevant=relevant, built=m.building)
    return paths


@contextmanager
def project(app, pf, code, *, build=False, imported=None, upgrade=False):
    neutral.inputs()
    d = neutral.network(code)
    net.PROJECT, net.GRID = "AIPF_"+d["id"], "AIPF_"+code+"_GRID"
    check(call(app, "GetActiveProject") is None and sum(map(bool, (build, imported, upgrade))) <= 1,
          "上下文非空或工程操作冲突")
    if imported:
        check(code in ("N02", "N07") and imported == "AIPF_T01_RT_"+code, "非登记的往返副本")
        net.PROJECT = imported
    emit("network", network=d["id"], project=net.PROJECT, build=build, imported=imported,
         file=neutral.NETWORKS[code].name, sha256_lf=lab.sha(neutral.NETWORKS[code]))
    if build:
        prj, case, grid = net.new_grid(app)
    else:
        prj = existing(call(app, "GetCurrentUser"), "IntPrj", net.PROJECT)
        case = net.activate(app, prj)
        check(existing(call(app, "GetProjectFolder", "study", 0), "IntCase") == case, "研究工况不唯一")
        grid = existing(call(app, "GetProjectFolder", "netdat", 0), "ElmNet", net.GRID)
    m = SimpleNamespace(code=code, data=d, app=app, project=prj, case=case, grid=grid,
                        equip=call(app, "GetProjectFolder", "equip", int(build)), obj={}, typ={}, cub={},
                        scenario=None, building=build, imported=imported, pf=pf, maxima={}, controls={}, island_meta={})
    try:
        get = net.create if build else existing
        for s, cls in TYPES.items():
            for name in d[s]:
                m.typ[name] = get(m.equip, cls, name)
        for s, cls in INDIVIDUAL.items():
            for row in d[s]:
                name = "TYPE_"+row["name"]
                m.typ[name] = get(m.equip, cls, name)
        for _, cls, x in elements(d):
            m.obj[x["name"]] = get(grid, cls, x["name"])
        for cls, key in (("ComLdf", "lf"), ("ComShc", "sc")):
            setattr(m, key, net.command(app, case, cls) if build else existing(case, cls))
        if build:
            set_parameters(m, pf)
        for section, _, x in elements(d):
            for field, port in PORTS.get(section, {}).items():
                label = x["name"]+"_"+port
                bus, elem = m.obj[x[field]], m.obj[x["name"]]
                if build:
                    net.connect(m, bus, elem, port, label)
                m.cub[x["name"], port] = existing(bus, "StaCubic", label)
        for x in d["switches"]:
            name = x["name"]
            if x["kind"] != "bus_bus":
                m.obj[name] = get(switch_end(m, x), "StaSwitch", name)
            if build:
                write(m.obj[name], "on_off", int(x["closed"]))
            emit("switch", name=name, kind=x["kind"], bus=x["bus"], element=x["element"],
                 path=net.path(prj, m.obj[name]), closed=net.get(m.obj[name], "on_off"))
        if upgrade:
            check(code == "N04", "未登记的调压修复目标")
            inventory(m)
            from readback import audit
            audit(m)
            from solve import LF, verify_options
            verify_options(m.lf, LF, "after_failed_probe")
        station(m, build or upgrade)
        m.paths = inventory(m)
        lab.window(app, pf, "inventory", clear=True)
        yield m
        if build or upgrade:
            call(app, "CommitTransaction")
            emit("retained", name=net.PROJECT, reason="T01 新进程回读及独立复算")
        finish(m, pf)
    except BaseException:
        emit("quarantine", name=net.PROJECT, reason="未完成，需重新检查工程与恢复状态")
        if call(app, "GetActiveProject") == prj and call(app, "GetActiveScenario") is None:
            rc = call(prj, "Deactivate")
            emit("deactivated", project=net.PROJECT, rc=rc, idle=call(app, "GetActiveProject") is None,
                 retained=True, quarantine=True)
        raise


def construct(app, pf, codes):
    for code in codes:
        with project(app, pf, code, build=True):
            pass
