"""N01-C01 平衡潮流。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import check, emit, net, run
from n01 import create_or_open, cases, spec, finish
from solve import LF, loadflow, temporary, branches


def trial(app, pf):
    m = create_or_open(app)
    cid = "N01-C01"
    emit("plan", case=cases[cid])
    with temporary(m.lf, LF):
        buses = loadflow(m, pf, cid)
        check(len(buses) == len(spec["buses"]), "基准工况失电")
        branches(m, cid, {r["bus"] for r in buses})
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
