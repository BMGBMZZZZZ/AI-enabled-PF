"""SP-01：先在隔离库盘点本机接口，再按 N01 建网。"""
from pathlib import Path
import sys

folder = Path(__file__).resolve().parent
sys.path[:0] = [str(folder), str(folder.parent)]
import lab
from lab import call, check, emit, net


def fields(app, pf, *, repeat=False):
    # 候选来自本机技术参考与 E-07 的离线索引；仅以本轮对象实测确认。
    net.PROJECT = "AIPF_T01_CHECK_FIELDS" if repeat else "AIPF_T01_FIELDS"
    net.GRID = "AIPF_CHECK_GRID" if repeat else "AIPF_FIELD_GRID"
    project, case, grid = net.new_grid(app)
    equip = call(app, "GetProjectFolder", "equip", 1)
    for cls, keys in {
        "TypTr2": "strn utrn_h utrn_l frnom tr2cn_h tr2cn_l nt2ag vecgrp uktr urtr pcutr pfe curmg "
                  "uk0tr ur0tr zx0hl_n rtox0_n itapch tap_side ntpmn ntpmx nntap0 dutap",
        "ElmTr2": "typ_id bushv buslv ignd_l i_ealv re0tr_l xe0tr_l iintgnd nntap ntrcn outserv",
        "TypAsmo": "ugn frequ sgn pgn cosn effic aiaznshc rtoxshc i_trans i_optpn i_mode nphase",
        "ElmAsm": "typ_id bus1 i_mot mode_inp mode_pgi i_pset i_qset pgini qgini bustp iShcModel "
                  "iNoShcContr iopt_slip ngnum outserv",
        "TypLne": "uline frnom sline InomAir rline xline cline rline0 xline0 cline0 alpha rtemp "
                  "tmax rline_tmax aohl_ iopt_inpshc iopt_inp",
        "ElmLne": "typ_id bus1 bus2 nlnum dline outserv inAir Top iopt_tem R1 X1",
        "ElmLod": "bus1 plini qlini mode_inp outserv",
        "ElmTerm": "uknom outserv",
        "ElmXnet": "bus1 bustp usetp phiini snss rntxn snssmin rntxnmin cmax cmin x0tx1 r0tx0 "
                   "x0tx1min r0tx0min",
        "ComLdf": "iopt_net iopt_lim iopt_at iopt_asht iopt_pq",
        "ComShc": "iopt_mde iec_pub iopt_allbus shcobj iopt_shc iopt_cur iopt_tdef temp iopt_cdef "
                  "cfac cfac_min i_lvtol iopt_peak Rf Xf Ta Tk iopt_mot iMotor4Min",
    }.items():
        found = call(app, "GetClassId", cls) > 0
        emit("class_probe", cls=cls, found=found, description=call(app, "GetClassDescription", cls) if found else None)
        if found:
            obj = (net.command(app, case, cls) if cls.startswith("Com") else
                   net.create(equip if cls.startswith("Typ") else grid, cls, "AIPF_" + cls))
            net.inspect(obj, keys)
    lab.window(app, pf, "inventory")
    net.delete(app, project)


def verify_fields(app, pf):
    """用新工程补核首次归档中断的盘点。只读新建默认值，不打开正式工程。"""
    fields(app,pf,repeat=True)


def enums(app, pf):
    """从本机 Dgs/V7.X/Example1.dgs、属性说明和技术参考取候选，先做独立回读。"""
    import json
    spec = json.loads(lab.SOURCE.read_text(encoding="utf-8-sig"))
    net.PROJECT, net.GRID = "AIPF_T01_ENUMS", "AIPF_ENUM_GRID"
    project, case, grid = net.new_grid(app)
    equip = call(app, "GetProjectFolder", "equip", 1)
    tr = net.create(equip, "TypTr2", "AIPF_Dyn")
    net.configure(tr, tr2cn_h="D", tr2cn_l="YN", nt2ag=11.0, tap_side=0)
    net.inspect(tr, "vecgrp uktrr uk0tr ur0tr")
    for code, kind in (("ohl", "overhead"), ("cab", "cable")):
        row = next(x for x in spec["line_types"].values() if x["kind"] == kind)
        line = net.create(equip, "TypLne", "AIPF_" + code)
        net.configure(line, aohl_=code, rline=row["r1"], rtemp=float(row["end_temp_c"]))
        net.inspect(line, "rline rtemp tmax alpha rline_tmax")
    t = net.create(equip, "TypAsmo", "AIPF_Motor")
    motor = spec["motors"][0]
    net.configure(t, ugn=float(motor["un_kv"]), cosn=motor["cos_phi"], effic=float(motor["eff_pct"]),
                  pgn=1000*motor["p_mech_mw"], aiaznshc=motor["i_lr_pu"], rtoxshc=motor["rx"])
    net.inspect(t, "pgn sgn cosn effic aiaznshc rtoxshc i_optpn i_mode")
    machine = net.create(grid, "ElmAsm", "AIPF_M")
    net.configure(machine, typ_id=t, i_mot=1, bustp="PQ", pgini=motor["p_el_mw"], qgini=motor["q_mvar"])
    net.inspect(machine, "pgini qgini mode_inp bustp i_mot")
    shc = net.command(app, case, "ComShc")
    net.configure(shc, iopt_mde=1, iec_pub=2016, i_lvtol=10, iMotor4Min=0, iopt_mot=0)
    net.inspect(shc, "iopt_mot iMotor4Min i_lvtol")
    lab.window(app, pf, "enum_readback")
    net.delete(app, project)


if __name__ == "__main__":
    stage, = sys.argv[1:]
    if stage == "build":
        from build import build
        lab.run(__file__, build)
    elif stage == "verify-fields":
        lab.run(__file__, verify_fields, stage)
    elif stage in ("motor", "motor2"):
        if stage == "motor2":
            import motor2 as module
            module.previous()
        else:
            import motor as module
        lab.run(__file__, module.trial, stage)
        import json
        lines = Path(__file__).with_name(f"output-{stage}.txt").read_text(encoding="utf8").splitlines()
        if not any(r["passed"] for r in map(json.loads, lines) if r["event"] == "motor_gate"):
            sys.exit(2)
    else:
        lab.run(__file__, {"fields": fields, "enums": enums}[stage], stage, initialize=stage == "fields")
