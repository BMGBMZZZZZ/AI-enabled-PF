"""N06 调节和数值选项观察。与全样本对比保持独立，只用 N06-C01 输入和当次结果。"""
from contextlib import ExitStack
from pathlib import Path
import math
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from dispatch import apply
from lab import call, check, emit, net
from models import project
from n01 import configure, existing, same, write
from neutral import suite
from readback import audit
from solve import LF, temporary, verify_options
from study import commands, execute, lf_results, read

ERRORS = ("errlf", "allowedBusErrMv", "allowedBusErrLv", "erreq")
LDF = [*LF, "itrlx", "ictrlx", "iopt_noinit", *ERRORS]
TAPS = "ntrcn nntap i_cont t2ldc imldc i_rem uset_mode usetp usp_low usp_up".split()
EXPONENTS = dict(aP=0., bP=0., aQ=0., bQ=0., kpu=2., kqu=2.)
TYPE = "AIPF_SP11_U2"


def get(obj, keys):
    return {k:net.get(obj,k) for k in keys}


def initial(m):
    t = m.obj["T1"]
    net.inspect(t," ".join(TAPS)+" icomp iIntTapCtrl p_rem c_ptapc c_pstac i_auto", "tap_fields")
    net.inspect(m.lf," ".join(LDF)+" itapopt iopt_apdist num_conv", "ldf_fields")
    net.inspect(m.obj["CAP1"],"shtype ushnm qcapn bcap ncapx ncapa","cap_fields")
    for x in m.data["loads"]:
        net.inspect(m.obj[x["name"]], "plini qlini scale0 typ_id", "load_fields")


def observe(m, label, groups, options):
    """潮流有效后才读测量。用各端流入元件的功率重建母线不平衡量（kVA）。"""
    execute(m, "lf", label, options)
    result = lf_results(m, label, groups)
    volt = {r["bus"]:r["u_pu"] for r in result["lf_bus"]}
    mismatch = {k:0j for k in volt}
    for br in result["lf_branch"]:
        for side in ("from","to"):
            mismatch[br[side+"_bus"]] += complex(br["p_"+side+"_mw"],br["q_"+side+"_mvar"])
    for x in m.data["ext_grids"]:
        source = result["sources"][x["name"]]
        mismatch[x["bus"]] -= complex(source["p_mw"],source["q_mvar"])
    powers = {}
    for x in m.data["loads"]+m.data["shunts"]:
        name = x["name"]
        actual = read(m, name, ["m:P:bus1","m:Q:bus1"])
        p,q,u = actual["m:P:bus1"],actual["m:Q:bus1"],volt[x["bus"]]
        mismatch[x["bus"]] += complex(p,q)
        powers[name] = dict(bus=x["bus"], u_pu=u, p_mw=p, q_mvar=q)
        if x in m.data["loads"]:
            pp,qq = net.get(m.obj[name],"plini"), net.get(m.obj[name],"qlini")
            powers[name].update(p0_mw=pp, q0_mvar=qq, p_u2_mw=pp*u*u, q_u2_mvar=qq*u*u)
        else:
            value = x["q_mvar_rated"]*(u*net.get(m.obj[x["bus"]],"uknom")/x["un_kv"])**2
            powers[name].update(q_u2_mvar=value, magnitude_error_pct=(abs(q)/value-1)*100)
    taps = net.inspect(m.obj["T1"], "nntap c:nntap m:nntap c:tap c:nntapint b:nntap", "tap_results")
    taps = {k:v["value"] for k,v in taps.items() if v}
    check(all(math.isfinite(v) for v in taps.values()), "分接头结果非有限")
    summary = dict(powers=powers, taps=taps, u_pu=volt,
                   imbalance_kva={k:abs(v)*1000 for k,v in mismatch.items()})
    emit("observation", label=label, **summary)
    return dict(summary=summary, lf_bus=[{k:v for k,v in b.items() if k!="case_id"} for b in result["lf_bus"]],
                lf_branch=[{k:v for k,v in b.items() if k!="case_id"} for b in result["lf_branch"]],
                sources=result["sources"])


def fields(app, pf):
    with project(app, pf, "N06") as m:
        audit(m)
        initial(m)
        with commands(m, short=False), apply(m,suite()["N06-C01"]) as groups:
            observe(m,"baseline-probe",groups,get(m.lf,LDF))


if __name__ == "__main__":
    lab.stage(__file__, {"fields":fields})
