"""离网、完整法及后续各网络需要的本机接口盘点。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import call, check, emit, net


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


if __name__ == "__main__":
    lab.stage(__file__, {"fields": fields})
