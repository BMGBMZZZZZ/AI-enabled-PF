"""逐对象核对建网原文、跨进程存储值和中立文件。从实测的字段组合生成建模对应表。"""
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidate import OUT, ROOT, digest, dump, matches, neutral, read, require, unique, write

SECTIONS = neutral.SECTIONS + neutral.TYPES
CLASSES = dict(buses="ElmTerm", ext_grids="ElmXnet", trafos="ElmTr2", trafos3w="ElmTr3", lines="ElmLne",
               loads="ElmLod", motors="ElmAsm", shunts="ElmShnt", sync_gens="ElmSym", converters="ElmGenstat",
               line_types="TypLne", trafo_types="TypTr2", trafo3w_types="TypTr3")
GROUPS = ("radial", "station", "big", "island", "motor")
BUILD = [(1,""), (5,"build"), (5,"joint"), (6,"build")] + [(7,"build-"+g) for g in GROUPS]
REOPEN = [(7,""), (5,"")] + [(7,"island-checked" if g=="island" else g) for g in GROUPS]
ZERO = {"TypLne": "rline0 xline0 cline0", "TypTr2": "uk0tr ur0tr",
        "ElmXnet": "x0tx1 x0tx1min r0tx0 r0tx0min"}
NOTES = {
    ("network","id"): "建网加 AIPF_ 前缀；建网、重开、工作库和对象清单见 models.csv",
    ("network","f_hz"): "同时核对线路及双绕组 frnom、电动机与同步机 frequ；N11 为 60 Hz",
    ("buses","un_kv"): "线电压；线路 uline 取两端相同的额定电压",
    ("ext_grids","u_set_pu"): "参考节点 bustp=SL，phiini=0°",
    ("ext_grids","sk_min_mva"): "逐台显式写；最小 R/X 和零序同样显式写",
    ("lines","km"): "单回 nlnum=1",
    ("line_types","end_temp_c"): "IEC 最小方式 iopt_tdef=0；保留 tmax 和 alpha；末温效果见 SP-04",
    ("line_types","r1"): "20 °C 正序",
    ("trafo_types","vector"): "Dyn11 为 D/YN/11；YNd11 为 YN/D/11，另读 vecgrp",
    ("trafo_types","lv_neutral"): "solid：ignd_l=0、R=X=0；isolated：低压 D 侧 ignd_l=2，高压 YN 侧 ignd_h=0、R=X=0",
    ("trafo_types","ukr_pct"): "写入 pcutr=10×额定 MVA×百分数，单位 kW",
    ("trafo_types","tap_side"): "itapch=1，nntap0=0；固定档 ntrcn=0",
    ("trafo3w_types","vector"): "YNyn0d11 写 YN/YN/D，时钟 0/0/11，回读 YN0yn0d11",
    ("trafo3w_types","tap_side"): "oltc_h=1，n3tp0_h=0；固定档 ntrcn=0",
    ("trafos3w","lv"): "第三端；潮流 m:P:buslv、m:Q:buslv 以流入支路为正；见 SP-07 站网原文第 879 行",
    ("loads","p_mw"): "基线恒 PQ；工况乘 scale0，电动机不缩放",
    ("motors","name"): "实例经 typ_id 引用新建的 TYPE_<name>，i_mot=1、bustp=PQ、iNoShcContr=0",
    ("motors","un_kv"): "方案 A：模式 1 写 ugn→i_optpn=1→pgn→aiaznshc→rtoxshc，自洽后 i_mode=0→cosn→effic；逐步全读",
    ("motors","p_mech_mw"): "按机械功率×1000 写入；极对数、电路、转速与转矩占位量不用于起动或动态研究",
    ("motors","eff_pct"): "sgn=pgn/(cosn×effic/100)，类型容量 kVA",
    ("motors","i_lr_pu"): "i_trans=0；IEC 堵转倍数取 aiaznshc，区别于电路推导的 aiazn",
    ("motors","rx"): "IEC 堵转 R/X",
    ("shunts","q_mvar_rated"): "单组 ncapx=ncapa=1，tandc=0；实测流入电容器无功为负",
    ("sync_gens","name"): "经 typ_id 引用 TYPE_<name>，i_mot=0；同点多机由 ElmStactrl 联合恒压",
    ("sync_gens","xd2_pu"): "饱和次暂态电抗；保留 xdss 和其他未给的电路参数",
    ("sync_gens","reference"): "先写 bustp=PV，再写 ip_ctrl=1 确认 SL；非参考 PV",
    ("converters","reference"): "参考机先设 PV、再置 ip_ctrl=1 转 SL；非参考 PQ",
    ("converters","k_limit"): "iShcModel=3，imax=k_limit，Ikss3PF=k_limit×输入额定 kA；缺失时两项均不写且拒绝短路",
    ("converters","i_rated_ka"): "反算只核对基准，IEC 电流按输入的六位小数计算",
    ("switches","closed"): "分闸与元件停运分列；端口开关安装在所属间隔内",
}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",",":"), allow_nan=False)


def by_project(sources):
    result = defaultdict(list)
    for n, stage in sources:
        active = None
        for r in read(n,stage):
            if r["event"]=="context":
                cls,name = r["project"]
                require(active is None and cls=="IntPrj" and name.startswith("AIPF_")
                        and r["scenario"] is None, "工程身份异常："+r["ref"])
                active = name.removeprefix("AIPF_")
            if active:
                result[active].append(r)
            if r["event"]=="deactivated":
                require(r["project"]=="AIPF_"+active,"停用工程错位")
                active = None
        require(active is None, "未停用工程")
    require(set(result)=={p.stem for p in neutral.NETWORKS.values()}, "工程清单不全")
    return result


def class_for(section,row):
    if section=="switches":
        return "ElmCoup" if row["kind"]=="bus_bus" else "StaSwitch"
    return CLASSES[section]


def objects(d):
    for s in SECTIONS:
        for name,row in (d[s].items() if s in neutral.TYPES else ((x["name"],x) for x in d[s])):
            yield s,name,row


def check_inventory(d,build,opened,ports):
    original = [r for r in build if r["event"]=="inventory"][-1]
    current, = [r for r in opened if r["event"]=="inventory"]
    require(original["pid"]!=current["pid"] and original["paths"]==current["paths"]
            and current["reciprocal"] and original["reciprocal"] and current["scenario"] is None,
            "两进程路径、场景或端口不符："+d["id"])
    paths = current["paths"]
    require(len(paths)==len(set(paths.values())) and
            all(("\\AIPF_"+d["id"]+".IntPrj\\") in p for p in paths.values()), "非本工程或路径重复")
    expected = {n:class_for(s,row) for s,n,row in objects(d)}
    for section,cls in (("motors","TypAsmo"),("sync_gens","TypSym")):
        expected.update({"TYPE_"+x["name"]:cls for x in d[section]})
    if len(d["sync_gens"])>1:
        expected["AIPF_VCTRL"] = "ElmStactrl"
    types = sum(c.startswith("Typ") for c in expected.values())
    require((current["types"],current["elements"])==(types,len(expected)-types),"模型分类清单不同")
    related = Counter(c for c in expected.values() if c.startswith("Elm") and c!="ElmStactrl")
    require(current["relevant"]==related,"关联对象不全")
    for r in build:
        if r["event"]=="object":
            require(r["requested"]==r["readback"],"创建对象身份不符")
        if r["event"]!="port":
            continue
        name = r["element"].split("\\")[-1].rsplit(".",1)[0]
        bus = r["bus"].split("\\")[-1].removesuffix(".ElmTerm")
        label = name+"_"+r["port"]
        require(r["reciprocal"] and r["element"]==paths[name] and r["bus"]==paths[bus]
                and paths[label]==r["cubicle"]==paths[bus]+"\\"+label+".StaCubic", "间隔证据不符："+r["ref"])
        expected[label] = "StaCubic"
        ports.append(dict(network=d["id"],element=name,pf_class=expected[name],port=r["port"],
                          bus=bus,cubicle=label,build_ref=r["ref"],inventory_ref=current["ref"]))
    require(current["cubicles"]==len(ports)==len(unique(ports,"element port")), "重复或漏列端口")
    require(set(paths)==set(expected)|{"case","grid","lf","sc"} and
            all(paths[k].endswith("\\"+k+"."+c) for k,c in expected.items()), "对象路径不符")
    require(all(paths[k].endswith("."+c) for k,c in
                (("case","IntCase"),("grid","ElmNet"),("lf","ComLdf"),("sc","ComShc"))), "命令或上下文有误")
    for x in d["switches"]:
        if x["kind"]!="bus_bus":
            cub, = [p["cubicle"] for p in ports if p["bus"]==x["bus"] and p["element"]==x["element"]]
            require(paths[x["name"]].rsplit("\\",1)[0]==paths[cub],"开关安装位置错误")
    return original,current


def read_values(opened):
    stored = {}
    for r in opened:
        if r["event"] not in ("stored","joint_control"):
            continue
        for attr,item in r["fields"].items():
            key = (*r["obj"],attr)
            require(key not in stored and item is not None, "存储值重复或缺失："+r["ref"])
            stored[key] = dict(**item,ref=r["ref"])
    return stored


def writes(d,build,opened,inv,stored,placement):
    """跨进程原值和联动变化分开审核。机型引用在 inventory 中检查对象相等性。"""
    rows,attrs = [],{}
    for r in build:
        if r["event"]!="write":
            continue
        cls,name = r["obj"]
        attr = r["key"]
        key = cls,name,attr
        require(key not in attrs and r["pid"]!=inv["pid"] and r["matches"] and
                matches(r["readback"],r["requested"]), "重复写入或写入未核对："+r["ref"])
        if "write" in r:
            require(r["write"]["end_ms"]<=r["read"]["start_ms"], "写后回读时序异常")
        attrs[key] = r
        how = "原值"
        actual = stored.get(key)
        if attr=="typ_id" and cls in ("ElmSym","ElmAsm"):
            kind = "TypSym" if cls=="ElmSym" else "TypAsmo"
            target = "TYPE_"+name
            require(r["readback"]==[kind,target] and inv["paths"][target].endswith("."+kind),"独立机型不符")
            how = "盘点核对类型对象引用"
            actual = dict(value=r["readback"],ref=inv["ref"])
        elif cls=="TypTr3" and attr=="n3tp0_h":
            require(placement["obj"]==r["obj"],"补测类型不符")
            actual = dict(**placement["fields"][attr],ref=placement["ref"])
            how = "另进程补读"
        require(actual is not None,"缺少复查："+r["ref"])
        require(type(r["readback"]) is type(actual["value"]) and
                (how=="盘点核对类型对象引用" or
                 all(r[k]==actual[k] for k in ("unit","description"))), "重开属性类型、单位或说明不同："+r["ref"])
        if r["readback"]!=actual["value"]:
            related = attrs.get((cls,name,"ip_ctrl"))
            # ip_ctrl 按现场顺序在 bustp 之后才写入；在完整日志中查找。
            require(related is None and cls in ("ElmSym","ElmGenstat") and attr=="bustp"
                    and r["readback"]=="PV" and actual["value"]=="SL"
                    and stored[cls,name,"ip_ctrl"]["value"]==1
                    and any(q["event"]=="write" and q["obj"]==r["obj"] and q["key"]=="ip_ctrl" and
                            q["line"]>r["line"] and q["readback"]==1 for q in build), "出现未知联动："+r["ref"])
            how = "随后 ip_ctrl=1 联动为 SL"
        rows.append(dict(network=d["id"],pf_class=cls,object=name,attribute=attr,unit=r["unit"].strip(),
                         requested=compact(r["requested"]),readback=compact(r["readback"]),write_ref=r["ref"],
                         reopened=compact(actual["value"]),method=how,reopen_ref=actual["ref"]))
    return rows,attrs


def unpack(d,r,item,paths,stored):
    """从原始存储字段重新做单位和枚举换算，再与现场比较记录、中立输入三方对照。"""
    section,n,k,cls = (r[x] for x in ("section","name","field","cls"))
    obj = n
    if cls=="IntPrj":
        obj = "AIPF_"+d["id"]
    if cls=="ElmNet":
        obj = paths["grid"].split("\\")[-1].rsplit(".",1)[0]
    if cls in ("TypSym","TypAsmo"):
        obj = "TYPE_"+n
    if cls=="ElmTr2" and section=="trafo_types":
        obj = next(x["name"] for x in d["trafos"] if x["type"]==n)
    if cls=="StaCubic":
        obj = paths[n].split("\\")[-2].removesuffix(".StaCubic")
    samples = [stored[cls,obj,a] for a in r["attributes"].split()]
    raw = [x["value"] for x in samples]
    require(compact(raw)==compact(r["raw"]) and [x["unit"] for x in samples]==r["units"],
            "原始存储值或单位错位："+r["ref"])
    v = raw[0]
    if cls=="IntPrj":
        v = v.removeprefix("AIPF_")
    elif cls=="StaCubic":
        if k=="bus":
            v = paths[obj].split("\\")[-2].removesuffix(".ElmTerm")
        elif k=="element":
            v = v[1]
        else:
            v = {"ElmSym":"gen","ElmTr2":"trafo","ElmLne":"line"}[v[0]]
    elif k in ("bus","hv","mv","lv","frm","to","element"):
        require(v[0]=="StaCubic" and v[1]==n+"_"+r["attributes"],"端口引用不符")
        v = paths[v[1]].split("\\")[-2].removesuffix(".ElmTerm")
    elif k=="type":
        require(paths[v[1]].endswith("."+v[0]),"类型身份不符")
        v = v[1]
    elif k=="kind":
        if cls=="TypLne":
            v = {"cab":"cable","ohl":"overhead"}[v]
        elif cls=="ElmCoup":
            require([t[0] for t in raw]==["StaCubic","StaCubic"],"母联缺间隔")
            v = "bus_bus"
        elif cls=="ElmShnt":
            v = {2:"capacitor"}[v]
    elif k=="closed":
        require(type(v) is int and v in (0,1) and r["attributes"]=="on_off" and cls in ("ElmCoup","StaSwitch"),
                "开关状态枚举不符："+r["ref"])
        v = {0:False,1:True}[v]
    elif k in ("c0_nf","c1_nf"):
        v *= 1000
    elif k=="p_mech_mw":
        v /= 1000
    elif k in ("ra_ohm","xd2_ohm"):
        v = v*raw[1]*raw[1]/raw[2]
    elif k=="i_rated_ka":
        if cls=="TypLne":
            require(v==raw[1],"室内外额定值不同")
        else:
            kv = stored["ElmTerm",item["bus"],"uknom"]["value"]
            v = round(v/(math.sqrt(3)*kv),6)
    elif k=="k_limit":
        require(matches(raw[1],v*item["i_rated_ka"]),"变流器电流基准不符")
    elif k=="vector":
        v = v+raw[1].lower()+str(int(raw[2])) if cls=="TypTr2" else (
            v+str(int(raw[3]))+raw[1].lower()+str(int(raw[4]))+raw[2].lower()+str(int(raw[5])))
        require(v==raw[-1],"矢量组合成结果不符")
        v = v.replace("YN0","YN",1)
    elif k=="tap_side":
        v = {("TypTr2",0):"hv",("TypTr3",1):"hv"}[cls,v]
    elif k=="lv_neutral":
        v = {(0,0,0,0):"solid",(0,2,0,0):"isolated"}[tuple(raw)]
    elif k=="ukr_pct":
        v /= 10*raw[1]
    elif k.startswith("ukr_"):
        v /= 10*min(raw[1],raw[2])
        require(matches(raw[3],v),"三绕组百分量核对失败")
    require(type(v) is type(r["actual"]) and v==r["actual"],"重建结果与现场换算不同："+r["ref"])
    return v,";".join(dict.fromkeys(x["ref"] for x in samples))


def field_rows(d,opened,inv,stored):
    meta = {("network",d["id"],k):d for k in neutral.METADATA}
    meta.update({(s,n,k):row for s,n,row in objects(d) for k in row})
    by_key = unique([r for r in opened if r["event"] in ("comparison","annotation")],"section name field")
    summary, = [r for r in opened if r["event"]=="readback_summary"]
    require(set(meta)==set(by_key) and summary["fields"]==len(meta) and not summary["differences"] and
            summary["relative_tolerance"]==1e-6,"输入字段覆盖不全")
    notes = []
    rows = []
    for (s,n,k),item in meta.items():
        r = by_key[s,n,k]
        a = r["event"]=="annotation"
        recorded = r["value" if a else "expected"]
        require(r["network"]==d["id"] and type(recorded) is type(item[k]) and recorded==item[k],
                "输入错位："+r["ref"])
        value,raw_ref = None,""
        if a:
            require((s=="network" and k not in ("id","f_hz")) or item[k] is None or
                    (s=="converters" and k in ("control","kind","neg_seq_injection")) or
                    (s,k)==("trafo3w_types","uk_base"),"不能豁免该字段："+r["ref"])
            notes.append((s,n,k))
        else:
            value,raw_ref = unpack(d,r,item,inv["paths"],stored)
            if k=="reference":
                # 中立文件用布尔值，现场的比较行在 actual 中保留 ip_ctrl 原始整数。
                require(s in ("sync_gens","converters") and r["cls"]==CLASSES[s] and r["attributes"]=="ip_ctrl"
                        and type(item[k]) is bool and type(value) is int and value in (0,1),
                        "参考源标志或枚举不符："+r["ref"])
                target = int(item[k])
            else:
                target = float(item[k]) if type(value) is float and type(item[k]) in (int,float) else item[k]
            require(r["matches"] is True and matches(value,target),"字段独立复核失败："+r["ref"])
        rows.append(dict(network=d["id"],section=s,name=n,field=k,expected=compact(item[k]),
                         pf_class=r.get("cls",""),attributes=r.get("attributes",""),
                         units=";".join(x.strip() for x in r.get("units",[])),raw="" if a else compact(r["raw"]),
                         actual="" if a else compact(value),result="注释" if a else "相符",
                         conversion=r.get("note",r.get("conversion")),ref=r["ref"],stored_ref=raw_ref))
    require(sorted(notes)==sorted(map(tuple,summary["annotations"])) and
            summary["checked"]==len(rows)-len(notes),"汇总与原始行不符")
    return rows,summary


def critical(d,attrs,stored):
    """显式检查每台外网和每台变压器，避免共享类型掩盖某个实例的接地设置。"""
    checks = []

    def verify(cls,n,key,target,topic):
        r = attrs[cls,n,key]
        readback = stored[cls,n,key]
        require(matches(r["requested"],float(target)) and matches(readback["value"],float(target)),
                "未显式设置："+n+"."+key)
        checks.append(dict(network=d["id"],topic=topic,pf_class=cls,object=n,attribute=key,expected=target,
                           requested=r["requested"],immediate=r["readback"],stored=readback["value"],
                           unit=readback["unit"].strip(),write_ref=r["ref"],reopen_ref=readback["ref"]))
    for x in d["ext_grids"]:
        for attr,field in zip((ZERO["ElmXnet"]+" snssmin rntxnmin").split(),
                              "x0x1_max x0x1_min r0x0_max r0x0_min sk_min_mva rx_min".split(),strict=True):
            verify("ElmXnet",x["name"],attr,x[field],"外网零序" if attr in ZERO["ElmXnet"].split() else "最小外网")
    for n,t in d["line_types"].items():
        for key,v in zip(ZERO["TypLne"].split(),(t["r0"],t["x0"],t["c0_nf"]/1000),strict=True):
            verify("TypLne",n,key,v,"线路零序")
        verify("TypLne",n,"rtemp",t["end_temp_c"],"末温")
        require(not any(("TypLne",n,k) in attrs for k in ("alpha","tmax")), "默认温度参数被写入")
    for n,t in d["trafo_types"].items():
        for key,v in zip(ZERO["TypTr2"].split(),(t["uk0_pct"],t["ukr0_pct"]),strict=True):
            verify("TypTr2",n,key,v,"双绕组零序")
    for x in d["trafos"]:
        t = d["trafo_types"][x["type"]]
        low = t["lv_neutral"]=="solid"
        values = dict(iintgnd=0,ignd_l=0 if low else 2)
        values.update(dict(re0tr_l=0,xe0tr_l=0) if low else dict(ignd_h=0,re0tr_h=0,xe0tr_h=0))
        for k,v in values.items():
            verify("ElmTr2",x["name"],k,v,"中性点")
    for x in d["converters"]:
        keys = [("ElmGenstat",x["name"],k) for k in ("imax","Ikss3PF")]
        if x["k_limit"] is None:
            require(not any(k in attrs for k in keys),"对缺失限流赋值")
        else:
            for key,factor in zip(keys,(1,x["i_rated_ka"])):
                verify(*key,x["k_limit"]*factor,"变流器限流")
    return checks


def mapping(fields,objects_by_section):
    mapped = []

    def add(s,k,cls,keys,conversion,refs,note):
        require(refs and conversion,"缺少证据或换算说明")
        mapped.append(dict(json_section=s,json_field=k,pf_class=cls,pf_attribute=keys,conversion=conversion,
                           evidence_ref="；".join(dict.fromkeys(refs)),note=note))
    variants = defaultdict(lambda:defaultdict(list))
    for x in fields:
        variants[x["section"],x["field"]][x["pf_class"],x["attributes"],x["conversion"],x["units"]].append(x)
    for s in ("network",*SECTIONS):
        if s!="network":
            for cls,ref in sorted(objects_by_section[s].items()):
                action = "字典键作类型名" if s in neutral.TYPES else "按数组逐个建对象，保留中立标识"
                note = {"StaSwitch":"端口开关；父级为 StaCubic","ElmCoup":"母联，两个间隔"}.get(cls,"对象总表见 models.csv")
                add("network",s,cls,"loc_name",action,[ref],note)
        for (section,k),cases in variants.items():
            if s!=section:
                continue
            for (cls,attrs,conv,units),samples in cases.items():
                refs = [samples[0]["ref"]]
                if k in ("vector","lv_neutral","kind","reference"):
                    for val in sorted({x["expected"] for x in samples}):
                        refs.append(next(x["ref"] for x in samples if x["expected"]==val))
                if k=="reference":
                    conv = "true→1，false→0；回读 ip_ctrl 整数"
                elif conv=="原值":
                    conv = (units+" " if units else "")+"原值"
                note = NOTES.get((s,k),"")
                if cls=="TypTr3" and k.startswith("ukr_"):
                    note = "写入铜损=10×本对较小额定 MVA×百分数；h/m/l 后缀对应高中/中低/高低"
                if s=="switches":
                    note = ("母联；" if cls=="ElmCoup" else "端口开关；")+note
                if not cls:
                    note = "不作 PF 属性实测；"+note
                add(s,k,cls,attrs,conv,refs,note.rstrip("；"))
    required = set(variants)|{("network",s) for s in SECTIONS}
    require({(x["json_section"],x["json_field"]) for x in mapped}==required,"映射表漏行")
    write(ROOT/"modelling-map.csv",mapped)
    return len(required),len(mapped)


def run():
    neutral.inputs()
    build,checks = by_project(BUILD),by_project(REOPEN)
    placement, = [r for r in read(7,"angles") if r["event"]=="tap_placement"]
    inventories,ports,fields,entries,keys = [],[],[],[],[]
    by_section = defaultdict(dict)
    for code in neutral.NETWORKS:
        d = neutral.network(code)
        name = d["id"]
        b,a = build[name],checks[name]
        per_port = []
        first,inv = check_inventory(d,b,a,per_port)
        stored = read_values(a)
        values,attrs = writes(d,b,a,inv,stored,placement)
        detail,summary = field_rows(d,a,inv,stored)
        required = critical(d,attrs,stored)
        for s,n,x in objects(d):
            by_section[s].setdefault(class_for(s,x),inv["ref"])
        inventories.append(dict(network=name,project="AIPF_"+name,hz=d["f_hz"],elements=inv["elements"],
            types=inv["types"],cubicles=len(per_port),writes=len(values),checked=summary["checked"],
            annotations=len(summary["annotations"]),differences=len(summary["differences"]),critical=len(required),
            build_inventory=first["ref"],reopen_inventory=inv["ref"],comparison=summary["ref"],
            input_sha256_lf=digest(neutral.NETWORKS[code])))
        ports.extend(per_port)
        fields.extend(detail)
        entries.extend(values)
        keys.extend(required)
    signatures,rows = mapping(fields,by_section)
    for label,records in (("models",inventories),("ports",ports),("field-checks",fields),
                          ("model-writes",entries),("critical-fields",keys)):
        write(OUT/(label+".csv"),records)
    stats = dict(networks=len(inventories),json_paths=signatures,mapping_rows=rows,
                 **{k:sum(x[k] for x in inventories) for k in
                    ("elements","types","cubicles","writes","checked","annotations","differences","critical")},
                 write_checks=Counter(x["method"] for x in entries),critical_groups=Counter(x["topic"] for x in keys),
                 external_grids=sum(x["attribute"]=="snssmin" for x in keys),
                 conductor_end_temp_c=Counter(str(x["expected"]) for x in keys if x["attribute"]=="rtemp"))
    dump(OUT/"models.json",stats)
    print(stats)


if __name__=="__main__":
    run()
