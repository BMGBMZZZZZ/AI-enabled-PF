"""从 T01 实际逐项盘点、写入和测量生成事实。保留首批编号，按类及属性去重。"""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence import dump, read_csv
from neutral import require
from records import logfile, raw, read, write
ROOT = Path(__file__).resolve().parents[1]
CHECK = "spikes/SP-01/output-verify-fields.txt:"


def verify_inventory():
    """对齐首次 worker 盘点和独立工程重读；保留原归档失败状态和未检出的候选。"""
    first,second = raw(logfile(1,"fields")),read(1,"verify-fields")
    require(first[-1]["event"]=="halt" and first[0]["pid"]!=second[0]["pid"] and
            not any(r["event"] in ("write","solve","measurement") for r in second),"补测范围不同")
    def by_key(rows):
        return {(r["obj"][0],k):(f,r["ref"]) for r in rows if r["event"]=="fields" for k,f in r["fields"].items()}
    a,b = by_key(first),by_key(second)
    require(a.keys()==b.keys() and len(a)==134,"补测对象或候选不同")
    rows = []
    for pair,(f,ref) in a.items():
        g,other = b[pair]
        require(f==g,"默认值、单位、说明或可见性变化："+str(pair))
        rows.append(dict(pf_class=pair[0],pf_name=pair[1],found=f is not None,identical=f==g,
                         default_value=text(f["value"]) if f is not None else "",
                         unit=f["unit"].strip() if f is not None else "",first_ref=ref,repeat_ref=other))
    missing = [r["pf_class"]+"."+r["pf_name"] for r in rows if not r["found"]]
    require(missing==["TypTr2.urtr"],"未检出候选不同")
    write(ROOT/"ft/FT-T01-001/output/defaults-repeat.csv",rows)
    return dict(classes=len({c for c,k in a}),candidates=len(rows),present=len(rows)-len(missing),
                missing=missing,changed=sum(not r["identical"] for r in rows),
                first_status=first[-1]["event"],repeat_status=second[-1]["event"])


def rows():
    files = ["SP-01/output-fields.txt", "SP-01/output-enums.txt", "SP-01/output-motor.txt"]
    files.append("SP-01/output-motor2.txt")
    files.extend(f"SP-{n:02}/output.txt" for n in range(1, 5))
    for name in files:
        source = ROOT / "spikes" / name
        if not source.is_file():
            continue
        for i, line in enumerate(source.read_text(encoding="utf8").splitlines(), 1):
            yield json.loads(line), f"spikes/{name}:{i}"


def collect():
    seen = {}

    def add(cls, key, subject, value, unit, ref, default=False):
        entry = seen.setdefault((cls, key), dict(subject=subject or key, unit=unit.strip(), default="",
                                                  refs=[], values=[]))
        if default:
            entry["default"] = str(value)
        if isinstance(value, list):
            value = value[0]
        if len(entry["values"]) < 14 and str(value) not in entry["values"]:
            entry["values"].append(str(value))
            entry["refs"].append(ref)

    for row, ref in rows():
        event = row["event"]
        if event == "object":
            cls, name = row["readback"]
            add(cls, "loc_name", "创建并核对类、名称", name, "", ref)
        if event == "command":
            cls, name = row["identity"]
            add(cls, "loc_name", "算例命令", name, "", ref)
        if event == "port" and row["reciprocal"]:
            add("StaCubic", "obj_id", "端口反向引用", row["element"].split(".")[-1], "", ref)
        if event == "write":
            action = "专项观察" if "output-motor" in ref else "暂停"
            value = row["readback"] if row["matches"] else f"写入 {row['requested']} 回读 {row['readback']}（不符，{action}）"
            add(row["obj"][0], row["key"], row["description"], value, row["unit"], ref)
        if event == "motor_readback":
            for key, value in row["values"].items():
                add("TypAsmo", key, key, value, "", ref)
        if event == "candidate" and row["eligible"]:
            add("TypAsmo", "i_mode", "输入模式", "模式1起写，模式0收尾：" + "→".join(row["order"]), "", ref)
        if event == "placeholders":
            for key in row["keys"]:
                add("TypAsmo", key, key, "默认电路占位量；不可用于起动或动态仿真", "", ref)
        if event == "contribution":
            add("ComShc", "iopt_mot", "异步电机", f"0 时电机贡献 {row['motor_a']:.6f} A", "", ref)
        if event == "energized":
            add("ElmTerm", "IsEnergized", "拓扑带电状态", row["status"], "", ref)
        if event == "inventory":
            for name in ("case", "grid", "lf", "sc"):
                obj, cls = row["paths"][name].rsplit("\\", 1)[1].rsplit(".", 1)
                add(cls, "loc_name", "工程内对象名称", obj, "", ref)
        if event == "fault" and "fault_id" in row:
            add("ComShc", "GetFaultType", "实际故障编号", row["fault_id"], "", ref)
        if "fields" in row and "obj" in row:
            for key, item in row["fields"].items():
                if item is not None:
                    add(row["obj"][0], key, item["description"], item["value"], item["unit"], ref,
                         "output-fields.txt" in ref or (event == "motor_initial" and row["obj"][1] == "AIPF_default"))
    if (ROOT/"ft/FT-T01-004/output/temperature.csv").is_file():
        temp = "ft/FT-T01-004/output/temperature.csv:2-3"
        add("TypLne", "rtemp", "", "C02 最小：架空线 200、电缆 250；由故障点电阻差复核", "", temp)
        add("TypLne", "alpha", "", "保留默认值；本次 IEC 最小实测等效系数约 0.004/K", "", temp)
        add("ComShc", "iopt_tdef", "", "0 时上述两条路径电阻与类型末温相符", "", temp)
        add("ComShc", "i_lvtol", "", "10% 且标准模式，LV1 三相反算 cmax≈1.10、cmin≈0.90",
            "", "ft/FT-T01-004/output/impedance.csv:5-9")
        add("ComShc", "i_lvtol", "", "SP-04 恢复回读 6%，未按 6% 求解", "", "spikes/SP-04/output.txt:390-397")
        add("ComShc", "iMotor4Min", "", "0 时 C02 F2A 三相电机馈入为零", "", "spikes/SP-04/output.txt:244")
        add("ElmTerm", "m:Skss:A", "", "单相接地 A 相值；保留 PF 口径，未作三相换算", "",
            "spikes/SP-04/output.txt:122-124")
    return seen


G2 = {
    ("ElmTerm","b:ipat"): ("F-117","lf_bus.island","当次有效潮流的隔离区索引；N09 离网时 B33=1、M11=2。按成员核对，编号不跨工况复用",
                           "SP-05/output.txt:217;SP-05/output.txt:597;SP-07/output-island-checked.txt:401-413;SP-07/output-island-checked.txt:496-508"),
    ("ElmTr3","buslv"): ("F-129","lf_branch.third_bus","bushv、busmv、buslv 依次经间隔连接 B110、B35、B10，第三端为低压侧",
                         "SP-07/output-build-station.txt:321-328;SP-07/output-station.txt:672-677;SP-07/output-station.txt:880"),
    ("ElmTr3","m:P:buslv"): ("F-130","lf_branch.p_third_mw","从 B10 流入三绕组为正；三端有功之和等于有功损耗",
                             "SP-07/output-station.txt:879-880"),
    ("ElmTr3","m:Q:buslv"): ("F-131","lf_branch.q_third_mvar","从 B10 流入三绕组为正；符号独立于有功",
                             "SP-07/output-station.txt:879-880"),
}
G1 = [
    ("ComLdf","iopt_at","0→1，同时启用设备调压；B10 从 1.06635415 降至 1.03832877 p.u.","output.txt:301-347"),
    ("ElmTr2","ntrcn t2ldc usetp usp_low usp_up imldc i_cont i_rem","T1 联合设置；以基线减 0.02 p.u. 作目标，保持带宽和原调节位置","output.txt:265-314"),
    ("ElmTr2","nntap c:nntap m:nntap","输入档 −1 不变，实际档 −1→0，复原后回到 −1","output.txt:300-394"),
    ("ComLdf","iopt_pq","0→1，配合负荷类型；三台有功和无功随各自母线电压平方变化","output.txt:396-451"),
    ("ElmLod","typ_id","三台负荷临时关联同一个电压平方特性的类型，试后逐台解除引用并删除类型","output.txt:396-465"),
    ("TypLod","aP bP aQ bQ kpu kqu","四个系数设为 0，两个指数为 2；按原设定及端电压复算","output.txt:397-451"),
    ("ComLdf","itrlx","限次观察：25→1；返回 1，有效标志为 0，未读电气量，复原为 25；拒收该进程","output-limit.txt:295-307"),
    ("ComLdf","errlf allowedBusErrMv allowedBusErrLv erreq","四项同时收紧至 1/100，潮流迭代末序号 2→3；已复原","output-tight.txt:267-353"),
    ("ElmShnt","qcapn ushnm ncapx ncapa shtype m:Q:bus1","CAP1 在 10 kV 额定 1.2 Mvar，实测流入无功 −1.36453341 Mvar，符合电压平方关系","output.txt:296-301"),
]
DETAILS = {
    ("TypSym","xdsss"): ("输入 xd2_pu 对应饱和值，普通 xdss 未作替代","SP-05/output-enums-sat.txt:39-41"),
    ("ElmSym","c:Pmax"): ("DG_A 实发 2.36500918 MW 超过 2.00000003 MW；Pmax_uc 单独不能表明上限","SP-07/output-rating.txt:382-384"),
    ("ElmGenstat","imax"): ("完整法限值与端口总电流需分开看；缺少限流数据不借用默认值","SP-07/output-radial.txt:927"),
    ("ElmGenstat","Ikss3PF"): ("k_limit 乘输入额定 kA；N03X 的 PV1 未写入，短路被拦截","SP-07/output-radial.txt:1126"),
    ("ElmTerm","m:upref"): ("N05 与单算潮流幅值不一致，需联合检查变流器正序电压降","SP-05/output-injection.txt:262-272"),
    ("ElmGenstat","c:di1ss"): ("附加电流馈入与总电流不同，LD1 故障时 PV1 端观测到越限","SP-05/output-injection.txt:285-299"),
    ("ElmTerm","m:Skss:B"): ("两相故障选 B，相容量为 √3·Un·I″k 的三分之一","SP-07/output-station.txt:351-352"),
    ("ComPfdimport","g_target"): ("所指目标在现场做对象相等校验，公开记录已去敏","SP-08/output-load.txt:29"),
    ("ComPfdexport","versionVersion"): ("新建命令返回空列表，单位返回 null；未用作版本选择或数值计算","SP-08/output-fields.txt:35"),
}


def text(v):
    if isinstance(v,str) and v:
        return v
    return json.dumps(v,ensure_ascii=False,separators=(",",":"),allow_nan=False)


def proof_lines(ref,origins):
    path,interval = ref.rsplit(":",1)
    match = re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?",interval)
    require(path in origins and match,"未知引用："+ref)
    status,count = origins[path]
    start = int(match[1])
    end = int(match[2] or match[1])
    require(1<=start<=end<=count,"越界引用："+ref)
    return status,[path+":"+str(i) for i in range(start,end+1)]


def extended():
    samples = defaultdict(dict)
    defaults = {}
    units,subjects = {},{}
    refs = {}
    needed = defaultdict(set)
    origins,initial = {},defaultdict(dict)
    counted = Counter()
    direct = defaultdict(set)
    for name in ("temperature","impedance"):
        p = ROOT/"ft/FT-T01-004/output"/(name+".csv")
        origins[p.relative_to(ROOT).as_posix()] = "derived",len(read_csv(p))+1

    def add(cls,key,v,subject,unit,r,default=False):
        pair = cls,key
        if unit and unit.strip():
            require(units.setdefault(pair,unit.strip())==unit.strip(),"同一属性的单位变化："+str(pair))
        subjects.setdefault(pair,subject or key)
        reference = r["ref"]
        direct[pair].add(reference)
        if default:
            defaults[pair] = (text(v),reference)
        # 限制表格宽度。完整取数仍在逐次现场记录中；新建、写后和结果各保留例子。
        event = r["event"]
        tag = "write" if event=="write" else "read"
        recorded = samples[pair].setdefault(tag,{})
        if len(recorded)<5:
            recorded.setdefault(text(v),reference)
        if event=="write":
            needed["writes"].add(pair)
        elif event=="measurement":
            needed["measurements"].add(pair)
        elif event in ("heat_fields","ground_fields"):
            needed[event].add(pair)

    # 在 F-673 后追加来路试验新见的通道，避免改动已经引用的编号及原有样本次序。
    probe = "spikes/SP-07/output-feeders.txt"
    ground = "spikes/SP-07/output-ground.txt"
    for p in sorted((ROOT/"spikes").glob("SP-*/output*.txt"),key=lambda x:(x==ROOT/ground,x==ROOT/probe,x)):
        rows = raw(p)
        status = rows[-1]["event"]
        require(status in ("complete","halt"),"现场记录未结束")
        origins[p.relative_to(ROOT).as_posix()] = status,len(rows)
        fresh_inventory = p.name in ("output-fields.txt","output-verify-fields.txt")
        for r in rows:
            if r["event"]=="archive_field":
                initial[r["cls"],r["key"]][r["ref"]] = text(r["value"])
            if (r["event"]=="fields" and fresh_inventory) or r["event"]=="motor_initial":
                for k,f in r["fields"].items():
                    if f is not None:
                        initial[r["obj"][0],k][r["ref"]] = text(f["value"])
        if rows[-1]["event"]!="complete":
            # 首轮历史证据仍由 collect() 保留，限次失败只在已有的 itrlx 行中追加负向观察。
            continue
        paths = {}
        for r in rows:
            e = r["event"]
            if e=="inventory":
                paths = r["paths"]
                for name in ("case","grid","lf","sc"):
                    obj,cls = paths[name].rsplit("\\",1)[-1].rsplit(".",1)
                    add(cls,"loc_name",obj,"工程内对象名称","",r)
            if e=="energized":
                add("ElmTerm","IsEnergized",r["status"],"拓扑带电状态","",r)
            if e=="state":
                for n,fields in r["values"].items():
                    cls = paths[n].rsplit(".",1)[-1]
                    needed["state"].update((cls,k) for k in fields)
            if e=="options":
                needed["options"].update((r["command"][0],k) for k in r["current"])
            if e=="object":
                cls,name = r["readback"]
                add(cls,"loc_name",name,"创建后回读名称","",r)
            if e=="command":
                cls,name = r["identity"]
                add(cls,"loc_name",name,"算例命令名称","",r)
            if e=="write":
                require(r["matches"],"完成批次有不符的写入")
                add(r["obj"][0],r["key"],r["readback"],r["description"],r["unit"],r)
            if "obj" in r and "fields" in r and e!="post_error":
                for k,t in r["fields"].items():
                    if t is not None:
                        fresh = (e=="fields" and fresh_inventory) or e=="motor_initial"
                        add(r["obj"][0],k,t["value"],t["description"],t["unit"],r,fresh)
            if e=="archive_field":
                add(r["cls"],r["key"],r["value"],r["description"],r["unit"],r,True)
            if e=="island":
                add("ElmTerm",r["key"],r["value"],r["description"],r["unit"],r)
                add("ElmTerm","GetRegion",r["region"],"同一端子另读区域编号；不要用它替代 b:ipat","",r)
            if e=="fault" and "fault_id" in r:
                add("ComShc","GetFaultType",r["fault_id"],"实际故障编号","",r)
            if e=="isolation_scope":
                add("Application","IsScenarioAttribute",r["scenario_attributes"],"当前工程运行方式属性归属","",r)
            if e=="clean_scenario":
                add("Application","SaveAsScenario",r["path"].split("\\")[-1],"干净基线，第二参数 0，创建后未激活","",r)
            if e=="scenario_active":
                add("IntScenario","Activate",r["rc"],"激活后检查当前运行方式","",r)
            if e=="scenario_discarded":
                add("IntScenario","Deactivate",r["rc"],"参数 0 丢弃改动，退出后无活动运行方式","",r)
            if e=="imported":
                add("ComPfdimport","GetImportedObjects",r["added"],"每次导入新增唯一工程，与集合差核对","",r)
            if e=="drawing":
                add("IntGrfnet","loc_name",r["diagram"].split("\\")[-1].split(".")[0],"布局生成的单线图名","",r)
            if e in ("layout_execute","archive_execute","export_graphic"):
                cls = {"layout_execute":"ComSgllayout","export_graphic":"ComWr"}.get(e,"ComPfd"+r.get("action",""))
                add(cls,"ExportGraphicTab" if e=="export_graphic" else "Execute",r["rc"],"执行返回值","",r)

    legacy = collect()
    original = read_csv(ROOT/"history/sp01-04/facts/pf2024-facts-additions.csv")
    require(list(legacy)==[(x["pf_class"],x["pf_name"]) for x in original] and len(legacy)==204,"首轮事实编号变化")
    extra = {k for k,v in direct.items() if v and all(ref.startswith(ground+":") for ref in v)}
    additions = {k for k,v in direct.items() if k not in extra and v and
                 all(ref.startswith((probe+":",ground+":")) for ref in v)}
    ordered = list(legacy)+list(G2)+sorted(samples.keys()-legacy.keys()-G2.keys()-additions-extra)
    require(len(ordered)==533 and len(additions)==38 and additions<=needed["heat_fields"],
            "分路测量改变了既有事实或漏项")
    ordered.extend(sorted(additions))
    require(len(ordered)==571 and len(extra)==52 and extra<=needed["ground_fields"],
            "单相补测改变了既有事实或漏项")
    ordered.extend(sorted(extra))
    require(len(ordered)==len(set(ordered)) and G2.keys()<=samples.keys(),"补充事实缺失或重复")
    final,audit = [],[]
    for i,pair in enumerate(ordered,141):
        cls,key = pair
        item = legacy.get(pair,{})
        old = pair in legacy
        subject = item.get("subject",subjects.get(pair,key))
        topic = "result" if key.startswith(("m:","c:","b:")) else "model"
        if cls.startswith("Com") or cls in ("Application","IntScenario","IntGrfnet","IntGrf"):
            topic = "operation"
        default = item.get("default","")
        if default=="None":
            default = "null"
        unit = units.get(pair,item.get("unit",""))
        vals = ["null" if v=="None" else v for v in item.get("values",[])]
        proof = list(item.get("refs",[]))
        if pair in defaults:
            v,ref = defaults[pair]
            if not default:
                default = v
            require(default==v,"新建默认值冲突："+str(pair))
            proof.append(ref)
        for tag in ("write","read"):
            for v,ref in samples.get(pair,{}).get(tag,{}).items():
                if v not in vals and len(vals)<(8 if old else 10):
                    vals.append(v)
                    proof.append(ref)
        notes = ["实测样本；内部模式"]
        if unit:
            notes.append(unit)
        if pair in additions:
            notes.append("IEC 三相故障；按端口取值，来路与共同等值见 SP-07/heat.md")
        if pair in extra:
            notes.append("IEC 单相接地；按实际母线侧、端口及相别取值，见 SP-07/ground.md")
        if pair in G2:
            prev,subject,meaning,references = G2[pair]
            notes.append("补 "+prev+"："+meaning)
            proof.extend("spikes/"+ref for ref in references.split(";"))
        if pair in DETAILS:
            note,ref = DETAILS[pair]
            notes.append(note)
            proof.append("spikes/"+ref)
        for c,keys,note,ref in G1:
            if cls==c and key in keys.split():
                notes.append("G1："+note)
                proof.append("spikes/SP-11/"+ref)
                if cls=="ElmShnt":
                    proof.append("spikes/SP-07/output-build-station.txt:133-137")
                if key=="itrlx" and "1" not in vals:
                    vals.append("1（限次失败）")
        require(vals and proof,"缺值或缺证据："+str(pair))
        fid = f"F-{i:03}"
        refs[pair] = fid
        # 旧版按值去重，历史盘点先读到同值会遮掉后续成功证据。每种写入另保留成功回读。
        new_evidence = not any(not ref.startswith(CHECK) for ref in direct[pair])
        for tag in ("write","read"):
            if samples.get(pair,{}).get(tag):
                proof.append(next(iter(samples[pair][tag].values())))
        proof = list(dict.fromkeys(proof))
        status = Counter()
        lines = set()
        for s in proof:
            parent,span = proof_lines(s,origins)
            status[parent]+=1
            counted[parent]+=1
            lines.update(span)
        success = sorted(direct[pair]&lines)
        require(success and status["complete"],"无成功批次的本字段记录："+fid)
        expected = initial.get(pair,{})
        require(set(expected.values())==({default} if default else set()),"新建值缺失或冲突："+fid)
        default_refs = [s for s in expected if s in lines]
        require(bool(default_refs)==bool(default),"新建值没有原文："+fid)
        default_refs.sort(key=lambda s:proof_lines(s,origins)[0]!="complete")
        default_source = proof_lines(default_refs[0],origins)[0] if default_refs else ""
        require(not default or default_source=="complete","默认值仅有历史记录："+fid)
        label = "mixed" if status["halt"] else "complete"
        if new_evidence:
            require(default_source=="complete" and status["halt"] and default_refs[0].startswith(CHECK),
                    "复查属性未找到新建值："+fid)
            notes.append("新建值已在独立工程重读；未验证写入或物理作用")
        if pair==("TypAsmo","cosn"):
            notes.append("含历史失败回读；正式写法见 SP-01 方案 A")
        audit.append(dict(fact_id=fid,pf_class=cls,pf_name=key,evidence_status=label,
                          complete_refs=status["complete"],halt_refs=status["halt"],derived_refs=status["derived"],
                          first_direct_complete=success[0] if success else "",default_status=default_source,
                          default_ref=default_refs[0] if default_refs else "",pf_default=default,
                          first_completed_in_repeat=new_evidence))
        final.append(dict(fact_id=fid,topic=topic if pair in samples else "N01",subject=subject,pf_class=cls,
                           pf_name=key,values="；".join(vals),pf_default=default,evidence="实测",
                           evidence_ref="；".join(proof),note="；".join(notes)))
    needed["model"] = {(x["pf_class"],k) for x in read_csv(ROOT/"modelling-map.csv") for k in x["pf_attribute"].split()}
    needed["construction"] = {(x["pf_class"],x["attribute"]) for x in read_csv(ROOT/"ft/FT-T01-007/output/model-writes.csv")}
    needed["G1"] = {(cls,k) for cls,keys,_,_ in G1 for k in keys.split()}
    needed["G2"] = set(G2)
    for name,keys in needed.items():
        require(not keys-refs.keys(),"增补事实漏列："+name+str(keys-refs.keys()))
        require(all(direct[pair] for pair in keys),"必要属性仅有历史记录："+name+str(keys-direct.keys()))
    require(DETAILS.keys()<=refs.keys(),"附注未对应到实测事实")
    require(set(initial)<=refs.keys(),"存在已盘点但未列入表的属性")
    summary = dict(total=len(final),first=final[0]["fact_id"],last=final[-1]["fact_id"],legacy=len(legacy),
                   distinct_classes=len({c for c,k in ordered}),covered={k:len(v) for k,v in needed.items()},
                   evidence_status=Counter(x["evidence_status"] for x in audit),
                   references=counted,default_status=Counter(x["default_status"] or "not_recorded" for x in audit),
                   defaults=len(initial),repeat=verify_inventory(),
                   first_completed_in_repeat=[x["fact_id"] for x in audit if x["first_completed_in_repeat"]],
                   G2={d[0]:refs[pair] for pair,d in G2.items()},
                   G1={".".join(pair):refs[pair] for pair in sorted(needed["G1"])},
                   uses={name:refs[tuple(name.split(".",1))] for name in
                         ("TypSym.xdsss","ElmStactrl.psym","ElmGenstat.imax","ElmGenstat.Ikss3PF","ElmSym.c:Pmax",
                          "ElmTerm.m:upref","ElmGenstat.c:du1ss","ElmGenstat.c:di1ss","Application.IsScenarioAttribute",
                          "IntScenario.Deactivate","ComPfdimport.GetImportedObjects","ComWr.ExportGraphicTab")})
    require(len(summary["first_completed_in_repeat"])==20,"补齐的属性清单变化")
    return final,audit,summary


def main():
    folder = ROOT/"facts"
    final,audit,summary = extended()
    with (ROOT.parent/"T00/facts/pf2024-facts.csv").open(encoding="utf-8-sig") as f:
        require(next(csv.reader(f))==list(final[0]),"事实表列定义不符")
    write(folder/"pf2024-facts-additions.csv",final)
    write(folder/"evidence.csv",audit)
    dump(folder/"coverage.json",summary)
    print(summary)


if __name__ == "__main__":
    main()
