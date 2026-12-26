"""正式建网。采用 M2 方案 A 的写入顺序，所有写入严格核对。"""
from lab import call, check, emit, net, window
from n01 import spec, create_or_open, ports, verify, finish, configure, write, same, motor_keys
from motor2 import START, END, consistency


def machine(typ):
    initial = net.inspect(typ, motor_keys, "motor_initial")
    check(initial["i_mode"]["value"] == 1 and initial["frequ"]["value"] == spec["f_hz"], "初始模式或频率变化")
    for key, target in {**START, **END}.items():
        write(typ, key, target)
        actual = {k: net.get(typ, k) for k in motor_keys.split()}
        emit("motor_readback", stage="after_"+key, values=actual)
        check(same(actual[key], target), "电机再读变化：" + key)
        if key == "rtoxshc":
            check(consistency(actual, "formal"), "初始额定点不自洽")
    final = net.inspect(typ, motor_keys, "motor_final")
    check(all(same(final[k]["value"], v) for k, v in {**START, **END}.items())
          and abs(final["sgn"]["value"]/956.938-1) <= 1e-5
          and final["nppol"]["value"] == initial["nppol"]["value"] and final["i_trans"]["value"] == 0,
          "最终电机类型回读不符")


def build(app, pf):
    m = create_or_open(app, build=True)
    m.building = True
    hz = float(spec["f_hz"])
    configure(m.grid, frnom=hz)
    kv = {x["name"]: float(x["un_kv"]) for x in spec["buses"]}
    for name, voltage in kv.items():
        configure(m.obj[name], uknom=voltage)
    for x in spec["ext_grids"]:
        configure(m.obj[x["name"]], bustp="SL", usetp=x["u_set_pu"], phiini=0.0, snss=float(x["sk_max_mva"]),
                  snssmin=float(x["sk_min_mva"]), rntxn=x["rx_max"], rntxnmin=x["rx_min"],
                  x0tx1=x["x0x1_max"], x0tx1min=x["x0x1_min"], r0tx0=x["r0x0_max"], r0tx0min=x["r0x0_min"],
                  cmax=1.10, cmin=1.00)
    for x in spec["lines"]:
        t = spec["line_types"][x["type"]]
        typ = m.typ[x["type"]]
        check(kv[x["frm"]] == kv[x["to"]], "线路电压级不符")
        configure(typ, aohl_={"cable": "cab", "overhead": "ohl"}[t["kind"]], uline=kv[x["frm"]], frnom=hz,
                  sline=t["i_rated_ka"], InomAir=t["i_rated_ka"], rline=t["r1"], xline=t["x1"],
                  cline=t["c1_nf"]/1000, rline0=t["r0"], xline0=t["x0"], cline0=t["c0_nf"]/1000,
                  rtemp=float(t["end_temp_c"]))
        net.inspect(typ, "alpha tmax rtemp", "temperature")
        configure(m.obj[x["name"]], typ_id=typ, dline=x["km"], nlnum=1)
    window(app, pf, "lines", clear=True)
    for x in spec["trafos"]:
        t = spec["trafo_types"][x["type"]]
        typ = m.typ[x["type"]]
        check((t["vector"], t["tap_side"], t["lv_neutral"]) == ("Dyn11", "hv", "solid"), "变压器规格不符")
        configure(typ, strn=float(t["sn_mva"]), utrn_h=float(t["hv_kv"]), utrn_l=float(t["lv_kv"]), frnom=hz,
                  tr2cn_h="D", tr2cn_l="YN", nt2ag=11.0, uktr=t["uk_pct"], pcutr=10.0*t["sn_mva"]*t["ukr_pct"],
                  pfe=float(t["pfe_kw"]), curmg=t["i0_pct"], uk0tr=t["uk0_pct"], ur0tr=t["ukr0_pct"],
                  itapch=1, tap_side=0, ntpmn=t["tap_min"], ntpmx=t["tap_max"], nntap0=0, dutap=t["tap_step_pct"])
        check(net.get(typ, "vecgrp") == t["vector"], "矢量组不符")
        net.inspect(typ, "vecgrp uktrr uk0tr ur0tr zx0hl_n rtox0_n")
        configure(m.obj[x["name"]], typ_id=typ, iintgnd=0, ignd_l=0, re0tr_l=0.0, xe0tr_l=0.0, nntap=x["tap_pos"])
    window(app, pf, "transformers", clear=True)
    for x in spec["loads"]:
        configure(m.obj[x["name"]], plini=x["p_mw"], qlini=x["q_mvar"])
    for x in spec["motors"]:
        typ = m.typ["TYPE_"+x["name"]]
        machine(typ)
        configure(m.obj[x["name"]], typ_id=typ, i_mot=1, bustp="PQ", pgini=x["p_el_mw"], qgini=x["q_mvar"],
                  iNoShcContr=0)
    window(app, pf, "loads_motors", clear=True)
    for section, fields in ports.items():
        for x in spec[section]:
            for key, port in fields.items():
                net.connect(m, m.obj[x[key]], m.obj[x["name"]], port, x["name"]+"_"+port)
    verify(m)
    window(app, pf, "model", clear=True)
    call(app, "CommitTransaction")
    emit("retained", name=net.PROJECT, reason="SP-02 至 SP-04 跨进程复核及后续任务")
    finish(m, pf)
