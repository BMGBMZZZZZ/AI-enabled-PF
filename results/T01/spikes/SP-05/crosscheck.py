"""完整法母线相量、潮流快照和变流器正序跌落分开核对。"""
import cmath
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, source, dump, table, HEADERS
from neutral import require, network

OUT = ROOT/"ft/FT-T01-005/output"


def rows(name):
    f = source(5).with_name(name)
    data = [dict(line=i, **json.loads(t)) for i,t in enumerate(f.read_text(encoding="utf8").splitlines(),1)]
    require(data[-1]["event"]=="complete", "未完成："+name)
    return data


def analyze():
    iec = rows("output.txt")
    full = rows("output-full.txt")
    extra = rows("output-injection.txt")
    starts, injections = [], []
    points = {r["label"]:r for r in full if r["event"]=="sc_observation"}
    for r in full:
        if r["event"]!="prefault":
            continue
        cid, loc, ft, method = r["label"].split("|")
        require((ft,method)==("3ph","complete"),"完整法范围变化")
        lf, = [x["row"] for x in iec if x["event"]=="lf_bus" and x["row"]["case_id"]==cid and x["row"]["bus"]==loc]
        require((lf["u_pu"],lf["angle_deg"]) == (r["lf_u"],r["lf_deg"]), "两进程单算潮流不一致")
        v = r["values"]
        phasor = complex(v["m:urpref"], v["m:uipref"])
        delta = math.remainder(math.degrees(cmath.phase(phasor))-lf["angle_deg"],360)
        diff = abs(phasor)-lf["u_pu"]
        require(math.isclose(abs(phasor),v["m:upref"],rel_tol=1e-8) and
                abs(math.remainder(math.degrees(cmath.phase(phasor))-v["m:phiupref"],360))<1e-7,
                "故障前相量分量不自洽")
        equal = abs(diff)<=0.001 and abs(delta)<=0.05
        require(equal==r["matches"], "初始状态复算不一致")
        starts.append(dict(case_id=cid, location=loc, lf_u_pu=lf["u_pu"], lf_angle_deg=lf["angle_deg"],
                           pref_u_pu=abs(phasor), pref_angle_deg=v["m:phiupref"], delta_u_pu=diff,
                           delta_angle_deg=delta, matches=equal, raw_line=r["line"]))
    input_data = network("N05")
    converters = {x["name"]:x for x in input_data["converters"]}
    buses = {x["name"]:x["un_kv"] for x in input_data["buses"]}
    for i,r in enumerate(extra):
        if r["event"]=="sc_observation":
            first = points[r["label"]]
            require(first["fault"]==r["fault"] and first["source_ka"]==r["source_ka"], "跨进程完整法读数变化")
        if r["event"]!="converter_probe":
            continue
        context = extra[i+1]
        name = r["obj"][1]
        x = converters[name]
        require(context["event"]=="converter_lf" and context["source"]==name and
                context["bus"]==x["bus"],"变流器现场记录错位")
        v = {k:a["value"] for k,a in r["fields"].items() if a}
        for key,unit in [("c:du1ss","p.u."),("c:di1ss","p.u."),("m:Ikss:bus1","kA"),
                         ("imax","p.u."),("sgn","MVA")]:
            require(r["fields"][key]["unit"].strip()==unit and math.isfinite(v[key]), "通道或单位异常："+key)
        require(v["c:di1ss"]==v["m:di1ss:bus1"] and v["c:du1ss"]==v["m:du1ss:bus1"] and
                v["shcDeadband"]==0 and v["iShcModel"]==3, "电压跌落和电流源口径不符")
        nominal = x["sn_mva"]/(math.sqrt(3)*buses[x["bus"]])
        limit = nominal*x["k_limit"]
        predicted = min(v["Kfactor"]*v["c:du1ss"], v["imax"])
        require(v["c:di1ss"]==predicted,"静态发电机附加电流不满足模型")
        injections.append(dict(fault=context["fault"], source=name, bus=x["bus"], same_bus=context["same_bus"],
                               lf_u_pu=context["u_pu"], du_pu=v["c:du1ss"], delta_pu=v["c:du1ss"]-context["u_pu"],
                               di_pu=v["c:di1ss"], imax_pu=v["imax"], predicted_pu=predicted, limit_ka=limit,
                               terminal_ka=v["m:Ikss:bus1"], excess_pct=(v["m:Ikss:bus1"]/limit-1)*100,
                               raw_line=r["line"]))
    minimum, = [r for r in iec if r["event"]=="sc_observation" and r["no_infeed"]]
    require(abs(minimum["fault"]["m:Ikss"])<1e-6 and set(minimum["source_ka"])==set(converters)
            and all(v==0 for v in minimum["source_ka"].values()),"存在最小馈入")
    require(len(starts)==len(points)==len(injections)==9 and
            len({(x["fault"],x["source"]) for x in injections})==9, "缺测或重复")
    table(OUT/"prefault.csv", " ".join(starts[0]), starts)
    table(OUT/"injection.csv", " ".join(injections[0]), injections)
    table(OUT/"complete.csv", HEADERS["sc_results"], [r["row"] for r in full if r["event"]=="complete_results"])
    summary = dict(minimum_ka=minimum["fault"]["m:Ikss"], minimum_source_ka=minimum["source_ka"],
                   iec_limit_sum_ka=sum(x["i_rated_ka"]*x["k_limit"] for x in converters.values()),
                   complete_repeat=True, du_lf_max_abs_pu=max(abs(x["delta_pu"]) for x in injections),
                   peak_terminal_excess_pct=max(x["excess_pct"] for x in injections))
    for code in ("N04","N05"):
        part = [x for x in starts if x["case_id"].startswith(code)]
        summary[code] = dict(matches=sum(x["matches"] for x in part), total=len(part),
                             max_abs_u_pu=max(abs(x["delta_u_pu"]) for x in part),
                             max_abs_angle_deg=max(abs(x["delta_angle_deg"]) for x in part))
    dump(OUT/"initialization.json",summary)
    print(summary)


if __name__=="__main__":
    analyze()
