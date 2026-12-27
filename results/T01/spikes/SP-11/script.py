"""N06 调节和数值选项观察。与全样本对比保持独立，只用 N06-C01 输入和当次结果。"""
from contextlib import ExitStack, contextmanager
from pathlib import Path
import math
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from dispatch import apply
from lab import call, check, emit, net
from models import project
from n01 import configure, same, write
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


def baseline(m):
    opts, tap = get(m.lf,LDF), get(m.obj["T1"],TAPS)
    check(all(same(opts[k],v) for k,v in dict(**LF, itrlx=25, ictrlx=20, iopt_noinit=0,
              errlf=1.,allowedBusErrMv=1.,allowedBusErrLv=.01,erreq=.1).items()),"数值设置基线不同")
    check(all(same(tap[k],v) for k,v in dict(ntrcn=0,nntap=-1,i_cont=0,t2ldc=0,imldc="V",i_rem=0,
              uset_mode=0,usetp=1.,usp_low=.99,usp_up=1.01).items()),"T1 基线不同")
    check(not call(m.equip,"GetContents",TYPE+".TypLod",0) and
          all(net.get(m.obj[x["name"]],"typ_id") is None for x in m.data["loads"]),"负荷类型基线不同")
    emit("verified_baseline", options=opts, tap=tap, no_load_type=True)
    return opts, tap


def restore(m, groups, before, result, label):
    check(baseline(m)==before,"恢复时命令或设备变化")
    after = observe(m,label+"-restored",groups,before[0])
    delta = [k for k in result if result[k]!=after[k]]
    emit("baseline_equal", experiment=label, differences=delta, equal=not delta)
    check(not delta,"基线潮流未复原")


@contextmanager
def voltage_dependent(m):
    check(not call(m.equip,"GetContents",TYPE+".TypLod",0),"已存在观察用类型")
    typ = net.create(m.equip,"TypLod",TYPE)
    try:
        net.inspect(typ, "aP bP aQ bQ kpu kqu kpu0 kpu1 kqu0 kqu1 i_nln", "load_type")
        configure(typ,**EXPONENTS)
        verify_options(typ, EXPONENTS, "u2-type")
        with ExitStack() as changes:
            for x in m.data["loads"]:
                obj = m.obj[x["name"]]
                changes.enter_context(temporary(obj,["typ_id"]))
                write(obj,"typ_id",typ)
                verify_options(obj,{"typ_id":typ,"plini":x["p_mw"],"qlini":x["q_mvar"],"scale0":1.},
                               "u2-"+x["name"])
            yield
    finally:
        check(all(net.get(m.obj[x["name"]],"typ_id") is None for x in m.data["loads"])
              and net.name(typ)==TYPE and call(typ,"GetParent")==m.equip,"类型引用未还原")
        rc = call(typ,"Delete")
        absent = not call(m.equip,"GetContents",TYPE+".TypLod",0)
        emit("removed_type", name=TYPE, rc=rc, absent=absent)
        check(rc==0 and absent,"观察用类型未移除")


def run(app,pf):
    with project(app,pf,"N06") as m:
        audit(m)
        initial(m)
        with commands(m,short=False), apply(m,suite()["N06-C01"]) as groups:
            before = opts, tap = baseline(m)
            base = observe(m,"baseline",groups,opts)
            u0 = base["summary"]["u_pu"]["B10"]
            target = u0-.02
            # 保留原上下界相对设定点的偏移；先升上界，恢复时先降下界。
            changes = dict(usp_up=target+(tap["usp_up"]-tap["usetp"]), usetp=target,
                           usp_low=target+(tap["usp_low"]-tap["usetp"]),t2ldc=1,ntrcn=1)
            t = m.obj["T1"]
            with temporary(t,list(reversed(changes))), temporary(m.lf,["iopt_at"]):
                configure(t,**changes)
                verify_options(t,dict(tap,**changes),"automatic-tap")
                write(m.lf,"iopt_at",1)
                emit("tap_target", bus="B10", terminal=net.value(call(net.get(t,"buslv"),"GetParent")),
                     u0_pu=u0, target_pu=target, settings=changes)
                check(call(net.get(t,"buslv"),"GetParent")==m.obj["B10"],"调压母线不同")
                observe(m,"tap",groups,dict(opts,iopt_at=1))
            restore(m,groups,before,base,"tap")
            with voltage_dependent(m), temporary(m.lf,["iopt_pq"]):
                write(m.lf,"iopt_pq",1)
                observe(m,"load-u2",groups,dict(opts,iopt_pq=1))
            restore(m,groups,before,base,"load-u2")


def limit(app,pf):
    # 专门进程，只有一次上限为 1 的尝试。错误和告警照常提交给监督进程。
    with project(app,pf,"N06") as m:
        audit(m)
        with commands(m,short=False), apply(m,suite()["N06-C01"]) as groups:
            before = baseline(m)
            base = observe(m,"limit-baseline",groups,before[0])
            with temporary(m.lf,["itrlx"]):
                write(m.lf,"itrlx",1)
                emit("limit_trial", itrlx=1, read_electrical_results=False)
                ok = execute(m,"lf","one-iteration",dict(before[0],itrlx=1),observe_failure=True)
                emit("limit_observed", converged=ok, read_electrical_results=False)
            restore(m,groups,before,base,"one-iteration")


def tight(app,pf):
    with project(app,pf,"N06") as m:
        audit(m)
        initial(m)
        # 上一次触及迭代上限后曾隔离。先核实再次打开时的原始状态，再设置潮流。
        reopened = baseline(m)
        with commands(m,short=False), apply(m,suite()["N06-C01"]) as groups:
            before = baseline(m)
            check(before==reopened,"重开基线与试验前基线不同")
            base = observe(m,"tight-baseline",groups,before[0])
            settings = {k:before[0][k]/100 for k in ERRORS}
            with temporary(m.lf,ERRORS):
                configure(m.lf,**settings)
                observe(m,"tight",groups,dict(before[0],**settings))
            restore(m,groups,before,base,"tight")


if __name__ == "__main__":
    lab.stage(__file__, {"fields":fields,"run":run,"limit":limit,"tight":tight})
