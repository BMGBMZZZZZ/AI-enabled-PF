"""离线重算：手算点、线路温度、热效应及停止点 1 的差异。保留官方对比文件。"""
import json
import math
from pathlib import Path
import sys
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, INITIAL, CASES, SPEC, IDS, read_csv, table, dump, source, digest

OUT = ROOT/"ft/FT-T01-004/output"


def write(name, items):
    table(OUT/name, " ".join(items[0]), items)


def analyze_faults():
    """从现场阻抗、电流和命令回读复核。各条三相记录均独立校验电压系数。"""
    data, types, results = {}, {}, []
    for i, line in enumerate(source(4).read_text(encoding="utf8").splitlines(), 1):
        row = json.loads(line)
        event = row["event"]
        if event == "thermal_inputs":
            types[row["obj"][1]] = {k:v["value"] for k,v in row["fields"].items()}
        if event == "options":
            options = row["current"]
        if event == "fault":
            key = tuple(row["label"].split("|"))
            impedance = None
        if event == "impedance":
            assert row["obj"] == ["ElmTerm",key[1]] and key[2] == "3ph"
            r,x = [row["fields"][k] for k in ("m:R","m:X")]
            assert r["unit"] == x["unit"] == "Ohm"
            impedance = complex(r["value"], x["value"])
            imp_line = i
        if event != "sc_results":
            continue
        v = row["row"]
        assert key == (v["case_id"], v["location"], v["fault_type"])
        assert options["shcobj"] == ["ElmTerm", key[1]] and options["Tk"] == 1
        assert (options["iopt_mde"], options["iec_pub"], options["iopt_cdef"], options["i_lvtol"]) == (1,2016,0,10)
        assert options["iopt_cur"] == {"max":0, "min":1}[v["minmax"]]
        if key[2] != "3ph":
            continue
        assert impedance is not None
        un = next(x["un_kv"] for x in SPEC["buses"] if x["name"] == key[1])
        # 项目负责人确认的 +10% 组合；原文字的 0.95 复算保留在独立列。
        c = (1.10, 0.90 if un <= 1 else 1.00)[options["iopt_cur"]]
        case_text_c = 0.95 if un <= 1 and v["minmax"] == "min" else c
        calculated = c*un/math.sqrt(3)/abs(impedance)
        case_text_ka = case_text_c*un/math.sqrt(3)/abs(impedance)
        data[key[:2]] = (impedance, v, options["Tk"])
        results.append(dict(case_id=key[0], location=key[1], impedance_line=imp_line, result_line=i,
                            r_ohm=impedance.real, x_ohm=impedance.imag, un_kv=un, c=c,
                            c_inferred=math.sqrt(3)*v["ikss_ka"]*abs(impedance)/un,
                            reconstructed_ka=calculated, measured_ka=v["ikss_ka"],
                            relative_pct=100*(calculated/v["ikss_ka"]-1),
                            case_text_c=case_text_c, case_text_ka=case_text_ka,
                            case_text_relative_pct=100*(case_text_ka/v["ikss_ka"]-1)))
    write("impedance.csv", results)
    return data, types


def hand_checks(data):
    grid, = SPEC["ext_grids"]
    t = SPEC["trafo_types"][next(x["type"] for x in SPEC["trafos"] if x["lv"] == "B11")]
    un = t["lv_kv"]
    r = t["ukr_pct"]/100
    x = math.sqrt((t["uk_pct"]/100)**2-r**2)
    kt = 0.95*1.1/(1+0.6*x)
    zt = complex(r,x)*un**2/t["sn_mva"]
    rows = []
    for h in read_csv(CASES/"expected/hand_checks.csv"):
        if h["id"] not in ("HC-01","HC-02"):
            continue
        z, values, _ = data[h["case_id"],h["location"]]
        current = values["ikss_ka"]
        mode = values["minmax"]
        c = 1.0 if mode == "min" else 1.10
        rx = grid["rx_"+mode]
        zg = c*un**2/grid["sk_"+mode+"_mva"]*complex(rx,1)/math.hypot(rx,1)
        hand = float(h["hand_ka"])
        rows.append(dict(id=h["id"], case_id=h["case_id"], hand_ka=hand, pf_ka=current,
                         deviation_pct=100*(current/hand-1), kt=kt,
                         without_kt_ka=c*un/math.sqrt(3)/abs(zg+zt),
                         with_kt_ka=c*un/math.sqrt(3)/abs(zg+kt*zt),
                         kt_from_r=(z.real-zg.real)/zt.real, kt_from_x=(z.imag-zg.imag)/zt.imag))
    write("hand.csv", rows)


def temperatures(data, types):
    # C02 不计电机，F2A 与 F1B 侧均为单路供电；分别扣除上游 B11。
    measured = []
    for end, names in (("F2A", ["L_F2"]), ("F1B", ["L_F1a","L_F1b"])):
        z = data[IDS[1],end][0] - data[IDS[1],"B11"][0]
        path = [next(x for x in SPEC["lines"] if x["name"] == n) for n in names]
        temps = {types[x["type"]]["rtemp"] for x in path}
        theta, = temps
        alpha, = {types[x["type"]]["alpha"] for x in path}
        tmax, = {types[x["type"]]["tmax"] for x in path}
        r20 = sum(types[x["type"]]["rline"]*x["km"] for x in path)
        reactance = sum(types[x["type"]]["xline"]*x["km"] for x in path)
        measured.append(dict(path="+".join(names), end=end, r20_ohm=r20, rtemp_c=theta, tmax_c=tmax,
            pf_alpha_per_k=alpha, measured_delta_r_ohm=z.real, measured_delta_x_ohm=z.imag,
            expected_x_ohm=reactance, r_at_tmax_004_ohm=r20*(1+0.004*(tmax-20)),
            r_at_rtemp_004_ohm=r20*(1+0.004*(theta-20)), r_at_rtemp_alpha_ohm=r20*(1+alpha*(theta-20)),
            coefficient_from_delta_r=(z.real/r20-1)/(theta-20), inferred_c=20+(z.real/r20-1)/0.004))
    write("temperature.csv", measured)


def thermal(data):
    """保留首轮热效应估算，在同一 κ 下量化修正。完整分路分析见 SP-07。"""
    ref = {(r["case_id"],r["location"]):r for r in read_csv(CASES/"expected/sc_results.csv")
           if r["fault_type"] == "3ph"}
    rows,corrections = [],[]
    for (cid, bus), (_, v, duration) in data.items():
        result = dict(case_id=cid, location=bus, tk_s=duration, ikss_over_ik=v["ikss_ka"]/v["ik_ka"])
        for prefix, source_row in (("pf", v), ("ref", ref[cid,bus])):
            i, ip, ith = (float(source_row[k]) for k in ("ikss_ka","ip_ka","ith_ka"))
            kappa = ip/(math.sqrt(2)*i)
            a = 2*SPEC["f_hz"]*duration*math.log(kappa-1)
            m = math.expm1(a)/a  # 仅重建归档旧式；不能用它作当前的 m
            updated = math.expm1(2*a)/a
            corrections.append(dict(case_id=cid,location=bus,source=prefix,kappa=kappa,a=a,old_m=m,
                                    m=updated,delta_m=updated-m,old_n=(ith/i)**2-m,n=(ith/i)**2-updated,
                                    old_ith_n1_ka=i*math.sqrt(1+m),ith_n1_ka=i*math.sqrt(1+updated),
                                    ith_ka=ith,original_line=len(rows)+2))
            for name, val in dict(kappa=kappa, m=m, m_plus_n=(ith/i)**2, n=(ith/i)**2-m,
                                  ith_n1_ka=i*math.sqrt(1+m), ith_ka=ith).items():
                result[prefix+"_"+name] = val
        rows.append(result)
    old = OUT/"thermal.csv"
    assert digest(old)=="24ef647bed6f8ed88479b137ff05202b39d38fd8240cf7bd7577c0b1e78c291e"
    assert read_csv(old)==[{k:str(v) for k,v in r.items()} for r in rows]
    write("thermal-correction.csv", corrections)


def differences():
    rows = read_csv(INITIAL/"compare/compare_detail.csv")
    scope = [dict(detail_line=i, **x) for i,x in enumerate(rows,2) if x["key"].split("|")[0] in IDS]
    counts = Counter(x["verdict"] for x in scope)
    table(INITIAL/"compare/scope.csv", " ".join(scope[0]), scope)
    dump(INITIAL/"compare/scope.json", dict(cases=IDS, all_rows=len(rows), in_scope=len(scope), verdicts=counts,
         not_in_scope=Counter(x["verdict"] for x in rows if x["key"].split("|")[0] not in IDS),
         ikss_matches=sum(x["field"]=="ikss_ka" and x["verdict"]=="一致" for x in scope)))
    bad = []
    for row in scope:
        if row["verdict"] == "一致":
            continue
        cid, key, *_ = row["key"].split("|")
        if row["field"] == "ith_ka" and cid == IDS[0] and key in ("B11","F2A"):
            category = "算法差异"
            line = {"B11":2,"F2A":4}[key]
            reason = (f"同点 I″k 和 ip 在限差内；Tk=1 s。按各自峰值估算交流热效应，参考 n≈1，"
                      f"PF 有衰减。见 ft/FT-T01-004/output/thermal.csv:{line} 和 spikes/SP-04/notes.md。")
        elif row["verdict"] == "缺失" and cid == IDS[2] and key in ("L_F2","F2A"):
            category = "约定差异"
            reason = {"F2A":"母线失电，参考表保留空电压行；实测见 spikes/SP-04/output.txt:330-331。",
                      "L_F2":"线路停运，参考表保留零功率行；实测见 spikes/SP-04/output.txt:307-308,339。"}[key]
            reason += "按设计 §8.4 不输出失电对象。"
        else:
            raise ValueError("尚待分析的对比差异：" + row["key"])
        bad.append(dict(case_id=cid, **{k:row[k] for k in ("kind","key","field","expected","actual","rel_pct")},
                        category=category, reason=reason))
    table(INITIAL/"discrepancies.csv", "case_id kind key field expected actual rel_pct category reason", bad)


if __name__ == "__main__":
    data, types = analyze_faults()
    hand_checks(data)
    temperatures(data, types)
    thermal(data)
    differences()
