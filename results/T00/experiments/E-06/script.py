"""E-06 独立空库分步试验。每个模式先核对网络，试完删除实验工程。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import network as net
import session as s
from session import call, check, emit


def defaults(app, pf):
    m = net.build(app)
    study = call(app, "GetProjectFolder", "study")
    fresh = net.create(study, "IntCase", "AIPF_T00_DEFAULTS")
    check(call(fresh, "Activate") == 0 and call(app, "GetActiveStudyCase") == fresh,
          "新算例未激活")
    emit("default_case", path=net.path(m.project, fresh), separate=fresh != m.case)
    for cls, keys in [("ComLdf", net.LF_KEYS), ("ComShc", net.SC_KEYS)]:
        obj = net.command(app, fresh, cls)
        net.inspect(obj, keys, "defaults")
    check(call(m.case, "Activate") == 0 and call(app, "GetActiveStudyCase") == m.case,
          "原算例恢复失败")
    net.check_grids(app, m.project, m.case, m.grid, call(app, "GetProjectFolder", "netdat"), empty=False)
    net.inspect(m.typ, "rline0 xline0 cline0 tmax rtemp")
    net.inspect(m.source, "snss snssmin cmax cmin rntxn rntxnmin x0tx1 r0tx0 z2tz1")
    net.delete(app, m.project)


def lf_options(app, pf):
    m = net.build(app)
    net.inspect(m.lf, net.LF_KEYS, "before")
    cases = [("iopt_net", [0, 1, 2]), ("iopt_lim", [0, 1]), ("iopt_at", [0, 1]),
             ("iopt_asht", [0, 1]), ("iopt_pq", [0, 1]), ("itrlx", [25, 30]),
             ("ictrlx", [20, 25]), ("errlf", [1.0, 0.5]), ("erreq", [0.1, 0.05])]
    for key, options in cases:
        original = net.get(m.lf, key)
        for candidate in options:
            label = f"{key}={candidate}"
            emit("trial", label=label)
            net.write(m.lf, key, candidate)
            net.solve(m, pf, "lf", label)
            buses = net.inspect(m.b, "m:u m:phiu m:u:A m:u:B m:u:C m:phiu:A m:phiu:B m:phiu:C",
                                "lf_bus")
            branch = net.inspect(m.line, "m:P:bus1 m:Q:bus1 m:I:bus1 m:P:bus1:A m:P:bus1:B m:P:bus1:C "
                                 "m:Q:bus1:A m:I:bus1:A c:Ploss c:loading", "lf_branch")
            emit("trial_result", label=label, readback=net.get(m.lf, key),
                 net=net.get(m.lf, "iopt_net"), phase_u=all(buses["m:u:"+ph] for ph in "ABC"),
                 phase_p=all(branch["m:P:bus1:"+ph] for ph in "ABC"))
        net.write(m.lf, key, original)
    net.inspect(m.lf, net.LF_KEYS, "restored")
    net.delete(app, m.project)


if __name__ == "__main__":
    stages = {"defaults": defaults, "lf": lf_options}
    if len(sys.argv) != 2 or sys.argv[1] not in stages:
        sys.exit("指定阶段：" + ", ".join(stages))
    stage = sys.argv[1]
    with s.run(__file__, stage) as db:
        s.sample(db, stage, stages[stage])
