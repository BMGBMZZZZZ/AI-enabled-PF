"""按原单相故障和原命令测量故障侧各相来路。现场入口不读取离线预测或参考值。"""
from itertools import groupby
import math

from dispatch import apply
from ground_plan import CASES_TO_OBSERVE, attributes, connected
from lab import call, check, emit, net
from models import project
from n01 import configure
from neutral import faults, suite
from readback import audit
from study import FAULT, IEC, LF, commands, execute, lf_results, short_one


def channel(m, cid, loc, name, port):
    """按本机技术参考表 2.5、2.10 和 T00 E-06、T01 分路实测组合候选，逐个检查可见性。"""
    obj = m.obj[name]
    if port:
        cub = m.cub[name,port]
        check(net.get(obj, port) == cub and net.get(cub, "obj_id") == obj
              and call(cub, "GetParent") == m.obj[loc], "非故障侧实际端口")
    emit("ground_channel", case_id=cid, location=loc, element=name, port=port, path=m.paths[name],
         cubicle=m.paths[name+"_"+port] if port else "")
    units = attributes(port)
    fields = net.inspect(obj, " ".join(units), "ground_fields")
    for attr, field in fields.items():
        if field is None:
            continue
        v = field["value"]
        check(field["description"] and field["unit"].strip() == units[attr] and
              isinstance(v,(int,float)) and math.isfinite(v) and (units[attr] == "deg" or v >= 0),
              "分相量或单位异常："+name+"."+attr)
    if not port:
        check(all(fields["m:Ikss:"+p] is not None for p in "ABC"), "母线分相初始电流缺失")
    return [k for k,x in fields.items() if x is None]


def ground(app, pf):
    tests = suite()
    points = ports = 0
    for code, ids in groupby(CASES_TO_OBSERVE, key=lambda cid: cid[:3]):
        with project(app, pf, code) as m:
            audit(m)
            with commands(m):
                for cid in ids:
                    case = tests[cid]
                    check(case["network"] == m.data["id"] and case["expect"] == "ok", "补测工况不符")
                    with apply(m, case) as groups:
                        plan = [(b,k) for b,k in faults(m.data, case) if k == "1ph_g"]
                        emit("plan", case=case, keys=plan, complete=False, run="ground")
                        execute(m, "lf", cid+"-lf", LF)
                        lf = lf_results(m, cid, groups)
                        minimum = case["sc_minmax"] == "min"
                        if minimum:
                            for name, row in m.data["line_types"].items():
                                check(net.get(m.typ[name], "rtemp") == row["end_temp_c"], "末温不符")
                        opt = dict(IEC, iopt_cur=int(minimum), iopt_shc=FAULT["1ph_g"][0])
                        configure(m.sc, **{k:v for k,v in opt.items() if k != "shcobj"})
                        for loc, ft in plan:
                            group, = [g for g in groups if loc in g["buses"]]
                            check(not (group["converters"] or group["synchronous"] or m.data["trafos3w"]
                                       or m.data["shunts"]), "超出可核实的接地范围")
                            items = connected(m.data, case, loc)
                            emit("ground_ports", case_id=cid, location=loc, ports=items)
                            short_one(m, case, lf, loc, ft, group)
                            check(call(app, "IsShcValid") == 1, "故障已失效")
                            missing = {n:channel(m, cid, loc, n, p) for n,p in [(loc,""), *items]}
                            check(call(app, "IsShcValid") == 1, "补测时故障失效")
                            emit("ground_read", case_id=cid, location=loc, missing=missing, valid=1)
                            points += 1
                            ports += len(items)
            audit(m)
    check((points,ports) == (23,44), "单相端口试验覆盖不同")
    emit("ground_complete", cases=list(CASES_TO_OBSERVE), points=points, ports=ports)
