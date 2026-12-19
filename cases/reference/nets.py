# -*- coding: utf-8 -*-
"""五个虚构验证网络的中立数据定义。所有参数为虚构的典型量级取值。"""
LINE_TYPES = {
 "CAB11_185": dict(r1=0.164, x1=0.105, c1_nf=330, r0=0.656, x0=0.420, c0_nf=330, i_rated_ka=0.320, end_temp_c=250, kind="cable"),
 "CAB11_95":  dict(r1=0.320, x1=0.115, c1_nf=250, r0=1.280, x0=0.460, c0_nf=250, i_rated_ka=0.220, end_temp_c=250, kind="cable"),
 "OHL11_120": dict(r1=0.253, x1=0.350, c1_nf=10,  r0=0.400, x0=1.400, c0_nf=5,   i_rated_ka=0.380, end_temp_c=200, kind="overhead"),
}
TRAFO_TYPES = {
 "T33_11_20MVA": dict(sn_mva=20, hv_kv=33, lv_kv=11, uk_pct=10.0, ukr_pct=0.5, pfe_kw=14, i0_pct=0.10, vector="Dyn11",
                      uk0_pct=10.0, ukr0_pct=0.5, tap_side="hv", tap_min=-8, tap_max=8, tap_step_pct=1.25, lv_neutral="solid"),
 "T33_11_16MVA": dict(sn_mva=16, hv_kv=33, lv_kv=11, uk_pct=9.0, ukr_pct=0.5, pfe_kw=12, i0_pct=0.10, vector="Dyn11",
                      uk0_pct=9.0, ukr0_pct=0.5, tap_side="hv", tap_min=-8, tap_max=8, tap_step_pct=1.25, lv_neutral="solid"),
 "T11_04_1MVA":  dict(sn_mva=1.0, hv_kv=11, lv_kv=0.4, uk_pct=6.0, ukr_pct=1.0, pfe_kw=1.2, i0_pct=0.20, vector="Dyn11",
                      uk0_pct=6.0, ukr0_pct=1.0, tap_side="hv", tap_min=-2, tap_max=2, tap_step_pct=2.5, lv_neutral="solid"),
}
GRID33 = dict(name="GRID", bus="B33", u_set_pu=1.0, sk_max_mva=1500, sk_min_mva=900, rx_max=0.1, rx_min=0.1, x0x1_max=1.0, r0x0_max=0.1, x0x1_min=1.0, r0x0_min=0.1)

def sw(name, kind, bus, elem=None, closed=True):
    return dict(name=name, kind=kind, bus=bus, element=elem, closed=closed)

N1 = dict(
 id="N01_RAD", title="并网辐射网（33/11/0.4 kV）", f_hz=50,
 purpose="基础正确性：潮流、IEC 60909 最大/最小、三相/单相、电动机贡献、低压侧",
 buses=[dict(name="B33",un_kv=33),dict(name="B11",un_kv=11),dict(name="F1A",un_kv=11),dict(name="F1B",un_kv=11),dict(name="F2A",un_kv=11),dict(name="LV1",un_kv=0.4)],
 ext_grids=[GRID33],
 trafos=[dict(name="T1",type="T33_11_20MVA",hv="B33",lv="B11",tap_pos=0),dict(name="T_LV",type="T11_04_1MVA",hv="F1A",lv="LV1",tap_pos=0)],
 lines=[dict(name="L_F1a",type="CAB11_185",frm="B11",to="F1A",km=2.0),dict(name="L_F1b",type="CAB11_95",frm="F1A",to="F1B",km=1.5),dict(name="L_F2",type="OHL11_120",frm="B11",to="F2A",km=4.0)],
 loads=[dict(name="LD_F1A",bus="F1A",p_mw=3.0,q_mvar=1.0),dict(name="LD_F1B",bus="F1B",p_mw=1.5,q_mvar=0.5),dict(name="LD_F2A",bus="F2A",p_mw=2.5,q_mvar=0.8),dict(name="LD_LV1",bus="LV1",p_mw=0.6,q_mvar=0.2)],
 motors=[dict(name="M_F2A",bus="F2A",p_mech_mw=0.8,cos_phi=0.88,eff_pct=95,i_lr_pu=6.0,rx=0.1,un_kv=11)],
 sync_gens=[], converters=[], switches=[],
)
import copy
N3 = copy.deepcopy(N1); N3.update(id="N03_IBR", title="并网含变流器（N1 加光伏和储能）",
 purpose="变流器电流源贡献；变流器全部退出时结果应与 N1 完全一致；缺参数关口")
N3["converters"]=[
 dict(name="PV1",bus="F1B",sn_mva=4.0,p_mw=3.5,q_mvar=0.0,control="grid_following",k_limit=1.2,neg_seq_injection=False,kind="pv"),
 dict(name="BESS1",bus="B11",sn_mva=5.0,p_mw=2.0,q_mvar=0.0,control="grid_following",k_limit=1.5,neg_seq_injection=False,kind="bess"),
]
N2 = dict(
 id="N02_DUAL", title="双主变单母分段加环网（33/11 kV）", f_hz=50,
 purpose="开关状态批量、母联分合、合环、N-1、过负荷判据、状态恢复",
 buses=[dict(name="B33",un_kv=33),dict(name="B11_I",un_kv=11),dict(name="B11_II",un_kv=11),dict(name="R1",un_kv=11),dict(name="R2",un_kv=11),dict(name="R3",un_kv=11)],
 ext_grids=[GRID33],
 trafos=[dict(name="T1",type="T33_11_16MVA",hv="B33",lv="B11_I",tap_pos=0),dict(name="T2",type="T33_11_16MVA",hv="B33",lv="B11_II",tap_pos=0)],
 lines=[dict(name="L1",type="CAB11_185",frm="B11_I",to="R1",km=1.2),dict(name="L2",type="CAB11_185",frm="R1",to="R2",km=1.0),
        dict(name="L3",type="CAB11_185",frm="B11_II",to="R3",km=1.5),dict(name="L4",type="CAB11_185",frm="R3",to="R2",km=0.8)],
 loads=[dict(name="LD_I",bus="B11_I",p_mw=5.0,q_mvar=1.6),dict(name="LD_II",bus="B11_II",p_mw=5.5,q_mvar=1.8),
        dict(name="LD_R1",bus="R1",p_mw=2.0,q_mvar=0.7),dict(name="LD_R2",bus="R2",p_mw=1.8,q_mvar=0.6),dict(name="LD_R3",bus="R3",p_mw=2.2,q_mvar=0.7)],
 motors=[], sync_gens=[], converters=[],
 switches=[sw("QF_TIE","bus_bus","B11_I","B11_II",False), sw("QF_T1","trafo","B11_I","T1",True), sw("QF_T2","trafo","B11_II","T2",True),
           sw("QF_L1","line","B11_I","L1",True), sw("QS_NOP","line","R2","L4",False)],
)
N4 = dict(
 id="N04_ISL_SG", title="离网，同步柴发供电（11 kV）", f_hz=50,
 purpose="离网参考电源、同步机短路贡献、单机与双机方式、离网但非变流器主导（等级不应自动降为 C）",
 buses=[dict(name="G11",un_kv=11),dict(name="LD1",un_kv=11),dict(name="LD2",un_kv=11)],
 ext_grids=[],
 sync_gens=[dict(name="DG1",bus="G11",sn_mva=2.5,un_kv=11,cos_phi_n=0.8,xd2_pu=0.16,ra_pu=0.016,p_mw=None,u_set_pu=1.0,reference=True),
            dict(name="DG2",bus="G11",sn_mva=2.5,un_kv=11,cos_phi_n=0.8,xd2_pu=0.16,ra_pu=0.016,p_mw=1.2,u_set_pu=1.0,reference=False)],
 trafos=[], lines=[dict(name="L_D1",type="CAB11_185",frm="G11",to="LD1",km=0.8),dict(name="L_D2",type="CAB11_95",frm="G11",to="LD2",km=1.2)],
 loads=[dict(name="LD_1",bus="LD1",p_mw=1.5,q_mvar=0.5),dict(name="LD_2",bus="LD2",p_mw=1.0,q_mvar=0.35)],
 motors=[], converters=[], switches=[sw("QF_DG2","gen","G11","DG2",True)],
)
N5 = dict(
 id="N05_ISL_GFM", title="离网，纯变流器供电（11 kV，构网型储能作参考）", f_hz=50,
 purpose="纯变流器孤岛：参考电源必填、IEC 最小短路无有效馈入、完整法上限校核、结果应为 C 级",
 buses=[dict(name="M11",un_kv=11),dict(name="LD1",un_kv=11),dict(name="PVB",un_kv=11)],
 ext_grids=[], sync_gens=[], trafos=[],
 lines=[dict(name="L_M1",type="CAB11_185",frm="M11",to="LD1",km=0.6),dict(name="L_PV",type="CAB11_95",frm="M11",to="PVB",km=0.9)],
 loads=[dict(name="LD_M",bus="M11",p_mw=0.8,q_mvar=0.2),dict(name="LD_1",bus="LD1",p_mw=2.0,q_mvar=0.6)],
 motors=[],
 converters=[dict(name="BESS_A",bus="M11",sn_mva=2.5,p_mw=None,q_mvar=None,control="grid_forming",k_limit=1.5,neg_seq_injection=False,kind="bess",reference=True,u_set_pu=1.0),
             dict(name="BESS_B",bus="M11",sn_mva=2.5,p_mw=0.8,q_mvar=0.2,control="grid_forming",k_limit=1.5,neg_seq_injection=False,kind="bess",reference=False),
             dict(name="PV1",bus="PVB",sn_mva=1.5,p_mw=1.0,q_mvar=0.0,control="grid_following",k_limit=1.2,neg_seq_injection=False,kind="pv",reference=False)],
 switches=[],
)
NETS = {n["id"]: n for n in (N1,N2,N3,N4,N5)}

# ---------------- v0.2 新增网络 ----------------
LINE_TYPES.update({
 "CAB10_CU240": dict(r1=0.0754, x1=0.087, c1_nf=370, r0=0.3016, x0=0.348, c0_nf=370, i_rated_ka=0.480, end_temp_c=250, kind="cable"),
 "OHL10_120":   dict(r1=0.270, x1=0.335, c1_nf=10, r0=0.420, x0=1.340, c0_nf=5, i_rated_ka=0.380, end_temp_c=200, kind="overhead"),
 "OHL35_185":   dict(r1=0.170, x1=0.380, c1_nf=9.5, r0=0.320, x0=1.140, c0_nf=5, i_rated_ka=0.510, end_temp_c=200, kind="overhead"),
})
TRAFO_TYPES.update({
 "T35_10_10MVA": dict(sn_mva=10, hv_kv=35, lv_kv=10.5, uk_pct=7.5, ukr_pct=0.6, pfe_kw=9, i0_pct=0.15, vector="YNd11",
                      uk0_pct=7.5, ukr0_pct=0.6, tap_side="hv", tap_min=-3, tap_max=3, tap_step_pct=2.5, lv_neutral="isolated"),
})
TRAFO3W_TYPES = {
 "T110_35_10_40MVA": dict(sn_hv_mva=40, sn_mv_mva=40, sn_lv_mva=20, hv_kv=110, mv_kv=38.5, lv_kv=10.5,
                          uk_hm_pct=10.5, uk_ml_pct=6.5, uk_hl_pct=17.5, ukr_hm_pct=0.30, ukr_ml_pct=0.30, ukr_hl_pct=0.30,
                          pfe_kw=30, i0_pct=0.10, vector="YNyn0d11", tap_side="hv", tap_min=-8, tap_max=8, tap_step_pct=1.25, uk_base="pandapower：每对绕组的短路电压以该对绕组中较小的额定容量为基准"),
}
GRID35 = dict(name="GRID", bus="B35", u_set_pu=1.0, sk_max_mva=800, sk_min_mva=500, rx_max=0.1, rx_min=0.1, x0x1_max=1.0, r0x0_max=0.1, x0x1_min=1.0, r0x0_min=0.1)
GRID110 = dict(name="GRID", bus="B110", u_set_pu=1.0, sk_max_mva=3000, sk_min_mva=1800, rx_max=0.1, rx_min=0.1, x0x1_max=1.0, r0x0_max=0.1, x0x1_min=1.0, r0x0_min=0.1)

def base(**kw):
    d = dict(f_hz=50, ext_grids=[], trafos=[], trafos3w=[], lines=[], loads=[], motors=[], sync_gens=[], converters=[], shunts=[], switches=[])
    d.update(kw); return d
for _n in (N1, N2, N3, N4, N5):
    _n.setdefault("trafos3w", []); _n.setdefault("shunts", [])

N6 = base(id="N06_CN35", title="国内典型 35/10 kV 变电站（10 kV 不接地）",
 purpose="变压器额定电压不等于母线标称电压（10.5 kV 对 10 kV）；分接头不在主分接；并联电容器；两相短路；不接地系统不做单相短路",
 buses=[dict(name="B35",un_kv=35),dict(name="B10",un_kv=10),dict(name="K1",un_kv=10),dict(name="K2",un_kv=10),dict(name="K3",un_kv=10)],
 ext_grids=[GRID35],
 trafos=[dict(name="T1",type="T35_10_10MVA",hv="B35",lv="B10",tap_pos=-1)],
 lines=[dict(name="L1",type="CAB10_CU240",frm="B10",to="K1",km=1.5),dict(name="L2",type="OHL10_120",frm="K1",to="K2",km=3.0),dict(name="L3",type="OHL10_120",frm="B10",to="K3",km=5.0)],
 loads=[dict(name="LD_K1",bus="K1",p_mw=2.5,q_mvar=0.9),dict(name="LD_K2",bus="K2",p_mw=1.2,q_mvar=0.5),dict(name="LD_K3",bus="K3",p_mw=1.8,q_mvar=0.7)],
 shunts=[dict(name="CAP1",bus="B10",q_mvar_rated=1.2,un_kv=10,kind="capacitor")])

N7 = base(id="N07_3W_SG", title="110/35/10 kV 三绕组变压器，10 kV 侧并网同步机",
 purpose="三绕组变压器；并网同步机的潮流（PV 节点）和短路贡献；机组额定电压不等于母线标称电压",
 buses=[dict(name="B110",un_kv=110),dict(name="B35",un_kv=35),dict(name="B10",un_kv=10),dict(name="F35",un_kv=35),dict(name="F10",un_kv=10)],
 ext_grids=[GRID110],
 trafos3w=[dict(name="T3W",type="T110_35_10_40MVA",hv="B110",mv="B35",lv="B10",tap_pos=2)],
 lines=[dict(name="L35",type="OHL35_185",frm="B35",to="F35",km=8.0),dict(name="L10",type="CAB10_CU240",frm="B10",to="F10",km=2.0)],
 loads=[dict(name="LD_F35",bus="F35",p_mw=12.0,q_mvar=4.0),dict(name="LD_F10",bus="F10",p_mw=3.0,q_mvar=1.0),dict(name="LD_B10",bus="B10",p_mw=2.0,q_mvar=0.7)],
 sync_gens=[dict(name="SG1",bus="B10",sn_mva=6.0,un_kv=10.5,cos_phi_n=0.8,xd2_pu=0.14,ra_pu=0.014,p_mw=4.0,u_set_pu=1.02,reference=False)])

def _big():
    buses=[dict(name="B33",un_kv=33),dict(name="B11_I",un_kv=11),dict(name="B11_II",un_kv=11)]; lines=[]; loads=[]
    for f in range(1,7):
        prev = "B11_I" if f<=3 else "B11_II"
        for k in range(1,9):
            nm=f"F{f}N{k}"; buses.append(dict(name=nm,un_kv=11))
            lines.append(dict(name=f"L_F{f}_{k}",type="CAB11_185" if k<=4 else "CAB11_95",frm=prev,to=nm,km=0.6))
            loads.append(dict(name=f"LD_{nm}",bus=nm,p_mw=0.25,q_mvar=0.08)); prev=nm
    return base(id="N08_BIG", title="较大规模配电网（51 母线，6 条馈线）",
     purpose="批量任务的耗时、全母线短路扫描、大结果文件的处理；数值本身与 N2 同类",
     buses=buses, ext_grids=[GRID33],
     trafos=[dict(name="T1",type="T33_11_20MVA",hv="B33",lv="B11_I",tap_pos=0),dict(name="T2",type="T33_11_20MVA",hv="B33",lv="B11_II",tap_pos=0)],
     lines=lines, loads=loads, switches=[sw("QF_TIE","bus_bus","B11_I","B11_II",False)])
N8 = _big()

N9 = base(id="N09_MG", title="并网型微电网，可并网可离网（柴发、储能、光伏）",
 purpose="同一网络的并网和离网两种方式；参考电源随方式切换；离网有同步电源与纯变流器两种情形的等级判定",
 buses=[dict(name="B33",un_kv=33),dict(name="M11",un_kv=11),dict(name="LDA",un_kv=11),dict(name="LDB",un_kv=11)],
 ext_grids=[GRID33],
 trafos=[dict(name="T1",type="T33_11_16MVA",hv="B33",lv="M11",tap_pos=0)],
 lines=[dict(name="L_A",type="CAB11_185",frm="M11",to="LDA",km=1.0),dict(name="L_B",type="CAB11_95",frm="M11",to="LDB",km=1.5)],
 loads=[dict(name="LD_A",bus="LDA",p_mw=2.5,q_mvar=0.8),dict(name="LD_B",bus="LDB",p_mw=1.5,q_mvar=0.5)],
 sync_gens=[dict(name="DG1",bus="M11",sn_mva=2.5,un_kv=11,cos_phi_n=0.8,xd2_pu=0.16,ra_pu=0.016,p_mw=1.0,u_set_pu=1.0,reference=False)],
 converters=[dict(name="BESS1",bus="M11",sn_mva=3.0,p_mw=0.5,q_mvar=0.0,control="grid_forming",k_limit=1.5,neg_seq_injection=False,kind="bess",reference=False,u_set_pu=1.0),
             dict(name="PV1",bus="M11",sn_mva=3.0,p_mw=2.0,q_mvar=0.0,control="grid_following",k_limit=1.2,neg_seq_injection=False,kind="pv",reference=False)],
 switches=[sw("QF_PCC","trafo","M11","T1",True)])


LINE_TYPES.update({
 "CAB14_AL150_60HZ": dict(r1=0.206, x1=0.125, c1_nf=240, r0=0.824, x0=0.500, c0_nf=240, i_rated_ka=0.300, end_temp_c=250, kind="cable"),
})
TRAFO_TYPES.update({
 "T11_04_2500KVA": dict(sn_mva=2.5, hv_kv=11, lv_kv=0.4, uk_pct=6.25, ukr_pct=0.9, pfe_kw=2.5, i0_pct=0.15, vector="Dyn11",
                        uk0_pct=6.25, ukr0_pct=0.9, tap_side="hv", tap_min=-2, tap_max=2, tap_step_pct=2.5, lv_neutral="solid"),
 "T138_048_2MVA": dict(sn_mva=2.0, hv_kv=13.8, lv_kv=0.48, uk_pct=5.75, ukr_pct=1.0, pfe_kw=3.0, i0_pct=0.20, vector="Dyn11",
                       uk0_pct=5.75, ukr0_pct=1.0, tap_side="hv", tap_min=-2, tap_max=2, tap_step_pct=2.5, lv_neutral="solid"),
})
def _g11(name, bus):
    return dict(name=name, bus=bus, u_set_pu=1.0, sk_max_mva=350, sk_min_mva=250, rx_max=0.1, rx_min=0.1, x0x1_max=1.0, r0x0_max=0.1, x0x1_min=1.0, r0x0_min=0.1)
N10 = base(id="N10_DC", title="数据中心供电：双路 11 kV 市电、母联、四台 11/0.4 kV 变压器、两台备用柴发",
 purpose="双电源和母联备自投方式；多个外部电网；备用柴发经开关投入后的离网运行；低压侧大短路电流；重要负荷与全部负荷",
 buses=[dict(name="MV_A",un_kv=11),dict(name="MV_B",un_kv=11),dict(name="LV_A1",un_kv=0.4),dict(name="LV_A2",un_kv=0.4),dict(name="LV_B1",un_kv=0.4),dict(name="LV_B2",un_kv=0.4)],
 ext_grids=[_g11("GRID_A","MV_A"),_g11("GRID_B","MV_B")],
 trafos=[dict(name="TA1",type="T11_04_2500KVA",hv="MV_A",lv="LV_A1",tap_pos=0),dict(name="TA2",type="T11_04_2500KVA",hv="MV_A",lv="LV_A2",tap_pos=0),
         dict(name="TB1",type="T11_04_2500KVA",hv="MV_B",lv="LV_B1",tap_pos=0),dict(name="TB2",type="T11_04_2500KVA",hv="MV_B",lv="LV_B2",tap_pos=0)],
 loads=[dict(name="IT_A1",bus="LV_A1",p_mw=1.6,q_mvar=0.53),dict(name="IT_A2",bus="LV_A2",p_mw=1.6,q_mvar=0.53),dict(name="IT_B1",bus="LV_B1",p_mw=1.6,q_mvar=0.53),dict(name="IT_B2",bus="LV_B2",p_mw=1.6,q_mvar=0.53)],
 sync_gens=[dict(name="DG_A",bus="MV_A",sn_mva=2.5,un_kv=11,cos_phi_n=0.8,xd2_pu=0.16,ra_pu=0.016,p_mw=None,u_set_pu=1.0,reference=False),
            dict(name="DG_B",bus="MV_B",sn_mva=2.5,un_kv=11,cos_phi_n=0.8,xd2_pu=0.16,ra_pu=0.016,p_mw=1.5,u_set_pu=1.0,reference=False)],
 switches=[sw("QF_TIE","bus_bus","MV_A","MV_B",False), sw("QF_DG_A","gen","MV_A","DG_A",False), sw("QF_DG_B","gen","MV_B","DG_B",False)])
N11 = base(id="N11_60HZ", f_hz=60, title="60 Hz 系统：13.8/0.48 kV，带低压电动机",
 purpose="系统频率不是 50 Hz 时的处理（线路电抗按 60 Hz 给出）；13.8 kV 和 0.48 kV 电压等级",
 buses=[dict(name="B138",un_kv=13.8),dict(name="B138B",un_kv=13.8),dict(name="LV048",un_kv=0.48)],
 ext_grids=[dict(name="GRID", bus="B138", u_set_pu=1.0, sk_max_mva=500, sk_min_mva=300, rx_max=0.1, rx_min=0.1, x0x1_max=1.0, r0x0_max=0.1, x0x1_min=1.0, r0x0_min=0.1)],
 trafos=[dict(name="T1",type="T138_048_2MVA",hv="B138B",lv="LV048",tap_pos=0)],
 lines=[dict(name="L1",type="CAB14_AL150_60HZ",frm="B138",to="B138B",km=2.0)],
 loads=[dict(name="LD_MV",bus="B138B",p_mw=4.0,q_mvar=1.3),dict(name="LD_LV",bus="LV048",p_mw=1.2,q_mvar=0.4)],
 motors=[dict(name="M_LV",bus="LV048",p_mech_mw=0.3,cos_phi=0.86,eff_pct=94,i_lr_pu=6.0,rx=0.15,un_kv=0.48)])
NETS = {n["id"]: n for n in (N1,N2,N3,N4,N5,N6,N7,N8,N9,N10,N11)}
