"""热等效分路的独立补测。只读现场通道，不读取推算表、参考表或历史求解结果。"""
from itertools import groupby
import math

from dispatch import apply
from heat_plan import TEST_CASES, incident
from lab import call, check, emit, net
from models import project
from n01 import configure
from neutral import faults, suite
from readback import audit
from study import IEC, LF, commands, execute, lf_results, short_one


def channels(m, cid, loc, name, port, sources):
    """候选来自本机短路结果技术参考 PDF 第 15–17 页；保留不可见项及实际单位。"""
    obj = m.obj[name]
    if port:
        cub = m.cub[name, port]
        check(net.get(obj, port) == cub and net.get(cub, "obj_id") == obj
              and call(cub, "GetParent") == m.obj[loc], "故障点与观测侧不符")
    emit("heat_channel", case_id=cid, location=loc, element=name, port=port, sources=sources,
         path=m.paths[name], cubicle=m.paths[name+"_"+port] if port else "")
    suffix = ":"+port if port else ""
    keys = {"m:"+k+suffix: "kA" for k in ("Ikss", "ip", "Ik", "Ith")}
    keys.update({"m:phii"+suffix: "deg", "m:RtoX"+suffix: ""})
    fields = net.inspect(obj, " ".join(keys), "heat_fields")
    for key, field in fields.items():
        if field is None:
            continue
        value = field["value"]
        check(field["unit"].strip() == keys[key] and isinstance(value, (float, int)) and math.isfinite(value),
              "补测量或单位异常："+name+"."+key)
        if keys[key] == "kA":
            check(value >= 0, "补测电流幅值为负")
    check(fields["m:Ikss"+suffix] is not None, "缺故障电流通道")
    return [k for k, v in fields.items() if v is None]


def feeders(app, pf):
    tests = suite()
    points, ports = 0, 0
    for code, ids in groupby(TEST_CASES, key=lambda cid: cid[:3]):
        with project(app, pf, code) as m:
            audit(m)
            with commands(m):
                for cid in ids:
                    case = tests[cid]
                    check(case["network"] == m.data["id"] and case["expect"].startswith("ok"), "工况不符")
                    with apply(m, case) as groups:
                        plan = [(loc, ft) for loc, ft in faults(m.data, case) if ft == "3ph"]
                        emit("plan", case=case, keys=plan, complete=False, run="heat")
                        execute(m, "lf", cid+"-lf", LF)
                        lf = lf_results(m, cid, groups)
                        minimum = case["sc_minmax"] == "min"
                        if minimum:
                            for name, row in m.data["line_types"].items():
                                check(net.get(m.typ[name], "rtemp") == row["end_temp_c"], "末温不符")
                        opts = dict(IEC, iopt_cur=int(minimum))
                        configure(m.sc, **{k:v for k,v in opts.items() if k != "shcobj"})
                        for loc, ft in plan:
                            group, = [g for g in groups if loc in g["buses"]]
                            items = incident(m.data, case, loc)
                            emit("heat_ports", case_id=cid, location=loc, ports=items)
                            short_one(m, case, lf, loc, ft, group)
                            check(call(app, "IsShcValid") == 1, "故障已失效")
                            missing = {loc: channels(m, cid, loc, loc, "", [])}
                            for item in items:
                                name = item["element"]
                                missing[name] = channels(m, cid, loc, name, item["port"], item["sources"])
                            check(call(app, "IsShcValid") == 1, "补测时故障失效")
                            emit("heat_read", case_id=cid, location=loc, missing=missing, valid=1)
                            points += 1
                            ports += len(items)
            audit(m)
    check((points, ports) == (30, 47), "补测覆盖不同")
    emit("heat_complete", cases=list(TEST_CASES), points=points, ports=ports)
