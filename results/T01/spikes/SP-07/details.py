"""原选项复测：三绕组分接/励磁位置、同步机出力上限与峰值用 R/X。"""
from dispatch import apply
from lab import call, check, emit, net
from models import project
from n01 import configure
from neutral import faults, suite
from readback import audit
from study import IEC, LF, commands, execute, lf_results, short_one


def details(app,pf,*,codes=("N03","N04","N07","N09","N10","N11")):
    tests = suite()
    for code in codes:
        with project(app,pf,code) as m:
            audit(m)
            for x in m.data["trafos3w"]:
                net.inspect(m.typ[x["type"]],"itapos i3loc itrmt itapzdep itapzside itratioadpt "
                            "strn3_h strn3_m strn3_l pfe curm3 du3tp_h n3tp0_h vecgrp","tap_placement")
                net.inspect(m.obj[x["name"]],"n3tap_h n3tap_m n3tap_l iTaps iMeasTap","tap_positions")
            for g in m.data["sync_gens"]:
                net.inspect(m.typ["TYPE_"+g["name"]],"rstr xdsss xdss rgf sgn cosn ugn","machine_impedance")
            with commands(m):
                for case in tests.values():
                    if case["network"]!=m.data["id"] or case["calc"]!="lf+sc" or not case["expect"].startswith("ok"):
                        continue
                    cid = case["case_id"]
                    if not (code=="N07" or cid in {"N03-C01","N04-C01","N04-C02","N09-C01",
                                                   "N09-C02","N10-C04","N11-C01"}):
                        continue
                    with apply(m,case) as groups:
                        plan = [(loc,ft) for loc,ft in faults(m.data,case) if ft=="3ph"]
                        emit("plan",case=case,keys=plan,complete=False,run="diagnostic")
                        execute(m,"lf",cid+"-lf",LF)
                        lf = lf_results(m,cid,groups)
                        for g in m.data["sync_gens"]:
                            name = g["name"]
                            if name in lf["sources"]:
                                net.inspect(m.obj[name],"ngnum Pmax_uc pmaxratf c:Pmax m:P:bus1 m:Q:bus1",
                                            "machine_limit")
                        minimum = case["sc_minmax"]=="min"
                        opts = dict(IEC,iopt_cur=int(minimum))
                        configure(m.sc,**{k:v for k,v in opts.items() if k!="shcobj"})
                        if minimum:
                            for name,row in m.data["line_types"].items():
                                check(net.get(m.typ[name],"rtemp")==row["end_temp_c"],"末温不符")
                        for loc,ft in plan:
                            group, = [x for x in groups if loc in x["buses"]]
                            short_one(m,case,lf,loc,ft,group)
                            check(call(app,"IsShcValid")==1,"复测时短路失效")
                            fields = net.inspect(m.obj[loc],"m:RtoX m:XtoR m:R m:X m:Ikss m:ip m:Ith m:Ik m:phii",
                                                 "peak_fields")
                            emit("peak_context",case_id=cid,location=loc,available=sorted(k for k,v in fields.items() if v))
                            if cid=="N09-C02":
                                for name in group["synchronous"]+group["converters"]:
                                    net.inspect(m.obj[name],"m:Ikss:bus1 m:phii:bus1 m:I:bus1 m:ip:bus1",
                                                "infeed_angle")
                        emit("diagnostic_complete",case_id=cid,points=len(plan))
