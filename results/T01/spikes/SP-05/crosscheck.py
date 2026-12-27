"""完整法母线相量、潮流快照和变流器正序跌落分开核对。"""
import cmath
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, dump, table, HEADERS
from neutral import require, network, suite, faults, islands
from records import matches, read

OUT = ROOT/"ft/FT-T01-005/output"


LF = dict(iopt_net=0, iopt_lim=0, iopt_at=0, iopt_asht=0, iopt_pq=0)
FULL = dict(iopt_mde=3, ildfinit=1, iopt_shc="3psc", iopt_allbus=0, Rf=0., Xf=0.,
            iopt_peak_full="C(1)", Ta=.1, Tk=1.)


def values(item, obj, units):
    require(item["event"]=="measurement" and item["obj"]==obj and item["fields"].keys()==units.keys()
            and all(t and t["unit"]==units[k] for k,t in item["fields"].items()), "完整法通道、对象或单位不同")
    return {k:t["value"] for k,t in item["fields"].items()}


def check_complete(data, repeat):
    """从命令、故障母线和源端记录重核完整法；两次运行均不用 IEC 的最大、最小标签。"""
    tests = [case for key,case in suite().items() if key.startswith(("N05-C",) if repeat else ("N04-C","N05-C"))
             and case["sc_minmax"]=="max"]
    expected, observed, operating = [], [], {}
    for case in tests:
        cid = case["case_id"]
        d = network(cid[:3])
        group, = islands(d,case)
        expected.append("independent-lf" if repeat else cid+"-lf")
        expected.extend("|".join((cid,loc,ft,"complete")) for loc,ft in faults(d,case))
        require(all(ft=="3ph" for loc,ft in faults(d,case)), "完整法故障范围变化")
        operating[cid] = (case["network"], group)
    require([x["label"] for x in data if x["event"]=="solve"]==expected, "完整法求解范围或顺序不同")
    require(sum(x["event"]=="complete_results" for x in data)==len(expected)-len(tests)
            and not any(x["event"]=="sc_results" for x in data),"完整法与 IEC 记录混用")
    contexts = [x for x in data if x["event"]=="command_context"]
    context = dict(ildfinit=1,iIgnLoad=0,iIgnShnt=0,iIgnLneCap=0,iIgnTrfMag=0,maxiter=10,curerr=.001)
    context["iiterMethod" if repeat else "iopt_tap"] = 0
    require(len(contexts)==len(tests) and all(r["obj"][0]=="ComShc" and r["fields"].keys()==context.keys()
            and all(matches(r["fields"][k]["value"],v) for k,v in context.items())
            and r["fields"]["curerr"]["unit"]=="p.u." for r in contexts), "完整法命令上下文不符")
    written, buses = {}, {}
    for i,x in enumerate(data):
        if x["event"]=="write":
            written[tuple(x["obj"]), x["key"]] = x["readback"]
        if x["event"]=="lf_bus":
            row = x["row"]
            meter = data[i-1]
            require(meter["event"]=="measurement" and meter["obj"]==["ElmTerm",row["bus"]] and
                    all((meter["fields"][k]["value"],meter["fields"][k]["unit"])==(row[col],unit)
                        for k,col,unit in (("m:u","u_pu","p.u."),("m:phiu","angle_deg","deg"))),
                    "完整法潮流快照与测量不同")
            buses[row["case_id"],row["bus"]] = row
        if x["event"]!="solve":
            continue
        label = x["label"]
        opts = data[i-2]
        require(x["kind"]==("sc" if "|" in label else "lf"), "完整法求解种类不符")
        if x["kind"]=="lf":
            require(opts["current"]==LF and opts["command"][0]=="ComLdf", "完整法单算潮流选项不同")
            continue
        cid, loc, ft, method = label.split("|")
        name, group = operating[cid]
        fault, init = data[i-4:i-2]
        pure = group["converter_only"]
        wanted = dict(FULL,shcobj=["ElmTerm",loc])
        require(fault["event"]=="fault" and fault["label"]==label and fault["fault_id"]==0 and
                fault["path"].startswith("<REDACTED>\\AIPF_"+name+".IntPrj\\") and
                fault["path"].endswith("\\"+loc+".ElmTerm") and fault["reference"]==group["reference"] and
                fault["pure"]==pure and not fault["no_infeed_expected"], "完整法故障对象或参考源不同")
        require(init["event"]=="options" and init["label"]==label+"-initialization" and
                init["command"][0]=="ComLdf" and init["current"]==LF and opts["command"][0]=="ComShc" and
                opts["current"].keys()==wanted.keys() and all(matches(opts["current"][k],v) for k,v in wanted.items())
                and all(written.get((tuple(r["command"]),k))==v for r in (init,opts) for k,v in r["current"].items()),
                "完整法初始化或短路选项不同")
        window = data[i+1]
        require(window["categories"]==({"输出格式占位符不足":1} if loc in ("G11","M11") and cid.endswith("-C01") else {}),
                "完整法原生消息变化")
        currents, phases, prior = data[i+2:i+5]
        current_units = {"m:"+k:"kA" for k in ("Ikss","ip","Ib","Ith")}
        current_units["m:Skss"] = "MVA"
        if not pure:
            current_units.update({"m:R":"Ohm","m:X":"Ohm"})
        fields = values(currents, wanted["shcobj"], current_units)
        phasor = values(phases, wanted["shcobj"], {"m:upref":"p.u.","m:phiupref":"deg","m:urpref":"p.u.","m:uipref":"p.u."})
        lf = buses[cid,loc]
        require(prior["event"]=="prefault" and (prior["label"],prior["bus"],prior["values"])==(label,loc,phasor)
                and (prior["lf_u"],prior["lf_deg"])==(lf["u_pu"],lf["angle_deg"])
                and prior["delta_pu"]==phasor["m:upref"]-lf["u_pu"]
                and prior["delta_deg"]==math.remainder(phasor["m:phiupref"]-lf["angle_deg"],360.)
                and prior["matches"]==(abs(prior["delta_pu"])<=.001 and abs(prior["delta_deg"])<=.05),
                "完整法故障前相量或初始判定不同")
        sources = {}
        for j,n in enumerate(group["synchronous"]+group["converters"],i+5):
            cls = "ElmSym" if n in group["synchronous"] else "ElmGenstat"
            sources[n] = values(data[j],[cls,n],{"m:Ikss:bus1":"kA"})["m:Ikss:bus1"]
        obs, result = data[i+5+len(sources):i+7+len(sources)]
        require(obs["event"]=="sc_observation" and obs["label"]==label and obs["fault"]==fields and
                obs["source_ka"]==sources and not obs["no_infeed"] and obs["sensitivity_usable"] is False and
                result["event"]=="complete_results","完整法故障总量或源端不同")
        row = result["row"]
        values_by_column = dict(ikss_ka="Ikss",ip_ka="ip",ib_ka="Ib",ith_ka="Ith",skss_mva="Skss")
        require((row["case_id"],row["location"],row["fault_type"],row["method"])==(cid,loc,ft,method)
                and row["purpose"]=="运行点短路" and row["minmax"]==row["ik_ka"]==""
                and "PF 无通道：m:Ik" in row["note"] and (prior["matches"] or "不一致" in row["note"])
                and row["confidence"]==("C" if pure or not prior["matches"] else "B")
                and (not pure or "不用于正式结论" in row["note"])
                and all(row[col]==fields["m:"+k] for col,k in values_by_column.items()),
                "完整法结果行、缺项或等级不符")
        observed.append(row)
    return observed


def analyze():
    iec, full, extra = read(5), read(5,"full"), read(5,"injection")
    verified = check_complete(full,False)
    require(check_complete(extra,True)==[r for r in verified if r["case_id"]=="N05-C01"],
            "补测完整法重算与原始结果不同")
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
    snapshot = {r["row"]["bus"]:r["row"] for r in extra if r["event"]=="lf_bus"}
    prefault = {r["label"]:r["values"] for r in extra if r["event"]=="prefault"}
    require([r["fault"] for r in extra if r["event"]=="simultaneous_validity"]==list(buses)
            and [r["label"] for r in extra if r["event"]=="sc_observation"]==
                [r["label"] for r in full if r["event"]=="sc_observation" and r["label"].startswith("N05-")]
            and [(r["fault"],r["bus"]) for r in extra if r["event"]=="bus_probe"]==
                [(f,b) for f in buses for b in buses]
            and [(r["fault"],r["source"]) for r in extra if r["event"]=="converter_lf"]==
                [(f,n) for f in buses for n in converters],
            "完整法补测故障次序不符")
    for i,r in enumerate(extra):
        if r["event"]=="sc_observation":
            first = points[r["label"]]
            cur = r
            fault = r["label"].split("|")[1]
            require(first["fault"]==r["fault"] and first["source_ka"]==r["source_ka"], "跨进程完整法读数变化")
        if r["event"]=="simultaneous_validity":
            require((r["fault"],r["lf"],r["sc"])==(fault,0,1), "补测有效标记不符")
        if r["event"]=="bus_probe":
            meter = values(extra[i-1],["ElmTerm",r["bus"]],{"m:upref":"p.u.","m:phiupref":"deg",
                          "m:urpref":"p.u.","m:uipref":"p.u.","m:u":"p.u.","m:phiu":"deg"})
            require(r["sc"]==meter and r["fault"]==fault and r["lf"]==snapshot[r["bus"]] and (r["bus"]!=fault or
                    all(r["sc"][k]==v for k,v in prefault[cur["label"]].items())),
                    "补测故障与原潮流或故障前相量不符")
        if r["event"]!="converter_probe":
            continue
        context = extra[i+1]
        name = r["obj"][1]
        x = converters[name]
        require(r["obj"][0]=="ElmGenstat" and context["event"]=="converter_lf"
                and context["source"]==name and context["fault"]==fault
                and context["bus"]==x["bus"] and context["same_bus"]==(fault==x["bus"])
                and context["u_pu"]==snapshot[x["bus"]]["u_pu"],"变流器现场记录错位")
        v = {k:a["value"] for k,a in r["fields"].items() if a}
        units = {k:"p.u." for k in ("c:du1ss","c:di1ss","c:du1s","c:di1s","m:du1ss","m:di1ss",
                                    "m:du1ss:bus1","m:di1ss:bus1","imax")}
        units.update({"m:Ikss:bus1":"kA","m:phii:bus1":"deg","sgn":"MVA","Kfactor":"","iShcModel":"","shcDeadband":""})
        require(v.keys()==units.keys() and r["fields"]["m:u:bus1"] is None, "变流器通道可见性变化")
        for key,unit in units.items():
            require(r["fields"][key]["unit"].strip()==unit and type(v[key]) in (int,float) and math.isfinite(v[key]),
                    "通道或单位异常："+key)
        require(v["c:di1ss"]==v["m:di1ss"]==v["m:di1ss:bus1"] and v["c:du1ss"]==v["m:du1ss"]==v["m:du1ss:bus1"]
                and v["Kfactor"]==2. and v["shcDeadband"]==0 and v["iShcModel"]==3
                and v["m:Ikss:bus1"]==cur["source_ka"][name]
                and matches(v["imax"],float(x["k_limit"])) and matches(v["sgn"],float(x["sn_mva"])),
                "电压跌落和电流源口径不符")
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
    table(OUT/"complete.csv", HEADERS["sc_results"], verified)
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
