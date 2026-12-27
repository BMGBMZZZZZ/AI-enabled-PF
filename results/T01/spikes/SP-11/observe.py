"""从各元件端口复算 N06 调节观察。限次失败只查诊断和恢复，不纳入正常样本。"""
from collections import defaultdict
from pathlib import Path
import math
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, dump
from neutral import inputs, network, require
from records import logfile, matches, raw, read, unique, write

OUT = ROOT/"ft/FT-T01-011/output"
ERRORS = ("errlf","allowedBusErrMv","allowedBusErrLv","erreq")


def select(rows,event,**keys):
    return [r for r in rows if r["event"]==event and all(r[k]==v for k,v in keys.items())]


def negative(rows):
    failed, = select(rows,"solve",label="one-iteration")
    require(failed["before"]==0 and not failed["accepted"] and failed["observation"]
            and (failed["rc"]!=0 or failed["valid"]!=1),"限次未被拒绝")
    window, = select(rows,"window",label=failed["label"])
    job, = select(rows,"exit")
    require(rows[-1]["event"]=="halt" and job["exit_code"]==1 and not job["timeout"]
            and not window["zero_substitution"] and not window["risks"]
            and window["warnings"]==1 and window["errors"]==2,"限次原生诊断异常")
    require([x["level"] for x in job["workspace_log"]["warnings"]]==["WARN","ERROR","ERROR"]
            and all(x["calls"]==[[1950,"Execute"]] for x in job["workspace_log"]["warnings"]),
            "限次日志归属异常")
    tail = rows[failed["line"]:]
    require(not any(x["event"] in ("measurement","observation","tap_results","lf_bus","lf_branch","sources_lf",
                                   "solve","island") for x in tail),"失败后仍读取了结果")
    require([x["readback"] for x in select(rows,"write",key="itrlx")]==[1,25] and
            all(x["matches"] for x in select(rows,"write")) and
            all(x["verified"] for x in select(tail,"restore")) and select(tail,"restored_state",verified=True)
            and select(tail,"deactivated",idle=True,rc=0) and select(tail,"mode",reason="restore"),
            "失败后恢复不完整")
    return dict(solve=failed["ref"],rc=failed["rc"],valid=failed["valid"],accepted=False,
                warnings=window["warnings"],errors=window["errors"],read_after_failure=False,
                restored_limit=25,worker_exit=job["exit_code"],final_event=rows[-1]["event"])


def snapshot(rows,solve,d):
    label = solve["label"]
    opts = rows[solve["line"]-3]
    require(solve["rc"]==0 and solve["valid"]==1 and solve["before"]==0 and solve["accepted"] and
            opts["event"]=="options" and opts["label"]==label and not opts["differences"],"观察求解异常")
    obs, = select(rows,"observation",label=label)
    block = rows[solve["line"]:obs["line"]]
    require(not select(block,"solve"),"测量跨越下一次求解")
    measured = {}
    for x in select(block,"measurement"):
        for k,t in x["fields"].items():
            key = x["obj"][1],k
            require(key not in measured and math.isfinite(t["value"]),"重复或非有限通道")
            measured[key] = t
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
    require({k:v["value"] for k,v in taps["fields"].items() if v}==obs["taps"] and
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
    for rows in (first,limit,tight):
        require(all(r[k]==base[k] for r in select(rows,"verified_baseline") for k in ("options","tap","no_load_type")),
                "重开或恢复后命令及设备变化")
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
    require(len(equal)==6 and [x["experiment"] for r in (first,tight) for x in select(r,"baseline_equal",equal=True)]
            ==["tap","load-u2","tight"],"恢复次数不正确")
    target, = select(first,"tap_target")
    u0 = baseline["row"]["b10_pu"]
    u = samples["tap"]["row"]["b10_pu"]
    require(target["target_pu"]==u0-.02 and target["terminal"]==["ElmTerm","B10"],"调压对象或目标不同")
    upper, = select(first,"options",label="automatic-tap")
    control = upper["current"]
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
