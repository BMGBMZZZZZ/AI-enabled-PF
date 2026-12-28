"""由现场通道和冻结计划重建主表。比较程序在全部结果、排除记录和选项核实后单独运行。"""
from collections import Counter, defaultdict
from pathlib import Path
import math
import struct
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from evidence import CASES, ROOT, HEADERS, IDS, digest, dump, read_csv, table
import neutral
from neutral import require
from records import logfile, matches, origin_file, read, same, unique, write

OUT = ROOT/"ft/FT-T01-007/output"
PF = ROOT/"pf-results"
CMP = ROOT/"compare"
SOURCES = [(4,""),(5,""),(7,""),(7,"radial"),(7,"station"),(7,"big"),(7,"island-checked"),(7,"motor")]
KEYS = {"lf_bus":"case_id bus","lf_branch":"case_id element",
        "sc_results":"case_id location fault_type method minmax"}
TITLES = dict(lf_bus="潮流母线",lf_branch="潮流支路",sc_results="短路")
VARIABLES = dict(ikss_ka="Ikss",ip_ka="ip",ib_ka="Ib",ik_ka="Ik",ith_ka="Ith",skss_mva="Skss")
ENDS = {"line":("bus1","bus2"),"transformer":("bushv","buslv"),"transformer3w":("bushv","busmv","buslv")}
CLASSES = {"line":"ElmLne","transformer":"ElmTr2","transformer3w":"ElmTr3"}
FT = {"3ph":("3psc",0),"1ph_g":("spgf",1),"2ph":("2psc",2)}
LF = dict(iopt_net=0,iopt_lim=0,iopt_at=0,iopt_asht=0,iopt_pq=0)
IEC = dict(iopt_mde=1,iec_pub=2016,iopt_allbus=0,iopt_mot=0,iMotor4Min=0,iopt_cdef=0,i_lvtol=10,
           iopt_tdef=0,Rf=0.,Xf=0.,iopt_peak="C(1)",Ta=.1,Tk=1.)


def inputs():
    neutral.inputs()
    suite = neutral.suite()
    tests = {cid:x for cid,x in suite.items() if x["expect"].startswith("ok")
             or x["expect"]=="reject:E_GATE_MISSING_CONVERTER_DATA"}
    require(len(tests)==34 and sum(x["expect"].startswith("ok") for x in tests.values())==33,
            "核心工况范围不同")
    return tests


def breakdown(data,case):
    groups = neutral.islands(data,case)
    alive = {n for g in groups if g["reference"] for n in g["buses"]}
    off,_ = neutral.state(data,case)
    branches = {}
    for section,keys in neutral.ENDPOINTS.items():
        for item in data[section]:
            terminals = [item[k] for k in keys]
            if item["name"] not in off and set(terminals)<=alive:
                branches[item["name"]] = ({"lines":"line","trafos":"transformer","trafos3w":"transformer3w"}[section],
                                          terminals)
    return groups, alive, branches


def collect(rows,tests):
    """按每次命令与原始测量绑定，保留母线表、支路表、故障表的输出来源。"""
    batches = defaultdict(list)
    cmd, active, fault = {},None,None
    for i,r in enumerate(rows):
        e = r["event"]
        if e in ("context","inventory"):
            cmd,active,fault = {},None,None
        if e=="write" and r["obj"][0] in ("ComLdf","ComShc"):
            cmd[r["obj"][0],r["key"]] = r
        if e=="fault":
            fault = r
        if e=="solve":
            opt = rows[i-2]
            label = r["label"]
            lf = r["kind"]=="lf"
            cid = label.removesuffix("-lf") if lf else label.split("|")[0]
            case = tests[cid]
            wanted = LF
            keys = ()
            if not lf:
                loc,ft = label.split("|")[1:3]
                keys = loc, ft
                token, ident = FT[ft]
                require(fault and fault["label"]==label and same(fault["fault_id"],ident) and
                         fault["path"].endswith("\\"+loc+".ElmTerm") and
                         f"AIPF_{case['network']}.IntPrj\\" in fault["path"],"故障对象或类型不同："+label)
                wanted = dict(IEC,iopt_cur=int(case["sc_minmax"]=="min"),iopt_shc=token,shcobj=["ElmTerm",loc])
                fault = None
            current = opt["current"]
            require(set(current)==set(wanted),"选项缺失或有多余项："+label)
            command = "ComLdf" if lf else "ComShc"
            require(opt["command"][0]==command and r["kind"] in ("lf","sc"),"计算命令类型不同："+label)
            settings = {}
            for k,v in wanted.items():
                w = cmd.get((command,k))
                require(w and w["obj"]==opt["command"] and same(w["readback"],current[k]) and matches(current[k],v),
                        "选项变化："+label+"."+k)
                src = "default" if k=="Ta" else "project" if k in ("i_lvtol","iopt_cdef","iopt_tdef") else "explicit"
                settings[k] = dict(pf_attribute=k,requested=v,source=src,written=w["requested"],
                                   readback=current[k],write_ref=w["ref"])
            active = dict(keys=keys,solve=r,options=settings,window=rows[i+1],measure={},events=defaultdict(list))
            batches[cid].append(active)
        elif e=="measurement":
            require(active is not None,"无对应求解的测量")
            for k,item in r["fields"].items():
                if not item:
                    continue
                key = (*r["obj"],k)
                require(key not in active["measure"],"重复取值："+r["ref"])
                active["measure"][key] = (item,r["ref"])
        elif e in (*KEYS,"dead_bus","dead_branch","island","impedance","sc_observation","rejected","sources_lf","partition"):
            require(active is not None,"无对应求解的结果："+r["ref"])
            active["events"][e].append(r)
    return batches


def value(point,cls,name,key,unit):
    require((cls,name,key) in point["measure"],"未检出必需通道："+name+"."+key)
    item,ref = point["measure"][cls,name,key]
    require(item["unit"].strip()==unit and math.isfinite(item["value"]),"量纲或读数异常："+ref)
    return item["value"]


def single(value):
    return struct.unpack("<f",struct.pack("<f",value))[0]


def base_voltages(data):
    """按本批 uknom 的单精度存储重建线电压基准。"""
    return {b["name"]:single(b["un_kv"]) for b in data["buses"]}


def loadflow(cid,data,point,groups,alive,branches,extra):
    require(point["keys"]==() and point["solve"]["label"]==cid+"-lf","潮流标识不符")
    events = point["events"]
    buses = unique(events["lf_bus"],"ref")
    un = base_voltages(data)
    actual = {r["row"]["bus"] for r in buses.values()}
    require(len(buses)==len(actual) and actual==alive and
            {r["bus"] for r in events["dead_bus"]}==set(un)-alive,"母线拓扑："+cid)
    parts = defaultdict(list)
    results = []
    part = extra if cid in IDS else events
    observations = unique(part["island"],"case_id bus")
    for item in buses.values():
        row = dict(item["row"])
        name = row["bus"]
        u = value(point,"ElmTerm",name,"m:u","p.u.")
        a = value(point,"ElmTerm",name,"m:phiu","deg")
        base = un[name]
        require(row["case_id"]==cid and same([row[k] for k in ("un_kv","u_pu","angle_deg","u_kv")],
                [base,u,a,u*base]) and u>0,"母线测量复算："+item["ref"])
        obs = observations[cid,name]
        require(obs["key"]=="b:ipat" and same(obs["energized"],1)
                and type(obs["value"]) is int and obs["value"]>0,"岛号来源错误")
        if cid in IDS:
            addon, = [r for r in extra["lf_bus"] if r["row"]["case_id"]==cid and r["row"]["bus"]==name]
            require(same(row,dict(addon["row"],island="")),"补测改变原始潮流数据")
            row["island"] = addon["row"]["island"]
        require(same(row["island"],obs["value"]),"岛号与测量不同："+cid)
        parts[row["island"]].append(name)
        results.append(("lf_bus",row,item["ref"],obs["ref"]))
    require(sorted(sorted(v) for v in parts.values())==sorted(g["buses"] for g in groups if g["reference"]),
            "独立连通分量与实测不一致："+cid)
    rows = events["lf_branch"]
    require(len(rows)==len(branches) and {r["row"]["element"] for r in rows}==set(branches),"支路拓扑："+cid)
    all_branches = {x["name"] for s in neutral.ENDPOINTS for x in data[s]}
    require({r["element"] for r in events["dead_branch"]}==all_branches-set(branches),"停运行不同："+cid)
    for item in rows:
        row = item["row"]
        n = row["element"]
        cls,terminals = branches[n]
        ports = ENDS[cls]
        require(row["case_id"]==cid and row["class"]==cls and item["pf_class"]==CLASSES[cls]
                and (item.get("ports")==list(ports) if "ports" in item else cid in IDS)
                and (len(ports)==3 or row["third_bus"]==row["p_third_mw"]==row["q_third_mvar"]==""),
                "支路类型或端口不符")
        current, power = [],[]
        for bus,port,side in zip(terminals,ports,("from","to","third")):
            v = [value(point,CLASSES[cls],n,f"m:{k}:{port}",unit) for k,unit in
                 (("P","MW"),("Q","Mvar"),("I","kA"))]
            require(same([row[side+"_bus"],row["p_"+side+"_mw"],row["q_"+side+"_mvar"]],[bus,*v[:2]]),
                    "端口测量不符："+item["ref"])
            power.append(v[0])
            current.append(v[2])
        require(same(value(point,CLASSES[cls],n,"c:Ploss","MW"),sum(power)),
                "有功损耗通道与各端功率和不符："+item["ref"])
        require(same(row["i_ka"],max(current) if cls=="line" else current[0]) and same(row["loss_mw"],sum(power))
                and same(row["loading_pct"],value(point,CLASSES[cls],n,"c:loading","%")),"支路复算："+item["ref"])
        results.append(("lf_branch",row,item["ref"],""))
    return results


def current(cid,case,point,groups):
    loc,ft = point["keys"]
    row, = point["events"]["sc_results"]
    v = dict(row["row"])
    require((v["case_id"],v["location"],v["fault_type"],v["method"],v["minmax"])==
            (cid,loc,ft,case["sc_method"],case["sc_minmax"]),"故障键不符")
    phases = {}
    suffix = ""
    if ft!="3ph":
        phases = {p:value(point,"ElmTerm",loc,"m:Ikss:"+p,"kA") for p in "ABC"}
        suffix = ":"+max(phases,key=phases.get)
        require(sum(vv>0 for vv in phases.values())=={"1ph_g":1,"2ph":2}[ft],"故障相别不符")
    for out,k in VARIABLES.items():
        key = "m:"+k+suffix
        # 本批 IEC 主表的六个原始通道都已取得。完整法或端口补测的缺项不在这里处理。
        actual = value(point,"ElmTerm",loc,key,"MVA" if k=="Skss" else "kA")
        require(same(v[out],actual) and actual>=0,"故障量不符："+row["ref"])
    group, = [g for g in groups if loc in g["buses"]]
    require(v["confidence"]==("C" if group["converter_only"] else "B")
            and v["confidence"] in case["expect_grade"].split("或")
            and (not group["converter_only"] or "不用于正式结论" in v["note"])
            and v["purpose"]==("保护灵敏度" if v["minmax"]=="min" else "设备选型"),"故障等级或用途不符")
    if case["expect"]=="ok_no_infeed":
        observation, = point["events"]["sc_observation"]
        require(observation["no_infeed"] is True and observation["sensitivity_usable"] is False and
                "禁止用于灵敏度" in v["note"] and v["ikss_ka"]<1e-6 and
                set(observation["source_ka"])==set(group["converters"]) and
                all(x==value(point,"ElmGenstat",name,"m:Ikss:bus1","kA")==0
                    for name,x in observation["source_ka"].items()),"无馈入未闭合")
    else:
        require(v["ikss_ka"]>0,"故障幅值异常")
    if cid=="N01-C02" and loc=="LV1":
        v["note"] += "；负责人确认保留低压 +10% 标准模式结果（1.10/0.90），见 questions.md"
    return ("sc_results",v,row["ref"],""),phases


def analyze():
    tests = inputs()
    registry = {}
    for n,stage in SOURCES:
        batch = collect(read(n,stage),tests)
        require(not set(registry)&set(batch),"主工况重复："+stage)
        registry.update(batch)
    require(set(registry)==set(tests),"主工况不完整")
    supplement = read(7,"partition")
    extra = {k:[r for r in supplement if r["event"]==k] for k in ("lf_bus","island","prior_lf")}
    require(len(extra["prior_lf"])==6 and all(r["same"] for r in extra["prior_lf"]) and
            not any(r["event"]=="solve" and r["kind"]=="sc" for r in supplement),"分岛补测异常")
    tables = {k:[] for k in KEYS}
    trace,coverage,missing,phases,limits,pairs = [],[],[],[],[],[]
    count = Counter()
    maxima,options = {},{"loadflow":{},"shortcircuit":{}}
    for cid,case in tests.items():
        data = neutral.network(case["network"].split("_")[0])
        groups,alive,branches = breakdown(data,case)
        plan = neutral.faults(data,case)
        fail = case["expect"].startswith("reject:")
        lf,*sc = registry[cid]
        require([x["keys"] for x in sc]==([] if fail else plan),"求解次序或组合异常："+cid)
        results = loadflow(cid,data,lf,groups,alive,branches,extra)
        if fail:
            rejected, = lf["events"]["rejected"]
            require(rejected["case_id"]==cid and "reject:"+rejected["reason"]==case["expect"] and same(rejected["short_calls"],0)
                    and rejected["keys"]==[list(k) for k in plan] and any(g["missing_limit"] for g in groups),
                    "缺参拒绝无依据")
        require(sum(len(p["events"]["rejected"]) for p in registry[cid]) == int(fail), "拒绝事件数量不符："+cid)
        for point in registry[cid]:
            kind = "shortcircuit" if point["keys"] else "loadflow"
            label = point["solve"]["label"]
            options[kind][label] = dict(solve_ref=point["solve"]["ref"],options=point["options"],
                                        warning_categories=point["window"]["categories"])
        for point in sc:
            result,abc = current(cid,case,point,groups)
            results.append(result)
            _,v,ref,_ = result
            count[v["fault_type"]] += 1
            if abc:
                phases.append(dict(case_id=cid,location=v["location"],fault_type=v["fault_type"],
                                   **{k+"_ka":a for k,a in abc.items()},selected=max(abc,key=abc.get),
                                   ikss_ka=v["ikss_ka"],result_ref=ref))
            key = tuple(case[k] for k in ("network","switch_overrides","load_scale","gen_scale",
                                         "reference_source","outage"))+point["keys"]
            if v["minmax"]=="max":
                require(key not in maxima,"重复的同点最大值")
                maxima[key] = v
            else:
                high = maxima[key]
                require(v["ikss_ka"]<=high["ikss_ka"],"最小大于最大")
                pairs.append(dict(max_case=high["case_id"],min_case=cid,location=v["location"],fault_type=v["fault_type"],
                                  max_ka=high["ikss_ka"],min_ka=v["ikss_ka"],ordered=True))
        for e,kind,k in (("dead_bus","lf_bus","bus"),("dead_branch","lf_branch","element")):
            for r in lf["events"][e]:
                missing.append(dict(case_id=cid,kind=TITLES[kind],key=cid+"|"+r[k],reason=e,
                                    outserv=r.get("outserv",""),ref=r["ref"]))
        for kind,row,ref,part in results:
            tables[kind].append(row)
            key = "|".join(row[k] for k in KEYS[kind].split())
            trace.append(dict(kind=TITLES[kind],key=key,output_line=len(tables[kind])+1,result_ref=ref,island_ref=part))
            if kind=="lf_bus" and not (.95<=row["u_pu"]<=1.05):
                limits.append(dict(case_id=cid,object=row["bus"],value=row["u_pu"],unit="p.u.",
                                   limit=.95 if row["u_pu"]<.95 else 1.05,ref=ref))
            if kind=="lf_branch" and row["loading_pct"]>100:
                limits.append(dict(case_id=cid,object=row["element"],value=row["loading_pct"],unit="%",limit=100,ref=ref))
        coverage.append(dict(case_id=cid,network=data["id"],scope="negative" if fail else "normal",expect=case["expect"],
                             valid_lf=1,live_buses=len(alive),branches=len(branches),islands=sum(bool(g["reference"]) for g in groups),
                             sc_planned=len(plan),sc_valid=len(sc),sc_failed=0,sc_rejected=len(plan) if fail else 0,
                             sc_unevaluated=0,lf_ref=lf["solve"]["ref"],last_ref=results[-1][2]))
    require(count=={"3ph":190,"1ph_g":40,"2ph":8} and len(pairs)==31,"故障统计不符")
    for kind,rows in tables.items():
        keys = KEYS[kind]
        actual = unique(rows,keys)
        expected = unique(read_csv(CASES/f"expected/{kind}.csv"),keys)
        absence = {tuple(x["key"].split("|")) for x in missing if x["kind"]==TITLES[kind]}
        require(set(actual)==set(expected)-absence,"与参考表的键差异超出已说明范围："+kind)
        table(PF/f"{kind}.csv",HEADERS[kind],rows)
    for name,rows in (("coverage",coverage),("provenance",trace),("excluded",missing),("phases",phases),
                      ("operating-screen",limits),("minmax",pairs)):
        write(OUT/(name+".csv"),rows)
    dump(PF/"options.json",options)
    report = dict(sources=[origin_file(n,s) for n,s in [*SOURCES,(7,"partition")]],
                  core_sha256_lf=digest(CASES/"suites/core.csv"),normal=sum(x["scope"]=="normal" for x in coverage),
                  negative=[x["case_id"] for x in coverage if x["scope"]=="negative"],
                  lf_valid=len(coverage),sc_planned=sum(x["sc_planned"] for x in coverage if x["scope"]=="normal"),
                  sc_valid=sum(count.values()),sc_failed=0,sc_unevaluated=0,fault_types=count,minmax_pairs=len(pairs),
                  confidence=Counter(r["confidence"] for r in tables["sc_results"]),excluded=len(missing),
                  totals={k:len(v) for k,v in tables.items()},operating_screen=Counter(x["unit"] for x in limits),
                  normal_rows={k:sum(tests[r["case_id"]]["expect"].startswith("ok") for r in v) for k,v in tables.items()})
    dump(OUT/"coverage.json",report)
    return report


def compare():
    program = CASES/"tools/compare.py"
    out = subprocess.run([sys.executable,"-I","-B","-X","utf8",str(program),str(CASES/"expected"),str(PF),str(CMP)],
                         check=True,capture_output=True,encoding="utf8")
    require(not out.stderr,"比较程序诊断："+out.stderr)
    dump(CMP/"execution.json",dict(script="cases/tools/compare.py",sha256_lf=digest(program),
         command="python -I -B -X utf8 cases/tools/compare.py cases/expected results/T01/pf-results results/T01/compare",
         return_code=out.returncode,stdout=out.stdout,stderr=out.stderr))
    print(out.stdout.strip())


if __name__=="__main__":
    print({k:v for k,v in analyze().items() if k!="sources"})
    compare()
