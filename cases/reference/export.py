# -*- coding: utf-8 -*-
import sys, os, json, math, copy, shutil, warnings
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
import pandapower as pp, pandapower.shortcircuit as sc
from nets import NETS, LINE_TYPES, TRAFO_TYPES, TRAFO3W_TYPES
from run import CASES, COLS, build, lf_rows

OUT = sys.argv[1]
os.makedirs(f"{OUT}/networks", exist_ok=True); os.makedirs(f"{OUT}/suites", exist_ok=True); os.makedirs(f"{OUT}/expected", exist_ok=True); os.makedirs(f"{OUT}/reference", exist_ok=True)

def neutral(spec):
    d = copy.deepcopy(spec)
    d["schema"] = "pf-neutral-network/1.0"
    d["data_status"] = "fictional"
    d["line_types"] = {k: LINE_TYPES[k] for k in sorted({l["type"] for l in spec["lines"]})}
    d["trafo_types"] = {k: TRAFO_TYPES[k] for k in sorted({t["type"] for t in spec["trafos"]})}
    d["trafo3w_types"] = {k: TRAFO3W_TYPES[k] for k in sorted({t["type"] for t in spec.get("trafos3w", [])})}
    d.setdefault("trafos3w", []); d.setdefault("shunts", [])
    for m in d["motors"]:
        p = m["p_mech_mw"]/(m["eff_pct"]/100); m["p_el_mw"] = round(p,6); m["q_mvar"] = round(p*math.tan(math.acos(m["cos_phi"])),6)
    for g in d["sync_gens"]:
        g["ra_ohm"] = round(g["ra_pu"]*g["un_kv"]**2/g["sn_mva"],6); g["xd2_ohm"] = round(g["xd2_pu"]*g["un_kv"]**2/g["sn_mva"],6)
    for c in d["converters"]:
        c["i_rated_ka"] = round(c["sn_mva"]/(math.sqrt(3)*next(b["un_kv"] for b in d["buses"] if b["name"]==c["bus"])),6)
    order = ["schema","id","title","purpose","data_status","f_hz","buses","ext_grids","trafos","trafos3w","lines","loads","motors","shunts","sync_gens","converters","switches","line_types","trafo_types","trafo3w_types"]
    return {k: d[k] for k in order}

specs = dict(NETS)
x = copy.deepcopy(NETS["N03_IBR"]); x["id"]="N03X_IBR_MISSING"; x["title"]="N3 的缺陷变体：PV1 缺限流倍数"; x["purpose"]="验证变流器短路参数缺失关口"
x["converters"][0]["k_limit"] = None
specs["N03X_IBR_MISSING"] = x
for nid, s in specs.items():
    json.dump(neutral(s), open(f"{OUT}/networks/{nid}.json","w",encoding="utf-8"), ensure_ascii=False, indent=1)

rows=[]
for c in CASES:
    r = dict(zip(["case_id","network","switch_overrides","load_scale","gen_scale","reference_source","outage","calc","sc_minmax","sc_fault_types","sc_locations","expect","note"], c))
    r["sc_method"] = "iec60909" if r["sc_minmax"] else ""
    nid = r["network"]
    r["expect_grade"] = "" if r["expect"].startswith("reject") else ("C" if (nid.startswith("N05") or r["case_id"]=="N09-C03") else "A或B")
    rows.append(r)
pd.DataFrame(rows)[COLS[:-1]+["expect_grade","note"]].to_csv(f"{OUT}/suites/core.csv", index=False, encoding="utf-8-sig")

LFB, LFBR, SC, SUMM = [], [], [], []
ver = f"pandapower {pp.__version__}"
for c in CASES:
    cid, nid, *_ , = c[0], c[1]
    expect = c[11]
    if expect == "reject:E_TOPOLOGY_INVALID":
        SUMM.append(dict(case_id=cid, lf_converged="", note="应在拓扑核对阶段被拒绝，不进入计算")); continue
    spec = specs[nid]
    net, b = build(spec, c)
    try:
        pp.runpp(net, numba=False, calculate_voltage_angles=True, init="dc", max_iteration=30, tolerance_mva=1e-8)
    except Exception as e:
        SUMM.append(dict(case_id=cid, lf_converged=False, note="参考计算不收敛（" + type(e).__name__ + "）")); continue
    bus, br = lf_rows(cid, net)
    LFB += bus; LFBR += br
    vv = net.res_bus.vm_pu.dropna()
    ploss = float(net.res_line.pl_mw.sum(skipna=True) + net.res_trafo.pl_mw.sum(skipna=True))
    lmax = max([x["loading_pct"] for x in br]) ; lel = max(br, key=lambda x: x["loading_pct"])["element"]
    SUMM.append(dict(case_id=cid, lf_converged=True, u_min_pu=round(vv.min(),6), u_min_bus=net.bus.name[vv.idxmin()], u_max_pu=round(vv.max(),6), u_max_bus=net.bus.name[vv.idxmax()],
                     loading_max_pct=lmax, loading_max_element=lel, loss_mw=round(ploss,6), note=""))
    if expect.startswith("reject"): continue
    if "sc" in c[7] and c[8]:
        locs = [x["name"] for x in spec["buses"]] if c[10]=="all_buses" else c[10].split(";")
        if nid.startswith("N05") or cid=="N09-C03":
            tot = sum(k["k_limit"]*k["sn_mva"]/(math.sqrt(3)*11) for k in spec["converters"])
            for loc in locs:
                if c[8]=="max":
                    SC.append(dict(case_id=cid, location=loc, fault_type="3ph", method="iec60909", minmax="max", ikss_ka=round(tot,5), ip_ka="", ib_ka="", ik_ka=round(tot,5), ith_ka="", skss_mva=round(math.sqrt(3)*11*tot,4),
                                   purpose="设备选型", ref_source="解析值：各变流器限流电流的算术和", compare="上限：计算值不应超过本值的 1.02 倍；IEC 60909 结果应接近本值"))
                else:
                    SC.append(dict(case_id=cid, location=loc, fault_type="3ph", method="iec60909", minmax="min", ikss_ka=0, ip_ka="", ib_ka="", ik_ka="", ith_ka="", skss_mva=0,
                                   purpose="保护灵敏度", ref_source="IEC 60909 最小短路不计变流器馈入", compare="应返回无有效馈入的提示，结果不得用于灵敏度判定"))
            continue
        for ft in c[9].split(";"):
            f = {"3ph":"3ph","1ph_g":"1ph","2ph":"2ph"}[ft]
            sc.calc_sc(net, fault=f, case=c[8], ip=True, ith=True, tk_s=1.0, lv_tol_percent=10)
            for loc in locs:
                r = net.res_bus_sc.loc[b[loc]]
                g = lambda k: "" if (k not in r or pd.isna(r[k])) else round(float(r[k]),5)
                un = net.bus.vn_kv[b[loc]]
                SC.append(dict(case_id=cid, location=loc, fault_type=ft, method="iec60909", minmax=c[8], ikss_ka=g("ikss_ka"), ip_ka=g("ip_ka"), ib_ka="", ik_ka="", ith_ka=g("ith_ka"),
                               skss_mva=round(math.sqrt(3)*un*float(r["ikss_ka"]),3), purpose="设备选型" if c[8]=="max" else "保护灵敏度", ref_source=ver, compare="数值对比"))
pd.DataFrame(LFB).to_csv(f"{OUT}/expected/lf_bus.csv", index=False, encoding="utf-8-sig")
pd.DataFrame(LFBR).to_csv(f"{OUT}/expected/lf_branch.csv", index=False, encoding="utf-8-sig")
pd.DataFrame(SC).to_csv(f"{OUT}/expected/sc_results.csv", index=False, encoding="utf-8-sig")
pd.DataFrame(SUMM).to_csv(f"{OUT}/expected/summary.csv", index=False, encoding="utf-8-sig")
B, BS = [], []
i = 0
for tie, outg in (("", ""), ("QF_TIE=closed", ""), ("QF_TIE=closed", "T1")):
    for ls in (0.4,0.5,0.6,0.7,0.8,0.9,1.0,1.1,1.2,1.3):
        i += 1; cid = f"N08-B{i:02d}"
        case = (cid,"N08_BIG",tie,ls,1.0,"",outg,"lf","","","","ok","")
        net, b = build(NETS["N08_BIG"], case)
        pp.runpp(net, numba=False, calculate_voltage_angles=True, init="dc", max_iteration=30, tolerance_mva=1e-8)
        vv = net.res_bus.vm_pu.dropna(); lt = pd.concat([net.res_line.loading_percent, net.res_trafo.loading_percent]).dropna()
        B.append(dict(case_id=cid, network="N08_BIG", switch_overrides=tie, load_scale=ls, gen_scale=1.0, reference_source="", outage=outg, calc="lf", sc_method="", sc_minmax="", sc_fault_types="", sc_locations="", expect="ok", expect_grade="A或B", note="批量耗时测试"))
        BS.append(dict(case_id=cid, lf_converged=True, u_min_pu=round(vv.min(),6), u_max_pu=round(vv.max(),6), loading_max_pct=round(lt.max(),3), loss_mw=round(float(net.res_line.pl_mw.sum()+net.res_trafo.pl_mw.sum()),6)))
pd.DataFrame(B).to_csv(f"{OUT}/suites/batch-n08.csv", index=False, encoding="utf-8-sig")
pd.DataFrame(BS).to_csv(f"{OUT}/expected/summary-batch-n08.csv", index=False, encoding="utf-8-sig")
for f in ("nets.py","run.py","export.py"): shutil.copy(f, f"{OUT}/reference/{f}")
print(pd.DataFrame(SUMM).to_string()); print(len(LFB), len(LFBR), len(SC))
