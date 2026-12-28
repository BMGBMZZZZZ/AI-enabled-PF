"""SP-02 重新连接；从存储值反算 JSON 单位，不读取建网写入值作为期望。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import call, check, emit, net
from n01 import spec, create_or_open, same, ports, finish, motor_keys


def audit(app, pf):
    m = create_or_open(app)
    seen, differences = set(), []

    def compare(section, name, obj, row, field, keys, conversion="原值", convert=lambda v: v):
        raw = net.inspect(obj, keys, "stored")
        check(all(raw.values()), "必需属性缺失：" + keys)
        values = [r["value"] for r in raw.values()]
        value = convert(*values)
        expected = row[field]
        if isinstance(value, float) and isinstance(expected, int):
            expected = float(expected)
        equal = same(value, expected)
        identity = (section, name, field)
        check(identity not in seen, "重复比较")
        seen.add(identity)
        emit("comparison", section=section, name=name, field=field, cls=call(obj, "GetClassName"),
             attributes=keys, conversion=conversion, raw=values, units=[v["unit"] for v in raw.values()],
             expected=expected, actual=value, matches=equal)
        if not equal:
            differences.append(identity)
            check(False, "持久化读值超差：" + name + "." + field)

    compare("network", spec["id"], m.project, spec, "id", "loc_name", "去掉 AIPF_ 前缀",
            lambda x: x.removeprefix("AIPF_"))
    compare("network", spec["id"], m.grid, spec, "f_hz", "frnom")
    direct = {
        "buses": dict(un_kv="uknom"),
        "ext_grids": dict(u_set_pu="usetp", sk_max_mva="snss", sk_min_mva="snssmin", rx_max="rntxn",
                          rx_min="rntxnmin", x0x1_max="x0tx1", x0x1_min="x0tx1min",
                          r0x0_max="r0tx0", r0x0_min="r0tx0min"),
        "lines": dict(km="dline"), "trafos": dict(tap_pos="nntap"),
        "loads": dict(p_mw="plini", q_mvar="qlini"), "motors": dict(p_el_mw="pgini", q_mvar="qgini")}
    target = 2
    for section, mapping in direct.items():
        for row in spec[section]:
            target += len(row)
            name = row["name"]
            obj = m.obj[name]
            args = (section, name, obj, row)
            compare(*args, "name", "loc_name")
            for k, attr in mapping.items():
                compare(*args, k, attr)
            for k, attr in ports.get(section, {}).items():
                compare(*args, k, attr, "StaCubic 的父母线名；核对 obj_id",
                        lambda _, port=attr: net.name(call(net.get(obj, port), "GetParent")))
            if "type" in row:
                compare(*args, "type", "typ_id", "类型对象名", lambda v: v[1])
            if section == "motors":
                typ = net.get(obj, "typ_id")
                net.inspect(typ, motor_keys, "motor_final")
                compare(section, name, typ, row, "p_mech_mw", "pgn", "kW÷1000", lambda p: p/1000)
                for k, attr in dict(un_kv="ugn", cos_phi="cosn", eff_pct="effic",
                                    i_lr_pu="aiaznshc", rx="rtoxshc").items():
                    compare(section, name, typ, row, k, attr)
                check(net.get(typ, "i_mode") == 0 and net.get(typ, "i_optpn") == 1
                      and abs(net.get(typ, "sgn")/956.938-1) <= 1e-5 and net.get(obj, "bustp") == "PQ"
                      and net.get(obj, "i_mot") == 1, "电机额定点或运行方式变化")
    for name, row in spec["line_types"].items():
        target += len(row)
        obj = m.typ[name]
        args = ("line_types", name, obj, row)
        for k, attr in dict(r1="rline", x1="xline", r0="rline0", x0="xline0", end_temp_c="rtemp").items():
            compare(*args, k, attr)
        for k, attr in [("c1_nf", "cline"), ("c0_nf", "cline0")]:
            compare(*args, k, attr, "μF/km×1000 得 nF/km", lambda x: x*1000)
        compare(*args, "kind", "aohl_", "cab 电缆；ohl 架空线", {"cab":"cable", "ohl":"overhead"}.__getitem__)
        compare(*args, "i_rated_ka", "sline InomAir", "两额定值相同", lambda a, b: a if a == b else None)
        net.inspect(obj, "uline frnom alpha tmax rtemp")
    for name, row in spec["trafo_types"].items():
        target += len(row)
        obj = m.typ[name]
        args = ("trafo_types", name, obj, row)
        for k, attr in dict(sn_mva="strn", hv_kv="utrn_h", lv_kv="utrn_l", uk_pct="uktr",
                            pfe_kw="pfe", i0_pct="curmg", uk0_pct="uk0tr", ukr0_pct="ur0tr",
                            tap_min="ntpmn", tap_max="ntpmx", tap_step_pct="dutap").items():
            compare(*args, k, attr)
        compare(*args, "ukr_pct", "pcutr strn", "铜损 kW÷(10×MVA) 得百分数", lambda p, s: p/(10*s))
        compare(*args, "tap_side", "tap_side", "0 高压侧", lambda v: "hv" if v == 0 else None)
        compare(*args, "vector", "tr2cn_h tr2cn_l nt2ag vecgrp", "核对 D、YN、11 和合成名称",
                lambda h, l, a, v: v if (h, l, a) == ("D", "YN", 11) else None)
        tr, = [m.obj[t["name"]] for t in spec["trafos"] if t["type"] == name]
        compare("trafo_types", name, tr, row, "lv_neutral", "iintgnd ignd_l re0tr_l xe0tr_l",
                "低压侧星点内部接地且 R=X=0 Ω", lambda *v: "solid" if v == (0, 0, 0, 0) else None)
    check(len(seen) == target, "JSON 字段未覆盖")
    emit("readback_summary", planned=target, checked=len(seen), differences=differences,
         relative_tolerance=1e-6, metadata={k: spec[k] for k in ("schema", "title", "purpose", "data_status")},
         empty=[k for k, v in spec.items() if not v])
    finish(m, pf)


if __name__ == "__main__":
    lab.run(__file__, audit)
