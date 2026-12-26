"""N01-C01 平衡潮流。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import call, check, emit, net, run
from n01 import create_or_open, cases, spec, ports, finish
from solve import LF, loadflow, temporary


def trial(app, pf):
    m = create_or_open(app)
    cid = "N01-C01"
    emit("plan", case=cases[cid])
    with temporary(m.lf, LF):
        buses = loadflow(m, pf, cid)
        check(len(buses) == len(spec["buses"]), "基准工况失电")
        for section in ("lines", "trafos"):
            (a, first), (b, last) = ports[section].items()
            required = {f"m:{key}:{port}": unit for port in (first, last)
                        for key, unit in (("P", "MW"), ("Q", "Mvar"), ("I", "kA"))}
            required["c:loading"] = "%"
            for x in spec[section]:
                obj = m.obj[x["name"]]
                v = net.read_measurements(obj, " ".join(required)+" c:Ploss", required)
                i = v["m:I:"+first]
                if section == "lines":
                    i = max(i, v["m:I:"+last])
                row = dict(case_id=cid, element=x["name"], from_bus=x[a], to_bus=x[b],
                           p_from_mw=v["m:P:"+first], q_from_mvar=v["m:Q:"+first],
                           p_to_mw=v["m:P:"+last], q_to_mvar=v["m:Q:"+last], i_ka=i,
                           loading_pct=v["c:loading"], loss_mw=v["m:P:"+first]+v["m:P:"+last],
                           third_bus="", p_third_mw="", q_third_mvar="")
                row["class"] = "line" if section == "lines" else "transformer"
                emit("lf_branch", row=row, pf_class=call(obj, "GetClassName"))
        for x in spec["motors"]:
            net.read_measurements(m.obj[x["name"]], "m:P:bus1 m:Q:bus1",
                                  {"m:P:bus1":"MW", "m:Q:bus1":"Mvar"})
        for x in spec["trafos"]:
            tap = net.get(m.obj[x["name"]], "nntap")
            emit("fixed_tap", name=x["name"], tap=tap)
            check(tap == x["tap_pos"], "分接头漂移")
    finish(m, pf)


if __name__ == "__main__":
    run(__file__, trial)
