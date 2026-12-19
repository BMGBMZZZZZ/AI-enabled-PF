# -*- coding: utf-8 -*-
import sys, os, json, math, copy, warnings
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
warnings.filterwarnings("ignore")
import pandas as pd, numpy as np
import pandapower as pp, pandapower.shortcircuit as sc
from nets import NETS, LINE_TYPES, TRAFO_TYPES, TRAFO3W_TYPES

CASES = [
 # case_id, network, switch_overrides, load_scale, gen_scale, reference_source, outage, calc, sc_minmax, sc_fault_types, sc_locations, expect, note
 ("N01-C01","N01_RAD","",1.0,1.0,"","","lf+sc","max","3ph;1ph_g","B11;F1B;F2A;LV1","ok","基准：正常方式，最大短路"),
 ("N01-C02","N01_RAD","",1.0,1.0,"","","lf+sc","min","3ph;1ph_g","B11;F1B;F2A;LV1","ok","同一方式，最小短路"),
 ("N01-C03","N01_RAD","",0.3,1.0,"","","lf","","","","ok","轻载，负荷缩放 0.3（电动机不缩放）"),
 ("N01-C04","N01_RAD","",1.0,1.0,"","L_F2","lf+sc","max","3ph","B11;F1B","ok","线路 L_F2 停运，母线 F2A 失电"),
 ("N02-C01","N02_DUAL","",1.0,1.0,"","","lf+sc","max","3ph;1ph_g","B11_I;B11_II;R2","ok","分列运行：母联分、环网开环点分"),
 ("N02-C02","N02_DUAL","QF_TIE=closed",1.0,1.0,"","","lf+sc","max","3ph;1ph_g","B11_I;B11_II;R2","ok","并列运行：母联合"),
 ("N02-C03","N02_DUAL","QF_TIE=closed",1.0,1.0,"","T1","lf+sc","max","3ph;1ph_g","B11_I;B11_II;R2","ok","T1 停运，母联合，T2 带全部负荷（过负荷）"),
 ("N02-C04","N02_DUAL","QS_NOP=closed",1.0,1.0,"","","lf+sc","max","3ph;1ph_g","B11_I;B11_II;R2","ok","母联分，环网合环"),
 ("N02-C05","N02_DUAL","QS_NOP=closed",1.0,1.0,"","L1","lf+sc","max","3ph;1ph_g","B11_I;B11_II;R2","ok","L1 停运，经开环点转供"),
 ("N03-C01","N03_IBR","",1.0,1.0,"","","lf+sc","max","3ph","B11;F1B;F2A;LV1","ok","光伏和储能投入，最大短路"),
 ("N03-C02","N03_IBR","",0.3,1.0,"","","lf","","","","ok","轻载加光伏大发，功率倒送"),
 ("N03-C03","N03_IBR","",1.0,1.0,"","PV1;BESS1","lf+sc","max","3ph;1ph_g","B11;F1B;F2A;LV1","ok","变流器全部退出：结果应与 N01-C01 一致"),
 ("N04-C01","N04_ISL_SG","",1.0,1.0,"DG1","","lf+sc","max","3ph","G11;LD1;LD2","ok","双机运行，DG1 为参考"),
 ("N04-C02","N04_ISL_SG","",0.6,1.0,"DG1","DG2","lf+sc","max","3ph","G11;LD1;LD2","ok","单机运行，负荷缩放 0.6"),
 ("N05-C01","N05_ISL_GFM","",1.0,1.0,"BESS_A","","lf+sc","max","3ph","M11;LD1;PVB","ok","纯变流器孤岛，BESS_A 为参考；短路参考值为解析上限"),
 ("N05-C02","N05_ISL_GFM","",1.0,1.0,"BESS_A","","lf+sc","min","3ph","M11","ok_no_infeed","IEC 60909 最小短路：无有效馈入，不得用于灵敏度判定"),
 ("N06-C01","N06_CN35","",1.0,1.0,"","","lf+sc","max","3ph;2ph","B10;K1;K2;K3","ok","国内 35/10 kV 站，电容器投入，最大短路"),
 ("N06-C02","N06_CN35","",1.0,1.0,"","","lf+sc","min","3ph;2ph","B10;K1;K2;K3","ok","同一方式，最小短路（两相最小用于保护灵敏度）"),
 ("N06-C03","N06_CN35","",1.0,1.0,"","CAP1","lf","","","","ok","电容器退出，电压降低"),
 ("N07-C01","N07_3W_SG","",1.0,1.0,"","","lf+sc","max","3ph","B35;B10;F35;F10","ok","三绕组变压器，同步机并网，最大短路"),
 ("N07-C02","N07_3W_SG","",1.0,1.0,"","SG1","lf+sc","max","3ph","B35;B10;F35;F10","ok","同步机退出"),
 ("N07-C03","N07_3W_SG","",1.0,1.0,"","","lf+sc","min","3ph","B35;B10;F35;F10","ok","同步机并网，最小短路"),
 ("N08-C01","N08_BIG","",1.0,1.0,"","","lf+sc","max","3ph","all_buses","ok","51 母线全母线三相短路扫描"),
 ("N08-C02","N08_BIG","QF_TIE=closed",1.0,1.0,"","T1","lf+sc","max","3ph","all_buses","ok","T1 停运，母联合，T2 带全部负荷"),
 ("N09-C01","N09_MG","",1.0,1.0,"","","lf+sc","max","3ph","M11;LDA;LDB","ok","并网：电网、柴发、储能、光伏同时供电"),
 ("N09-C02","N09_MG","QF_PCC=open",1.0,1.0,"DG1","","lf+sc","max","3ph","M11;LDA;LDB","ok","离网，柴发为参考；有同步电源，等级不应自动降为 C"),
 ("N09-C03","N09_MG","QF_PCC=open",1.0,1.0,"BESS1","DG1","lf+sc","max","3ph","M11;LDA;LDB","ok","离网，柴发退出，储能为参考；纯变流器，短路参考值为解析上限，等级应为 C"),
 ("N10-C01","N10_DC","",1.0,1.0,"","","lf+sc","max","3ph;1ph_g","MV_A;LV_A1;LV_B2","ok","数据中心正常方式：两路市电分列，柴发备用，最大短路"),
 ("N10-C02","N10_DC","",1.0,1.0,"","","lf+sc","min","3ph;1ph_g","MV_A;LV_A1;LV_B2","ok","同一方式，最小短路"),
 ("N10-C03","N10_DC","QF_TIE=closed",1.0,1.0,"","GRID_A","lf+sc","max","3ph;1ph_g","MV_A;LV_A1;LV_B2","ok","A 路市电失电，母联合，由 B 路带全部负荷"),
 ("N10-C04","N10_DC","QF_TIE=closed;QF_DG_A=closed;QF_DG_B=closed",0.6,1.0,"DG_A","GRID_A;GRID_B","lf+sc","max","3ph","MV_A;LV_A1;LV_B2","ok","两路市电全失，两台柴发带 60% 负荷离网运行；有同步电源，等级不应自动降为 C"),
 ("N11-C01","N11_60HZ","",1.0,1.0,"","","lf+sc","max","3ph;1ph_g","B138B;LV048","ok","60 Hz 系统，最大短路"),
 ("N11-C02","N11_60HZ","",1.0,1.0,"","","lf+sc","min","3ph;1ph_g","B138B;LV048","ok","60 Hz 系统，最小短路"),
 ("N02-X01","N02_DUAL","QF_TIE=closed",1.0,1.0,"","T1;T2","lf","","","","reject:E_TOPOLOGY_INVALID","11 kV 侧形成无电源的电气岛，应在拓扑核对时拒绝"),
 ("N01-X01","N01_RAD","",8.0,1.0,"","","lf+sc","max","3ph","B11","reject:E_GATE_LF_NOT_CONVERGED","负荷缩放 8.0，潮流不收敛；短路应被拒绝"),
 ("N03-X01","N03X_IBR_MISSING","",1.0,1.0,"","","lf+sc","max","3ph","B11","reject:E_GATE_MISSING_CONVERTER_DATA","PV1 缺限流倍数；潮流可算，短路应被拒绝"),
 ("N05-X01","N05_ISL_GFM","",1.0,1.0,"","","lf","","","","reject:E_TOPOLOGY_INVALID","离网未指定参考电源，应拒绝"),
 ("N09-X01","N09_MG","QF_PCC=open",1.0,1.0,"","","lf","","","","reject:E_TOPOLOGY_INVALID","微电网转离网但未指定参考电源，应拒绝"),
 ("N10-X01","N10_DC","QF_TIE=closed",1.0,1.0,"","GRID_A;GRID_B","lf","","","","reject:E_TOPOLOGY_INVALID","两路市电全失而柴发未投入：全部母线无电源，应拒绝"),
]
COLS = ["case_id","network","switch_overrides","load_scale","gen_scale","reference_source","outage","calc","sc_method","sc_minmax","sc_fault_types","sc_locations","expect","note"]

def build(spec, case):
    _, _, swo, lscale, gscale, ref, outage, *_ = case
    out = set(x for x in outage.split(";") if x)
    swstate = {s["name"]: s["closed"] for s in spec["switches"]}
    for kv in [x for x in swo.split(";") if x]:
        k, v = kv.split("="); swstate[k] = (v == "closed")
    net = pp.create_empty_network(f_hz=spec["f_hz"])
    b = {x["name"]: pp.create_bus(net, vn_kv=x["un_kv"], name=x["name"]) for x in spec["buses"]}
    for g in spec["ext_grids"]:
        pp.create_ext_grid(net, b[g["bus"]], vm_pu=g["u_set_pu"], name=g["name"], s_sc_max_mva=g["sk_max_mva"], s_sc_min_mva=g["sk_min_mva"],
            rx_max=g["rx_max"], rx_min=g["rx_min"], x0x_max=g["x0x1_max"], r0x0_max=g["r0x0_max"], x0x_min=g["x0x1_min"], r0x0_min=g["r0x0_min"], in_service=g["name"] not in out)
    lines, trafos = {}, {}
    for l in spec["lines"]:
        t = LINE_TYPES[l["type"]]
        lines[l["name"]] = pp.create_line_from_parameters(net, b[l["frm"]], b[l["to"]], l["km"], t["r1"], t["x1"], t["c1_nf"], t["i_rated_ka"], name=l["name"],
            r0_ohm_per_km=t["r0"], x0_ohm_per_km=t["x0"], c0_nf_per_km=t["c0_nf"], endtemp_degree=t["end_temp_c"], in_service=l["name"] not in out)
    for tr in spec["trafos"]:
        t = TRAFO_TYPES[tr["type"]]
        trafos[tr["name"]] = pp.create_transformer_from_parameters(net, b[tr["hv"]], b[tr["lv"]], t["sn_mva"], t["hv_kv"], t["lv_kv"], t["ukr_pct"], t["uk_pct"], t["pfe_kw"], t["i0_pct"],
            shift_degree=330, tap_side=t["tap_side"], tap_neutral=0, tap_min=t["tap_min"], tap_max=t["tap_max"], tap_step_percent=t["tap_step_pct"], tap_pos=tr["tap_pos"], tap_changer_type="Ratio",
            name=tr["name"], vector_group=("YNd" if t["vector"].startswith("YNd") else "Dyn"), vk0_percent=t["uk0_pct"], vkr0_percent=t["ukr0_pct"], mag0_percent=100, mag0_rx=0, si0_hv_partial=0.9, in_service=tr["name"] not in out)
    for tr in spec.get("trafos3w", []):
        t = TRAFO3W_TYPES[tr["type"]]
        pp.create_transformer3w_from_parameters(net, b[tr["hv"]], b[tr["mv"]], b[tr["lv"]], t["hv_kv"], t["mv_kv"], t["lv_kv"], t["sn_hv_mva"], t["sn_mv_mva"], t["sn_lv_mva"],
            t["uk_hm_pct"], t["uk_ml_pct"], t["uk_hl_pct"], t["ukr_hm_pct"], t["ukr_ml_pct"], t["ukr_hl_pct"], t["pfe_kw"], t["i0_pct"], shift_mv_degree=0, shift_lv_degree=330,
            tap_pos=tr["tap_pos"], tap_neutral=0, tap_min=t["tap_min"], tap_max=t["tap_max"], tap_step_percent=t["tap_step_pct"], tap_side=t["tap_side"], tap_changer_type="Ratio", name=tr["name"], in_service=tr["name"] not in out)
    for sh in spec.get("shunts", []):
        pp.create_shunt(net, b[sh["bus"]], q_mvar=-sh["q_mvar_rated"], p_mw=0, vn_kv=sh["un_kv"], name=sh["name"], in_service=sh["name"] not in out)
    for ld in spec["loads"]:
        pp.create_load(net, b[ld["bus"]], ld["p_mw"]*lscale, ld["q_mvar"]*lscale, name=ld["name"], in_service=ld["name"] not in out)
    for m in spec["motors"]:
        pp.create_motor(net, b[m["bus"]], m["p_mech_mw"], m["cos_phi"], efficiency_percent=m["eff_pct"], name=m["name"], lrc_pu=m["i_lr_pu"], vn_kv=m["un_kv"], rx=m["rx"],
                        cos_phi_n=m["cos_phi"], efficiency_n_percent=m["eff_pct"], in_service=m["name"] not in out)
    for g in spec["sync_gens"]:
        on = g["name"] not in out and swstate.get("QF_"+g["name"], True)
        zb = g["un_kv"]**2/g["sn_mva"]
        pp.create_gen(net, b[g["bus"]], p_mw=(g["p_mw"] or 0)*gscale, vm_pu=g["u_set_pu"], sn_mva=g["sn_mva"], name=g["name"], slack=(g["name"]==ref),
                      vn_kv=g["un_kv"], xdss_pu=g["xd2_pu"], rdss_ohm=g["ra_pu"]*zb, cos_phi=g["cos_phi_n"], in_service=on)
    for c in spec["converters"]:
        on = c["name"] not in out
        if c["name"] == ref:
            pp.create_ext_grid(net, b[c["bus"]], vm_pu=c.get("u_set_pu",1.0), name=c["name"], in_service=on)
        else:
            k = c["k_limit"] if c["k_limit"] is not None else float("nan")
            pp.create_sgen(net, b[c["bus"]], p_mw=c["p_mw"]*gscale, q_mvar=c["q_mvar"] or 0, sn_mva=c["sn_mva"], name=c["name"], k=k, rx=0.1, kappa=1.0, current_source=True, in_service=on)
    for s in spec["switches"]:
        c = swstate[s["name"]]
        if s["kind"]=="bus_bus": pp.create_switch(net, b[s["bus"]], b[s["element"]], et="b", closed=c, name=s["name"])
        elif s["kind"]=="line": pp.create_switch(net, b[s["bus"]], lines[s["element"]], et="l", closed=c, name=s["name"])
        elif s["kind"]=="trafo": pp.create_switch(net, b[s["bus"]], trafos[s["element"]], et="t", closed=c, name=s["name"])
    return net, b

def lf_rows(cid, net):
    bus, br = [], []
    for i, r in net.res_bus.iterrows():
        v = r.vm_pu; un = net.bus.vn_kv[i]
        bus.append(dict(case_id=cid, bus=net.bus.name[i], un_kv=un, u_pu=None if np.isnan(v) else round(v,6), u_kv=None if np.isnan(v) else round(v*un,5), angle_deg=None if np.isnan(v) else round(r.va_degree,4)))
    for i, r in net.res_line.iterrows():
        if np.isnan(r.p_from_mw): continue
        br.append(dict(case_id=cid, element=net.line.name[i], **{"class":"ElmLne"}, from_bus=net.bus.name[net.line.from_bus[i]], to_bus=net.bus.name[net.line.to_bus[i]],
            p_from_mw=round(r.p_from_mw,5), q_from_mvar=round(r.q_from_mvar,5), p_to_mw=round(r.p_to_mw,5), q_to_mvar=round(r.q_to_mvar,5), i_ka=round(r.i_ka,5), loading_pct=round(r.loading_percent,3), loss_mw=round(r.pl_mw,6)))
    if len(net.trafo3w):
        for i, r in net.res_trafo3w.iterrows():
            if np.isnan(r.p_hv_mw): continue
            br.append(dict(case_id=cid, element=net.trafo3w.name[i], **{"class":"ElmTr3"}, from_bus=net.bus.name[net.trafo3w.hv_bus[i]], to_bus=net.bus.name[net.trafo3w.mv_bus[i]],
                p_from_mw=round(r.p_hv_mw,5), q_from_mvar=round(r.q_hv_mvar,5), p_to_mw=round(r.p_mv_mw,5), q_to_mvar=round(r.q_mv_mvar,5), i_ka=round(r.i_hv_ka,5), loading_pct=round(r.loading_percent,3), loss_mw=round(r.pl_mw,6),
                third_bus=net.bus.name[net.trafo3w.lv_bus[i]], p_third_mw=round(r.p_lv_mw,5), q_third_mvar=round(r.q_lv_mvar,5)))
    for i, r in net.res_trafo.iterrows():
        if np.isnan(r.p_hv_mw): continue
        br.append(dict(case_id=cid, element=net.trafo.name[i], **{"class":"ElmTr2"}, from_bus=net.bus.name[net.trafo.hv_bus[i]], to_bus=net.bus.name[net.trafo.lv_bus[i]],
            p_from_mw=round(r.p_hv_mw,5), q_from_mvar=round(r.q_hv_mvar,5), p_to_mw=round(r.p_lv_mw,5), q_to_mvar=round(r.q_lv_mvar,5), i_ka=round(r.i_hv_ka,5), loading_pct=round(r.loading_percent,3), loss_mw=round(r.pl_mw,6)))
    return bus, br

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv)>1 else None
    for case in CASES:
        cid, nid = case[0], case[1]
        if which and cid != which: continue
        spec = NETS.get(nid)
        if spec is None: print(cid, "skip (variant)"); continue
        net, b = build(spec, case)
        try:
            pp.runpp(net, numba=False, calculate_voltage_angles=True, init="dc", max_iteration=30, tolerance_mva=1e-8)
            print(cid, "LF ok", net.res_bus.vm_pu.round(4).tolist())
        except Exception as e:
            print(cid, "LF FAIL", type(e).__name__, str(e)[:80]); continue
        if "sc" in case[7] and case[8]:
            for ft in case[9].split(";"):
                f = {"3ph":"3ph","1ph_g":"1ph","2ph":"2ph"}[ft]
                try:
                    sc.calc_sc(net, fault=f, case=case[8], ip=True, ith=True, tk_s=1.0, lv_tol_percent=10)
                    print("   ", ft, {net.bus.name[i]: (round(r.ikss_ka,4), round(r.get('ip_ka',float('nan')),4)) for i, r in net.res_bus_sc.iterrows()})
                except Exception as e:
                    print("   ", ft, "SC FAIL", type(e).__name__, str(e)[:160])
