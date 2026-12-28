"""离网、完整法及后续各网络需要的本机接口盘点。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import call, check, emit, net
from n01 import configure, write


def fields(app, pf):
    net.PROJECT, net.GRID = "AIPF_T01_MORE_FIELDS", "AIPF_FIELDS_GRID"
    project, case, grid = net.new_grid(app)
    equip = call(app, "GetProjectFolder", "equip", 1)
    terminal = net.create(grid, "ElmTerm", "AIPF_Bus")
    cub = net.create(terminal, "StaCubic", "AIPF_Cub")
    # E-07 离线索引和本机技术参考只用于选取候选；保留 HasAttribute 阴性结果。
    candidates = {
        "TypSym": "sgn ugn cosn frequ xdss xdsss xqss xd xds xq xl rstr i_trans satur x2sy r2sy",
        "ElmSym": "bus1 typ_id i_mot bustp av_mode ip_ctrl iv_mode i_avr ngnum mode_inp pgini qgini "
                  "usetp phiini ignd iintgnd outserv",
        "ElmGenstat": "bus1 bustp av_mode ip_ctrl iv_mode ngnum mode_inp pgini qgini usetp phiini sgn "
                      "cosn aCategory iNoShcContr iShcModel iSimModel Ikss1PF Ikss2PF Ikss3PF IkPFmax "
                      "IkPFmin Kfactor imax Kq Kd iUseNegSeqAngle iUseZsr iopt_tdr r2shc x2shc "
                      "r2iec x2iec shcDeadband uDeadband searchBlockTrf outserv",
        "ElmCoup": "bus1 bus2 on_off aUsage outserv",
        "StaSwitch": "on_off iUse iEarth",
        "TypTr3": "strn3_h strn3_m strn3_l utrn3_h utrn3_m utrn3_l frnom tr3cn_h tr3cn_m tr3cn_l "
                  "nt3ag_h nt3ag_m nt3ag_l vecgrp uktr3_h uktr3_m uktr3_l pcut3_h pcut3_m pcut3_l "
                  "uktrr3_h uktrr3_m uktrr3_l pfe curm3 oltc_h n3tmn_h n3tmx_h n3tp0_h du3tp_h",
        "ElmTr3": "bushv busmv buslv typ_id n3tap_h n3tap_m n3tap_l outserv",
        "ElmTr2": "ignd_h ignd_l iintgnd re0tr_h xe0tr_h ntrcn nntap tapctrl i_cont ictrlside "
                  "usetp uset_mode usp_low usp_up i_tapini i_rem",
        "ElmShnt": "bus1 shtype ushnm qcapn qtotn ncapa ncapx mode_inp bcap ccap tandc outserv",
        "TypLod": "aP bP aQ bQ kpu kqu kpu0 kqu0 kpu1 kqu1 lodst i_nln",
        "ElmLod": "typ_id scale0 plini qlini",
        "ComLdf": "iopt_net iopt_lim iopt_at iopt_asht iopt_pq itrlx ictrlx errlf erreq iopt_noinit",
        "ComShc": "iopt_mde ildfinit iopt_asc iopt_cur iopt_peak_full iopt_tap iopt_preload "
                  "iIgnLoad iIgnShnt iIgnLneCap iIgnTrfMag iiterMethod curerr maxiter ionlysubtrans "
                  "iopt_mot iMotor4Min i_lvtol iopt_tdef iopt_popt iopt_allbus",
    }
    for cls, keys in candidates.items():
        found = call(app, "GetClassId", cls) > 0
        emit("class_probe", cls=cls, found=found,
             description=call(app, "GetClassDescription", cls) if found else None)
        if not found:
            continue
        parent = equip if cls.startswith("Typ") else cub if cls == "StaSwitch" else grid
        obj = (net.command(app, case, cls) if cls.startswith("Com")
               else net.create(parent, cls, "AIPF_"+cls))
        net.inspect(obj, keys)
    lab.window(app, pf, "inventory")
    net.delete(app, project)


def enums(app, pf):
    """由盘点的选项列表、PF 自带 DGS 示例和本机用户手册取候选，先在一次性工程核对。"""
    import neutral
    neutral.inputs()
    remove_probe(app)
    net.PROJECT, net.GRID = "AIPF_T01_SAT_ENUMS", "AIPF_SAT_GRID"
    project, case, grid = net.new_grid(app)
    equip = call(app, "GetProjectFolder", "equip", 1)
    gen = neutral.network("N04")["sync_gens"][0]
    sy = net.create(equip, "TypSym", "AIPF_SG_Type")
    # 同步机技术参考 §3.2–3.3：IEC 和完整法次暂态采用饱和值；不改动态电路。
    configure(sy, sgn=gen["sn_mva"], ugn=float(gen["un_kv"]), cosn=gen["cos_phi_n"],
              rstr=gen["ra_pu"], xdsss=gen["xd2_pu"])
    net.inspect(sy, "sgn ugn cosn rstr xdss xdsss xl xqss x2sy r2sy")
    for cls in ("ElmSym", "ElmGenstat"):
        obj = net.create(grid, cls, "AIPF_"+cls)
        if cls == "ElmSym":
            configure(obj, typ_id=sy, i_mot=0)
        else:
            inv = neutral.network("N05")["converters"][0]
            configure(obj, sgn=inv["sn_mva"], iShcModel=3, imax=inv["k_limit"],
                      Ikss3PF=inv["i_rated_ka"]*inv["k_limit"])
            net.inspect(obj, "iShcModel imax Kfactor Ikss3PF IkPFmax IkPFmin iNoShcContr")
        # PF 2024 UserManual_en.pdf §潮流（PDF 544–545）与 T00 F-008。
        for key, value in [("bustp", "PV"), ("ip_ctrl", 1), ("ip_ctrl", 0), ("bustp", "PQ")]:
            write(obj, key, value)
            net.inspect(obj, "ip_ctrl av_mode iv_mode bustp usetp phiini pgini qgini", "controller")
    for cls in ("StaSwitch", "ElmCoup"):
        parent = grid
        if cls == "StaSwitch":
            bus = net.create(grid, "ElmTerm", "AIPF_Bus")
            parent = net.create(bus, "StaCubic", "AIPF_Cub")
        obj = net.create(parent, cls, "AIPF_"+cls)
        write(obj, "on_off", 1)
        write(obj, "on_off", 0)
    tr = net.create(equip, "TypTr3", "AIPF_Tr3")
    configure(tr, tr3cn_h="YN", tr3cn_m="YN", tr3cn_l="D", nt3ag_l=11.0, oltc_h=1,
              strn3_h=40., strn3_m=40., strn3_l=20., pcut3_h=120., pcut3_m=60., pcut3_l=60.)
    net.inspect(tr, "vecgrp uktrr3_h uktrr3_m uktrr3_l")
    tr2 = net.create(grid, "ElmTr2", "AIPF_Tr2")
    configure(tr2, ignd_l=2, ntrcn=1)
    net.inspect(tr2, "ignd_l ntrcn i_cont usetp uset_mode usp_low usp_up")
    sh = net.create(grid, "ElmShnt", "AIPF_Cap")
    configure(sh, shtype=2, ushnm=10.0, qcapn=1.2)
    net.inspect(sh, "shtype ushnm qcapn qtotn bcap ccap tandc")
    lab.window(app, pf, "enums")
    net.delete(app, project)


def remove_probe(app):
    """核对先前建成的探针工程、类型和唯一电网，删除前记录错误后遗留的实际值。"""
    from n01 import existing
    net.PROJECT, net.GRID = "AIPF_T01_MORE_ENUMS", "AIPF_ENUMS_GRID"
    user = call(app, "GetCurrentUser")
    if not call(user, "GetContents", net.PROJECT+".IntPrj", 0):
        emit("probe_absent", project=net.PROJECT)
        return
    project = existing(user, "IntPrj", net.PROJECT)
    case = net.activate(app, project)
    folder = call(app, "GetProjectFolder", "netdat", 0)
    grid = existing(folder, "ElmNet", net.GRID)
    net.check_grids(app, project, case, grid, folder)
    typ = existing(call(app, "GetProjectFolder", "equip", 0), "TypSym", "AIPF_SG_Type")
    emit("probe_identity", path=net.path(project, typ))
    net.inspect(typ, "sgn ugn cosn rstr xdss xdsss xl xqss x2sy r2sy", "post_error")
    net.delete(app, project)


def build(app, pf):
    from models import construct
    construct(app, pf, ["N04", "N05"])


def check_inputs(app, pf):
    from models import project
    from readback import audit
    from solve import LF, temporary, execute
    for code in ("N04", "N05"):
        with project(app, pf, code) as m:
            audit(m)
            with temporary(m.lf, LF):
                configure(m.lf, **LF)
                execute(m, pf, "lf", code+"-reference-probe", LF)
                for x in m.data["buses"]:
                    bus = m.obj[x["name"]]
                    net.inspect(bus, "b:ipat m:u m:phiu", "island_probe")
                    emit("region", name=x["name"], energized=call(bus, "IsEnergized"),
                         region=call(bus, "GetRegion"))
                for x in m.data["sync_gens"]+m.data["converters"]:
                    net.inspect(m.obj[x["name"]], "ip_ctrl bustp m:P:bus1 m:Q:bus1 m:I:bus1", "source_probe")


def station_probe(app, pf):
    """同母线多台同步机的联合调压接口；只在临时空工程盘点。"""
    net.PROJECT, net.GRID = "AIPF_T01_STATION", "AIPF_STATION_GRID"
    project, case, grid = net.new_grid(app)
    station = net.create(grid, "ElmStactrl", "AIPF_Station")
    keys = "i_ctrl i_phase selBus uset_mode rembar usetp imode psym outserv i_droop iTrfCtrl consQdisp"
    net.inspect(station, keys)
    term = net.create(grid, "ElmTerm", "AIPF_Common")
    machines = [net.create(grid, "ElmSym", "AIPF_S"+n) for n in "12"]
    configure(station, rembar=term, usetp=1., psym=machines)
    net.inspect(station, keys, "joint_control")
    for obj in machines:
        net.inspect(obj, "ip_ctrl bustp av_mode c_pstac")
    lab.window(app, pf, "station")
    net.delete(app, project)


def joint(app, pf):
    from models import project
    with project(app, pf, "N04", upgrade=True):
        pass


def solve_islands(app, pf, *, complete):
    from models import project
    from readback import audit
    from neutral import suite
    from study import sequence
    for code in ("N04", "N05"):
        with project(app, pf, code) as m:
            audit(m)
            rows = [x for key,x in suite().items() if key.startswith(code+"-C")]
            if complete:
                # 同一运行点只测一轮，不在完整法给 IEC 最大/最小标签。
                rows = [x for x in rows if x["sc_minmax"] == "max"]
            sequence(m, rows, complete=complete, run="prefault" if complete else "core")


def iec(app, pf):
    solve_islands(app, pf, complete=False)


def full(app, pf):
    solve_islands(app, pf, complete=True)


def injection(app, pf):
    """按原完整法选项重测同一故障，同时取母线和转换器两个定义不同的量。"""
    import math
    from dispatch import apply
    from models import project
    from neutral import suite, faults
    from readback import audit
    from study import commands, FULL, LF, execute, lf_results, short_one, read
    case = suite()["N05-C01"]
    with project(app, pf, "N05") as m:
        audit(m)
        with commands(m, complete=True), apply(m, case) as groups:
            group, = groups
            check(group["converter_only"], "需要纯变流器岛")
            execute(m, "lf", "independent-lf", LF)
            lf = lf_results(m, "N05-C01", groups)
            voltages = {x["bus"]:x for x in lf["lf_bus"]}
            configure(m.sc, **{k:v for k,v in FULL.items() if k != "shcobj"})
            net.inspect(m.sc, "ildfinit iiterMethod iIgnLoad iIgnShnt iIgnLneCap iIgnTrfMag curerr maxiter",
                        "command_context")
            for loc, ft in faults(m.data, case):
                short_one(m, case, lf, loc, ft, group, complete=True)
                emit("simultaneous_validity", fault=loc, sc=call(m.app,"IsShcValid"), lf=call(m.app,"IsLdfValid"))
                for name in voltages:
                    v = read(m, name, [], ["m:upref","m:phiupref","m:urpref","m:uipref","m:u","m:phiu"])
                    emit("bus_probe", fault=loc, bus=name, lf=voltages[name], sc=v)
                for x in m.data["converters"]:
                    obj = m.obj[x["name"]]
                    # 本机静态发电机技术参考 §4.2.5，表 4.1；先核对有无计算参数及单位。
                    fields = net.inspect(obj, "c:du1ss c:di1ss c:du1s c:di1s m:du1ss m:di1ss "
                                         "m:du1ss:bus1 m:di1ss:bus1 m:Ikss:bus1 m:phii:bus1 "
                                         "m:u:bus1 imax sgn Kfactor iShcModel shcDeadband", "converter_probe")
                    check(all(not v or math.isfinite(v["value"]) for v in fields.values()), "探针非有限量")
                    emit("converter_lf", fault=loc, source=x["name"], bus=x["bus"],
                         u_pu=voltages[x["bus"]]["u_pu"], same_bus=loc == x["bus"])


if __name__ == "__main__":
    lab.stage(__file__, {"fields": fields, "enums": enums, "build": build, "audit": check_inputs,
                         "station": station_probe, "joint": joint, "run": iec, "full": full,
                         "injection": injection})
