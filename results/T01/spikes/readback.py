"""在新 PF 进程按存储量反推网络文件；不依赖建网时的写入日志。"""
import math

from lab import call, check, emit, net
from models import INDIVIDUAL, PORTS, TYPES, switch_end
from n01 import motor_keys, same
import neutral


DIRECT = {
    "buses": dict(un_kv="uknom"),
    "ext_grids": dict(u_set_pu="usetp", sk_max_mva="snss", sk_min_mva="snssmin", rx_max="rntxn",
                      rx_min="rntxnmin", x0x1_max="x0tx1", x0x1_min="x0tx1min",
                      r0x0_max="r0tx0", r0x0_min="r0tx0min"),
    "lines": dict(km="dline"), "trafos": dict(tap_pos="nntap"), "trafos3w": dict(tap_pos="n3tap_h"),
    "loads": dict(p_mw="plini", q_mvar="qlini"), "motors": dict(p_el_mw="pgini", q_mvar="qgini"),
    "shunts": dict(q_mvar_rated="qcapn", un_kv="ushnm"),
    "converters": dict(sn_mva="sgn"),
    "line_types": dict(r1="rline", x1="xline", r0="rline0", x0="xline0", end_temp_c="rtemp"),
    "trafo_types": dict(sn_mva="strn", hv_kv="utrn_h", lv_kv="utrn_l", uk_pct="uktr",
                        pfe_kw="pfe", i0_pct="curmg", uk0_pct="uk0tr", ukr0_pct="ur0tr",
                        tap_min="ntpmn", tap_max="ntpmx", tap_step_pct="dutap"),
    "trafo3w_types": dict(sn_hv_mva="strn3_h", sn_mv_mva="strn3_m", sn_lv_mva="strn3_l",
                          hv_kv="utrn3_h", mv_kv="utrn3_m", lv_kv="utrn3_l", uk_hm_pct="uktr3_h",
                          uk_ml_pct="uktr3_m", uk_hl_pct="uktr3_l", pfe_kw="pfe", i0_pct="curm3",
                          tap_min="n3tmn_h", tap_max="n3tmx_h", tap_step_pct="du3tp_h"),
}


def audit(m):
    d = m.data
    seen, exemptions, cache = set(), [], {}
    name, section, row = d["id"], "network", d

    def read(o, keys):
        values = cache.setdefault(id(o), {})
        pending = [k for k in keys.split() if k not in values]
        if pending:
            values.update(net.inspect(o, " ".join(pending), "stored"))
        check(all(values[k] for k in keys.split()), "缺少回读字段："+keys)
        return [values[k] for k in keys.split()]

    def field(key, obj=None, attrs="", conv="原值", transform=lambda v: v, *, note=None):
        identity = (section, name, key)
        check(identity not in seen, "字段重复："+str(identity))
        seen.add(identity)
        expected = row[key]
        if note:
            exemptions.append(identity)
            emit("annotation", network=d["id"], section=section, name=name, field=key, value=expected, note=note)
            return
        vals = read(obj, attrs)
        raw = [v["value"] for v in vals]
        actual = transform(*raw)
        matches = same(actual, float(expected) if isinstance(actual, float) and isinstance(expected, int) else expected)
        emit("comparison", network=d["id"], section=section, name=name, field=key,
             cls=call(obj, "GetClassName"), attributes=attrs, conversion=conv, raw=raw,
             units=[v["unit"] for v in vals], expected=expected, actual=actual, matches=matches)
        check(matches, "存储值差异："+str(identity))

    def extra(obj, **wanted):
        vals = read(obj, " ".join(wanted))
        for (key, target), item in zip(wanted.items(), vals):
            check(same(item["value"], target), "附加属性变化："+name+"."+key)

    if m.imported:
        extra(m.project, loc_name=m.imported)
        field("id", note="已单独实测归档内原名与新建工程身份；本副本按导入登记重命名")
    else:
        field("id", m.project, "loc_name", "去掉 AIPF_ 前缀", lambda v: v.removeprefix("AIPF_"))
    field("f_hz", m.grid, "frnom")
    for key in sorted(set(neutral.METADATA) - {"id", "f_hz"}):
        field(key, note="输入元数据；不写设备属性")
    for section in neutral.SECTIONS + neutral.TYPES:
        rows = d[section].items() if section in TYPES else ((x["name"], x) for x in d[section])
        for name, row in rows:
            obj = m.typ[name] if section in TYPES else m.obj[name]
            if section not in TYPES:
                field("name", obj, "loc_name")
                if section != "switches":
                    extra(obj, outserv=0)
            if "type" in row:
                field("type", obj, "typ_id", "类型引用的对象名", lambda v: v[1])
            for k, attr in DIRECT.get(section, {}).items():
                field(k, obj, attr)
            if section != "switches" or row["kind"] == "bus_bus":
                for k, attr in PORTS.get(section, {}).items():
                    field(k, obj, attr, "间隔父母线，双向引用核对",
                          lambda _, port=attr: net.name(call(net.get(obj, port), "GetParent")))
            if section == "ext_grids":
                extra(obj, bustp="SL", phiini=0., cmax=1.1, cmin=1.)
            if section == "lines":
                extra(obj, nlnum=1)
                v = net.get(m.obj[row["frm"]], "uknom")
                check(v == net.get(m.obj[row["to"]], "uknom"), "线路电压级不符")
                extra(m.typ[row["type"]], uline=v)
            if section == "line_types":
                for k, attr in (("c1_nf", "cline"), ("c0_nf", "cline0")):
                    field(k, obj, attr, "μF/km×1000", lambda x: x*1000)
                field("kind", obj, "aohl_", "cab 电缆；ohl 架空线", {"cab":"cable", "ohl":"overhead"}.__getitem__)
                field("i_rated_ka", obj, "sline InomAir", "校核室内外额定电流", lambda a,b: a if a==b else None)
                extra(obj, frnom=float(d["f_hz"]))
                read(obj, "alpha tmax")
            if section == "trafo_types":
                extra(obj, frnom=float(d["f_hz"]), itapch=1, nntap0=0)
                field("ukr_pct", obj, "pcutr strn", "铜损 kW÷(10×MVA)", lambda p,s: p/(10*s))
                field("tap_side", obj, "tap_side", "0 高压侧", lambda v: "hv" if v==0 else None)
                field("vector", obj, "tr2cn_h tr2cn_l nt2ag vecgrp", "连接和时钟数合成",
                      lambda h,l,a,g: g if g == h+l.lower()+str(int(a)) else None)
                trs = [m.obj[t["name"]] for t in d["trafos"] if t["type"] == name]
                for tr in trs:
                    extra(tr, iintgnd=0, ignd_l=0 if row["vector"] == "Dyn11" else 2, re0tr_l=0., xe0tr_l=0.)
                    if row["vector"] == "YNd11":
                        extra(tr, ignd_h=0, re0tr_h=0., xe0tr_h=0.)
                field("lv_neutral", trs[0], "iintgnd ignd_l re0tr_l xe0tr_l", "逐实例核对；三角形侧无引出星点",
                      lambda *v: {(0,0,0,0): "solid", (0,2,0,0): "isolated"}.get(v))
            if section == "trafo3w_types":
                for side, pair in (("h", "hm"), ("m", "ml"), ("l", "hl")):
                    keys = "pcut3_"+side+" strn3_"+pair[0]+" strn3_"+pair[1]+" uktrr3_"+side
                    field("ukr_"+pair+"_pct", obj, keys, "铜损 kW÷(10×该对较小 MVA)；并核对百分量",
                          lambda p,s,t,r: p/(10*min(s,t)) if same(p/(10*min(s,t)), r) else None)
                field("vector", obj, "tr3cn_h tr3cn_m tr3cn_l nt3ag_h nt3ag_m nt3ag_l vecgrp",
                      "去除首绕组显式 0 时钟数", lambda h,mv,l,a,b,c,g:
                      g.replace("YN0","YN",1) if (h,mv,l,a,b,c)==("YN","YN","D",0,0,11) else None)
                field("tap_side", obj, "oltc_h", "高压侧分接开关启用", lambda v: "hv" if v==1 else None)
                field("uk_base", note="定义元数据；以每对较小额定容量反算铜损，见同类型三项 ukr")
            if section in ("trafos", "trafos3w"):
                extra(obj, ntrcn=0)
            if section == "loads":
                extra(obj, scale0=1., typ_id=None)
            if section == "shunts":
                field("kind", obj, "shtype", "2 纯电容；按电压平方复核", lambda v: "capacitor" if v==2 else None)
                extra(obj, ncapx=1, ncapa=1, tandc=0.)
                read(obj, "qtotn bcap ccap")
            if section in INDIVIDUAL:
                typ = m.typ["TYPE_"+name]
                extra(typ, frequ=float(d["f_hz"]))
                field("un_kv", typ, "ugn")
                if section == "motors":
                    read(typ, motor_keys)
                    field("p_mech_mw", typ, "pgn", "kW÷1000", lambda p: p/1000)
                    for k, attr in dict(cos_phi="cosn", eff_pct="effic", i_lr_pu="aiaznshc", rx="rtoxshc").items():
                        field(k, typ, attr)
                    extra(typ, i_mode=0, i_optpn=1, i_trans=0,
                          sgn=row["p_mech_mw"]*1000/(row["cos_phi"]*row["eff_pct"]/100))
                    extra(obj, bustp="PQ", i_mot=1, iNoShcContr=0)
                else:
                    for k, attr in dict(sn_mva="sgn", cos_phi_n="cosn", xd2_pu="xdsss", ra_pu="rstr").items():
                        field(k, typ, attr)
                    for k, attr in (("ra_ohm", "rstr"), ("xd2_ohm", "xdsss")):
                        field(k, typ, attr+" ugn sgn", "标幺值×额定 kV²/MVA", lambda x,u,s: x*u*u/s)
                    read(typ, "xdss xl xqss")
                    extra(obj, i_mot=0)
            if section in ("sync_gens", "converters"):
                ref = bool(row.get("reference"))
                extra(obj, bustp="SL" if ref else "PV" if section == "sync_gens" else "PQ",
                      ip_ctrl=int(ref), phiini=0.)
                for k, attr in dict(p_mw="pgini", q_mvar="qgini", u_set_pu="usetp", reference="ip_ctrl").items():
                    if k in row:
                        if row[k] is None:
                            field(k, note="无调度值；参考源功率由潮流平衡，停备用时不出力")
                        else:
                            field(k, obj, attr)
                read(obj, "av_mode pgini qgini usetp")
                if section == "sync_gens":
                    net.inspect(obj, "Pmax_uc Pmin_uc PmaxInv PminInv pmaxratf isLimPmax", "operating_limits")
            if section == "converters":
                extra(obj, iShcModel=3, iNoShcContr=0, searchBlockTrf=0)
                v = net.get(m.obj[row["bus"]], "uknom")
                field("i_rated_ka", obj, "sgn bus1", "容量÷(√3×所接母线 kV)，按输入保留 6 位小数",
                      lambda s,_: round(s/(math.sqrt(3)*v),6))
                if row["k_limit"] is None:
                    field("k_limit", note="输入为空；未写限流和 IEC 电流，禁用短路。PF 对象默认值不作为输入")
                else:
                    field("k_limit", obj, "imax Ikss3PF", "完整法标幺限值；IEC 三相注入÷输入额定 kA",
                          lambda im,ik: im if same(ik/row["i_rated_ka"], im) else None)
                read(obj, "Kfactor IkPFmax IkPFmin r2shc x2shc r2iec x2iec")
                field("kind", note="能源类别保留在中立输入；统一用静态发电机")
                field("control", note="控制类别用于参考源资格；非参考恒 PQ，未模拟动态控制")
                field("neg_seq_injection", note="未请求负序注入；变流器在线仅算三相，未验证不平衡特性")
            if section == "switches":
                field("closed", obj, "on_off", "1 合，0 分", bool)
                if row["kind"] == "bus_bus":
                    field("kind", obj, "bus1 bus2", "母联两间隔", lambda a,b: "bus_bus" if a and b else None)
                else:
                    cub = switch_end(m, row)
                    field("bus", cub, "loc_name", "取开关所在间隔的父母线", lambda _: net.name(call(cub,"GetParent")))
                    field("element", cub, "obj_id", "取间隔所接对象名", lambda v: v[1])
                    field("kind", cub, "obj_id", "按被接元件类及端口核对",
                          lambda v: {"ElmSym":"gen","ElmLne":"line","ElmTr2":"trafo"}[v[0]])
                    extra(obj, iEarth=0)
    all_keys = {("network",d["id"],k) for k in neutral.METADATA}
    all_keys.update((s,x["name"],k) for s in neutral.SECTIONS for x in d[s] for k in x)
    all_keys.update((s,n,k) for s in neutral.TYPES for n,x in d[s].items() for k in x)
    check(seen == all_keys, "未登记的输入字段："+str(sorted(all_keys-seen)))
    emit("readback_summary", network=d["id"], fields=len(seen), checked=len(seen)-len(exemptions),
         annotations=exemptions, differences=[], relative_tolerance=1e-6)
