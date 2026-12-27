"""从各元件端口复算 N06 调节观察。限次失败只查诊断和恢复，不纳入正常样本。"""
from collections import defaultdict
from pathlib import Path
import math
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, dump
from neutral import inputs, islands, network, require, suite
from records import logfile, matches, raw, read, unique, write

OUT = ROOT/"ft/FT-T01-011/output"
ERRORS = ("errlf","allowedBusErrMv","allowedBusErrLv","erreq")


def select(rows,event,**keys):
    return [r for r in rows if r["event"]==event and all(r[k]==v for k,v in keys.items())]


def negative(rows):
    failed, = select(rows,"solve",label="one-iteration")
    require(failed["before"]==0 and not failed["accepted"] and failed["observation"]
            and (failed["rc"],failed["valid"])==(1,0),"限次未被拒绝或返回状态变化")
    window, = select(rows,"window",label=failed["label"])
    job, = select(rows,"exit")
    require(rows[-1]["event"]=="halt" and job["exit_code"]==1 and not job["timeout"]
            and not window["zero_substitution"] and not window["risks"]
            and window["warnings"]==1 and window["errors"]==2
            and window["categories"]=={"未收敛":2,"短路":1},"限次原生诊断异常")
    require([x["level"] for x in job["workspace_log"]["warnings"]]==["WARN","ERROR","ERROR"]
            and all(x["calls"]==[[1950,"Execute"]] for x in job["workspace_log"]["warnings"]),
            "限次日志归属异常")
    tail = rows[failed["line"]:]
    require(not any(x["event"] in ("measurement","observation","tap_results","lf_bus","lf_branch","sources_lf",
                                    "solve","island") for x in tail),"失败后仍读取了结果")
    limit, = select(rows,"limit_trial")
    before, = select(rows,"verified_baseline")
    command, = select(rows,"options",label="one-iteration")
    saved, = [r for r in select(rows,"saved") if "itrlx" in r["values"]]
    restored, = [r for r in select(tail,"options",label="restored") if "itrlx" in r["current"]]
    a,b = select(rows,"write",key="itrlx")
    require(saved["obj"]==a["obj"]==command["command"]==b["obj"]==restored["command"]
            and a["obj"][0]=="ComLdf" and saved["values"]==restored["current"]=={"itrlx":25}
            and command["current"]==dict(before["options"],itrlx=1) and not command["differences"]
            and limit["itrlx"]==1 and not limit["read_electrical_results"]
            and saved["line"]<a["line"]<limit["line"]<command["line"]<failed["line"]<window["line"]<b["line"]<restored["line"]
            and rows[failed["line"]-2]["label"]=="one-iteration-before" and window["line"]==failed["line"]+1,
            "限次试验的选项或顺序不符")
    original, = select(rows,"original_mode")
    mode, = select(tail,"mode",reason="restore")
    initial, = [r for r in select(rows,"saved") if "iopt_net" in r["values"]]
    first,last = select(tail,"restore")
    opts = rows[last["line"]-2]
    isolated, = select(tail,"quarantine")
    idle, = select(tail,"deactivated")
    require([a["readback"],b["readback"]]==[1,25] and
            all(x["matches"] and x["requested"]==x["readback"] for x in select(rows,"write")) and
            first["verified"] and last["verified"] and first["line"]==restored["line"]+1
            and first["obj"]==last["obj"]==initial["obj"]==opts["command"]==command["command"]
            and opts["event"]=="options" and opts["label"]=="restored" and opts["current"]==initial["values"]
            and not opts["differences"] and not restored["differences"] and idle["idle"] and idle["rc"]==0
            and idle["quarantine"] and idle["project"]==isolated["name"]=="AIPF_N06_CN35"
            and original["mode"]==mode["requested"]==mode["readback"]
            and last["line"]<isolated["line"]<idle["line"]<mode["line"],
            "失败后恢复不完整")
    return dict(solve=failed["ref"],rc=failed["rc"],valid=failed["valid"],accepted=False,
                warnings=window["warnings"],errors=window["errors"],read_after_failure=False,
                restored_limit=25,worker_exit=job["exit_code"],final_event=rows[-1]["event"])


def check_settings(d,first,limit,tight,base):
    """核验试验前设备、开关量、逐项写入、实际求解所用读数与复原后的引用。"""
    opts = dict(iopt_net=0,iopt_lim=0,iopt_at=0,iopt_asht=0,iopt_pq=0,itrlx=25,ictrlx=20,
                iopt_noinit=0,errlf=1.,allowedBusErrMv=1.,allowedBusErrLv=.01,erreq=.1)
    tap = dict(ntrcn=0,nntap=d["trafos"][0]["tap_pos"],i_cont=0,t2ldc=0,imldc="V",i_rem=0,
               uset_mode=0,usetp=1.,usp_low=.99,usp_up=1.01)
    for k,wanted in (("options",opts),("tap",tap)):
        require(base[k].keys()==wanted.keys() and all(matches(base[k][key],v) for key,v in wanted.items()),
                "调节观察基线不符："+k)
    require(base["no_load_type"],"基线负荷已有类型")
    for rows,labels in ((first,["baseline","tap","tap-restored","load-u2","load-u2-restored"]),
                        (limit,["limit-baseline","one-iteration"]),(tight,["tight-baseline","tight","tight-restored"])):
        require([x["label"] for x in select(rows,"solve")]==labels and
                all(x["kind"]=="lf" for x in select(rows,"solve")), "调节试验次序不同")
        latest = {}
        for x in rows:
            if x["event"]=="write" and x["obj"][0]=="ComLdf":
                latest[x["key"]] = x["readback"]
            if x["event"]=="options" and x["label"] in labels:
                require(x["command"][0]=="ComLdf" and x["current"].keys()==opts.keys()
                        and all(x["current"][k]==v for k,v in latest.items()),"调节选项与写后值不同")
    for rows in (first,tight):
        for event,k in (("ldf_fields","options"),("tap_fields","tap")):
            r, = select(rows,event)
            require(all(r["fields"][key]["value"]==v for key,v in base[k].items()), "重开时命令或分接位置不同")
        cap, = select(rows,"cap_fields")
        shunt, = d["shunts"]
        require(cap["obj"]==["ElmShnt",shunt["name"]] and all(matches(cap["fields"][k]["value"],v)
                for k,v in dict(shtype=2,ushnm=float(shunt["un_kv"]),qcapn=shunt["q_mvar_rated"],ncapx=1,ncapa=1).items())
                and cap["fields"]["qcapn"]["unit"]=="Mvar" and cap["fields"]["ushnm"]["unit"]=="kV",
                "电容器铭牌、量纲或投运状态不同")
        for x in d["loads"]:
            load, = select(rows,"load_fields",obj=["ElmLod",x["name"]])
            require(all(matches(load["fields"][k]["value"],v) for k,v in
                        dict(plini=float(x["p_mw"]),qlini=float(x["q_mvar"]),scale0=1.,typ_id=None).items()),
                    "负荷基线不同")
    typ = ["TypLod","AIPF_SP11_U2"]
    exp = dict(aP=0.,bP=0.,aQ=0.,bQ=0.,kpu=2.,kqu=2.)
    assignments = select(first,"write",obj=typ)
    actual, = select(first,"options",label="u2-type")
    require(actual["command"]==typ and actual["current"]==exp and [r["key"] for r in assignments]==list(exp)
            and all(r["readback"]==exp[r["key"]] and r["line"]<actual["line"] for r in assignments),
            "负荷类型或电压指数不符")
    removed, = select(first,"removed_type")
    trial, = select(first,"observation",label="load-u2")
    require(removed["name"]==typ[1] and removed["rc"]==0 and removed["absent"],"试验类型未移除")
    for x in d["loads"]:
        name = x["name"]
        obj = ["ElmLod",name]
        a,b = select(first,"write",obj=obj)
        option, = select(first,"options",label="u2-"+name)
        restored, = select(first,"options",label="restored",command=obj)
        initial, = select(first,"load_fields",obj=obj)
        require(actual["line"]<a["line"]<option["line"]<trial["line"]<b["line"]<restored["line"]<removed["line"]
                and a["key"]==b["key"]=="typ_id" and a["readback"]==typ and b["readback"] is None
                and option["command"]==obj and restored["current"]=={"typ_id":None}
                and option["current"]=={k:(typ if k=="typ_id" else v["value"]) for k,v in initial["fields"].items()},
                "负荷类型引用或清理不同")
        for rows in (first,limit,tight):
            require(all(r["powers"][name]["p0_mw"]==initial["fields"]["plini"]["value"]
                        and r["powers"][name]["q0_mvar"]==initial["fields"]["qlini"]["value"]
                        for r in select(rows,"observation")), "观察所用负荷额定值变化")
    for k in ERRORS:
        a,b = select(tight,"write",key=k)
        require(a["requested"]==base["options"][k]/100 and b["readback"]==base["options"][k]
                and a["unit"]==b["unit"]==("%" if k=="erreq" else "kVA"), "判据收紧倍数或单位不同")


def snapshot(rows,solve,d):
    label = solve["label"]
    opts = rows[solve["line"]-3]
    require(solve["rc"]==0 and solve["valid"]==1 and solve["before"]==0 and solve["accepted"] and
            opts["event"]=="options" and opts["label"]==label and not opts["differences"],"观察求解异常")
    obs, = select(rows,"observation",label=label)
    block = rows[solve["line"]:obs["line"]]
    require(not select(block,"solve"),"测量跨越下一次求解")
    measured = {}
    classes = {"buses":"ElmTerm","lines":"ElmLne","trafos":"ElmTr2","ext_grids":"ElmXnet",
               "loads":"ElmLod","shunts":"ElmShnt"}
    devices = {obj["name"]:cls for section,cls in classes.items() for obj in d[section]}
    units = {"m:u":"p.u.","m:phiu":"deg","m:P":"MW","m:Q":"Mvar","m:I":"kA","c:loading":"%","c:Ploss":"MW"}
    require([x["obj"] for x in select(block,"measurement")]==[[cls,n] for n,cls in devices.items()],
            "观察对象、类别或顺序不符")
    for x in select(block,"measurement"):
        for k,t in x["fields"].items():
            key = x["obj"][1],k
            require(t and key not in measured and type(t["value"]) in (float,int) and math.isfinite(t["value"])
                    and t["unit"].strip()==units.get(":".join(k.split(":")[:2])),"重复、非有限或量纲错误的通道")
            measured[key] = t
    require(len(measured)==53,"观察通道数不同")
    def value(name,key,unit):
        channel = measured[name,key]
        require(channel["unit"].strip()==unit,"单位不符："+name+"."+key)
        return channel["value"]
    volt = {b["name"]:value(b["name"],"m:u","p.u.") for b in d["buses"]}
    require(volt==obs["u_pu"],"电压回读变化")
    # 使用原始端口有功和无功，统一正方向为从母线注入元件。
    residual = defaultdict(complex)
    ports = dict(lines={"frm":"bus1","to":"bus2"},trafos={"hv":"bushv","lv":"buslv"},
                 loads={"bus":"bus1"},shunts={"bus":"bus1"},ext_grids={"bus":"bus1"})
    for section,ends in ports.items():
        for x in d[section]:
            for field,port in ends.items():
                name,bus = x["name"],x[field]
                p = complex(value(name,"m:P:"+port,"MW"),value(name,"m:Q:"+port,"Mvar"))
                residual[bus] += (-p if section=="ext_grids" else p)
                if section in ("loads","shunts"):
                    a = obs["powers"][name]
                    require((a["p_mw"],a["q_mvar"],a["bus"],a["u_pu"])==(p.real,p.imag,bus,volt[bus]),
                            "负荷或补偿测量不同")
    require(set(residual)==set(volt) and all(math.isclose(abs(s)*1000,obs["imbalance_kva"][k],abs_tol=1e-10)
                                         for k,s in residual.items()),"母线端功率复算不符")
    taps, = select(block,"tap_results")
    require(taps["obj"]==["ElmTr2","T1"] and {k:v["value"] for k,v in taps["fields"].items() if v}==obs["taps"]
            and obs["taps"]["nntap"]==d["trafos"][0]["tap_pos"] and
            obs["taps"]["c:nntap"]==obs["taps"]["m:nntap"],"结果档位矛盾")
    counts = [n for x in solve["iterations"] if not x["convergence"] for n in x["numbers"]]
    row = dict(label=label,b10_pu=volt["B10"],stored_tap=obs["taps"]["nntap"],actual_tap=obs["taps"]["c:nntap"],
               cap_mvar=obs["powers"]["CAP1"]["q_mvar"],iteration_labels=";".join(counts),
               max_imbalance_kva=max(abs(x) for x in residual.values())*1000,
               channels=len(measured),solve_ref=solve["ref"],observation_ref=obs["ref"])
    return dict(row=row,obs=obs,options=opts["current"],measured=measured,
                balances=[dict(label=label,bus=k,p_kw=1000*s.real,q_kvar=1000*s.imag,
                               imbalance_kva=1000*abs(s)) for k,s in sorted(residual.items())])


def run():
    inputs()
    d = network("N06")
    first,limit,tight = read(11),raw(logfile(11,"limit")),read(11,"tight")
    failed = negative(limit)
    base = select(first,"verified_baseline")[0]
    check_settings(d,first,limit,tight,base)
    for rows in (first,limit,tight):
        require(all(r[k]==base[k] for r in select(rows,"verified_baseline") for k in ("options","tap","no_load_type")),
                "重开或恢复后命令及设备变化")
    fields = read(11,"fields")
    start = select(first,"state")[0]
    for rows in (fields,first,limit,tight):
        states = select(rows,"state")
        top, = select(rows,"topology")
        end, = select(rows,"restored_state")
        require([x["label"] for x in states]==["N06-C01-"+k for k in ("initial","applied","restored")]
                and all(x["values"]==start["values"] and x["scenario"] is None and x["network"]==d["id"] for x in states)
                and states[1]["line"]<top["line"]<select(rows,"solve")[0]["line"]
                and select(rows,"solve")[-1]["line"]<states[2]["line"]<end["line"]
                and end["verified"] and not end["changed"] and not end["differences"] and not top["differences"]
                and end["case_id"]==top["case_id"]=="N06-C01" and top["groups"]==islands(d,suite()["N06-C01"]),
                "调节试验拓扑或运行状态未复原")
    require(select(tight,"verified_baseline")[0]["line"]<select(tight,"write")[0]["line"],
            "重开基线检查晚于首次写入")
    samples = {}
    for rows in (first,limit,tight):
        for solve in select(rows,"solve"):
            if solve["accepted"]:
                require(solve["label"] not in samples,"观察标签重复")
                samples[solve["label"]] = snapshot(rows,solve,d)
    baseline = samples["baseline"]
    equal = []
    for label,x in samples.items():
        changes = {k:v for k,v in x["options"].items() if v!=base["options"][k]}
        expected = {"tap":{"iopt_at":1},"load-u2":{"iopt_pq":1},
                    "tight":{k:base["options"][k]/100 for k in ERRORS}}.get(label,{})
        require(set(changes)==set(expected) and all(matches(changes[k],v) for k,v in expected.items()),
                "选项并非单项试验："+label)
        if not expected:
            same = x["measured"]==baseline["measured"] and x["obs"]["taps"]==baseline["obs"]["taps"]
            require(same,"未复原："+label)
            equal.append(dict(label=label,channels=len(x["measured"]),exact=same,ref=x["obs"]["ref"]))
    probe, = select(fields,"solve",label="baseline-probe")
    initial = snapshot(fields,probe,d)
    require(initial["measured"]==baseline["measured"] and initial["obs"]["taps"]==baseline["obs"]["taps"]
            and initial["options"]==baseline["options"],"调节前探针与正式基线不同")
    require(len(equal)==6 and [x["experiment"] for r in (first,tight) for x in select(r,"baseline_equal",equal=True)]
            ==["tap","load-u2","tight"] and all(not x["differences"] for r in (first,tight)
                                                for x in select(r,"baseline_equal")), "恢复次数或差异记录不正确")
    target, = select(first,"tap_target")
    u0 = baseline["row"]["b10_pu"]
    u = samples["tap"]["row"]["b10_pu"]
    require(target["target_pu"]==u0-.02 and target["u0_pu"]==u0 and target["bus"]=="B10"
            and target["terminal"]==["ElmTerm","B10"],"调压对象或目标不同")
    upper, = select(first,"options",label="automatic-tap")
    control = upper["current"]
    tap = base["tap"]
    shift = target["target_pu"]
    changes = dict(usp_up=shift+(tap["usp_up"]-tap["usetp"]),usetp=shift,
                   usp_low=shift+(tap["usp_low"]-tap["usetp"]),t2ldc=1,ntrcn=1)
    edits = select(first,"write",obj=["ElmTr2","T1"])
    require(upper["command"]==["ElmTr2","T1"] and target["settings"]==changes
            and [r["key"] for r in edits]==[*changes,*reversed(changes)]
            and all(r["requested"]==changes[r["key"]] and r["readback"]==control[r["key"]]
                    and r["line"]<upper["line"] for r in edits[:len(changes)])
            and all(r["readback"]==tap[r["key"]] and r["line"]>samples["tap"]["obs"]["line"] for r in edits[len(changes):])
            and all(matches(control[k],v) for k,v in {**tap,**changes}.items()), "调压设定、带宽或恢复不符")
    adjustment = dict(target_pu=target["target_pu"],readback_pu=control["usetp"],lower_pu=control["usp_low"],
                      upper_pu=control["usp_up"],before_pu=u0,after_pu=u,
                      changed=baseline["row"]["actual_tap"]!=samples["tap"]["row"]["actual_tap"],
                      closer=abs(u-target["target_pu"])<abs(u0-target["target_pu"]),
                      in_band=control["usp_low"]<=u<=control["usp_up"])
    ratio = []
    for x in d["loads"]:
        name = x["name"]
        pre = baseline["obs"]["powers"][name]
        a = samples["load-u2"]["obs"]["powers"][name]
        for key,base_key in (("p_mw","p0_mw"),("q_mvar","q0_mvar")):
            expected = pre[base_key]*a["u_pu"]**2
            ratio.append(dict(device=name,quantity=key,u_pu=a["u_pu"],constant=pre[key],nominal=pre[base_key],
                              observed=a[key],predicted=expected,delta=a[key]-expected))
    require(select(first,"removed_type",rc=0,absent=True),"试验类型未移除")
    cap, = d["shunts"]
    un, = [b["un_kv"] for b in d["buses"] if b["name"]==cap["bus"]]
    q = baseline["row"]["cap_mvar"]
    value = cap["q_mvar_rated"]*(un*u0/cap["un_kv"])**2
    cap_test = dict(terminal_kv=un*u0,predicted_mvar=value,observed_mvar=q,
                    magnitude_deviation_pct=100*(abs(q)/value-1),within=abs(abs(q)/value-1)<=.005)
    result = dict(tap=adjustment,loads_max_abs_error=max(abs(x["delta"]) for x in ratio),capacitor=cap_test,
                  limit=failed,tight=dict(before=base["options"],after=samples["tight"]["options"],
                  residual_reduction=baseline["row"]["max_imbalance_kva"]/samples["tight"]["row"]["max_imbalance_kva"]),
                  restored_exact=all(x["exact"] for x in equal))
    write(OUT/"loads.csv",ratio)
    write(OUT/"observations.csv",[x["row"] for x in samples.values()])
    write(OUT/"imbalance.csv",[r for x in samples.values() for r in x["balances"]])
    write(OUT/"baseline.csv",equal)
    dump(OUT/"observations.json",result)
    print(result)


if __name__=="__main__":
    run()
