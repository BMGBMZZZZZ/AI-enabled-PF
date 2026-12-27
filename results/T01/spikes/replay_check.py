"""在独立临时副本核验 T01 复现入口。仅标准库；不连接 PF，不修改原始交付文件。"""
from contextlib import contextmanager
import csv
import io
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay
from replay import check, normalized, sha

REPLAY = "spikes/replay.py"
ARCHIVE = "spikes/archive_check.py"
MOTOR = "spikes/SP-01/motor_check.py"
COMPLETE = "spikes/SP-05/crosscheck.py"
RESTORE = "spikes/SP-06/repeat.py"
CORE = "spikes/SP-07/consolidate.py"
MAPPING = "spikes/SP-07/mapping.py"
GROUND = "spikes/SP-07/ground_check.py"
FEEDERS = "spikes/SP-07/feeder_check.py"
OVERVIEW = "spikes/SP-07/overview.py"
REPEATS = "spikes/SP-07/repeats.py"
PFD = "spikes/SP-08/roundtrip.py"
IMAGES = "spikes/SP-09/diagrams.py"
TIMINGS = "spikes/SP-10/timings.py"
OBSERVE = "spikes/SP-11/observe.py"
PROCESSES = "spikes/processes.py"
DATA = "ft/FT-T01-007/output/"
IEC = "spikes/SP-04/output.txt"
ISLAND = "spikes/SP-05/output.txt"
MANIFEST = "replay/manifest.csv"
SUMMARY = "replay/summary.json"
PORTS = "spikes/SP-07/output-ground.txt"
TESTLOG = "ft/replay-tests.txt"


def snapshot(folder):
    return {k:sha((folder/k).read_bytes()) for k in replay.files(folder)}


@contextmanager
def change(file, data):
    """仅在临时副本作一次修改，退出时还原原字节。"""
    prior = file.read_bytes() if file.exists() else None
    check(data != prior, "未形成测试差异："+file.name)
    if data is None:
        file.unlink()
    else:
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(data)
    try:
        yield
    finally:
        if prior is None:
            file.unlink()
        else:
            file.write_bytes(prior)


def probe(task, outcomes, title, args, error="", writes=False):
    before = snapshot(task) if not writes else None
    result = subprocess.run([sys.executable,"-I","-B","-X","utf8",*args], cwd=task, capture_output=True,
                            encoding="utf8", timeout=300)
    if not writes:
        check(before == snapshot(task), "测试期间副本内容发生意外变化："+title)
    last = (result.stderr.rstrip().splitlines() or [""])[-1]
    if error:
        check(result.returncode != 0 and last.startswith("ValueError: ") and error in last,
              f"{title} 应拒绝，实际退出码 {result.returncode}：{last}")
    else:
        check(not result.returncode and not result.stderr,
              f"{title} 执行失败，退出码 {result.returncode}：{result.stderr[-2000:]}")
        if args[0] == REPLAY:
            brief = json.loads(result.stdout.splitlines()[-1])
            check(brief["preexisting_outputs"] == brief["different"] == 0 and brief["started_pf"] is False
                  and brief["rebuilt"] == brief["roles"]["rebuilt"] > 0
                  and brief["manifest_sha256_lf"] == sha(normalized(task/MANIFEST))
                  and len(result.stdout.splitlines()) == len(replay.PROGRAMS)+1, "复算摘要不符")
    outcomes.append((title,args[0],"按预期拒绝" if error else "成功",error or ""))


def run_tests(folder, roles):
    task = folder/replay.PREFIX
    outcomes = []
    for name in roles:
        target = folder/name
        target.parent.mkdir(exist_ok=True, parents=True)
        # T01 文本先全部采用 LF；案例按清单保留原始字节。
        source = replay.REPO/name
        target.write_bytes(normalized(source) if name.startswith(replay.PREFIX) else source.read_bytes())
    check(replay.files(folder) == set(roles), "临时副本范围不同")
    check(not (task/"workspace").exists() and not (task/"spikes/.venv").exists(), "副本不能依赖工作库或环境")
    before = snapshot(folder)

    def test(title, *args, error="", writes=False):
        probe(task, outcomes, title, args, error, writes)

    def replace(title, name, old, new, error, program=REPLAY):
        file = task/name
        data = file.read_bytes()
        check(old in data, "测试位置缺失："+name)
        with change(file, data.replace(old,new,1)):
            test(title,program,error=error)

    def edits(title, name, changes):
        file = task/name
        lines = file.read_bytes().splitlines(keepends=True)
        for line,path,value in changes:
            record = node = json.loads(lines[line-1])
            *keys,last = path.split("/")
            for k in keys:
                node = node[k]
            # Python 会把 [1] 和 [True] 判为相等；测试的是现场 JSON 的类型及值。
            check(json.dumps(node[last],sort_keys=True,allow_nan=False)!=json.dumps(value,sort_keys=True,allow_nan=False),
                  "测试值没有变化："+title)
            node[last] = value
            lines[line-1] = (json.dumps(record,ensure_ascii=False,allow_nan=False)+"\n").encode("utf8")
        return change(file,b"".join(lines))

    def event(title, name, line, path, value, error, program=CORE):
        with edits(title,name,[(line,path,value)]):
            test(title,program,error=error)

    def cell(title, name, line, field, value, error, program=OVERVIEW):
        file = task/name
        lines = file.read_bytes().splitlines(keepends=True)
        header,row = csv.reader([lines[i].decode("utf-8-sig") for i in (0,line-1)],strict=True)
        col = header.index(field)
        check(len(header) == len(row) and row[col] != value, "变更目标列错误："+title)
        row[col] = value
        stream = io.StringIO(newline="")
        csv.writer(stream,lineterminator="\n").writerow(row)
        lines[line-1] = stream.getvalue().encode("utf8")
        with change(file,b"".join(lines)):
            test(title,program,error=error)

    def events(program,name,changes):
        for line,key,value,title,message in changes:
            event(title,name,line,key,value,message,program)

    test("无清单时拒绝默认复核", REPLAY, error="缺交付清单或复现记录")
    test("归档已有时逐项复核", ARCHIVE)
    with change(task/"diagnostics.json", b"[]\n"):
        test("出口事件与诊断表不符", ARCHIVE, error="与已交件不符：diagnostics.json")
        test("首次登记也必须从出口事件重建诊断", REPLAY, "--record", error="重建内容不同：results/T01/diagnostics.json")
    replace("历史即时回读被改成已核实", "ft/FT-T01-001/output/motor-stop.json", b'"i_mode_readback_verified": false',
            b'"i_mode_readback_verified": true', "电机错误归属或时间有变化", ARCHIVE)
    replace("历史来源的后补版本被改动", "ft/history-check.json", b"fc6e1b96", b"fc6e1b97", "后续版本补证的范围不同", ARCHIVE)
    replace("归档通知数被改动", "ft/originals.json", b'"0x80000004": 102', b'"0x80000004": 101',
            "本机原件核对汇总不同", ARCHIVE)
    replace("补测前单相预测摘要被改动", "ft/history-check.json", b"b40f53da", b"b40f53db",
            "单相补测前版本证据不符", ARCHIVE)
    with change(task/"spikes/SP-07/output-island-checked.txt", (task/"spikes/SP-07/output-island.txt").read_bytes()):
        test("用中止批次替换主表来源", CORE, error="未完成：spikes/SP-07/output-island-checked.txt")
    replace("故障母线原始测量与结果行不符", "spikes/SP-04/output.txt", b"10.505000948017777",
            b"11.505000948017777", "故障量不符", CORE)
    replace("端口实测单位被改动", PORTS, b'"unit": "kA", "value": 1.1131836528295957e-09',
            b'"unit": "A", "value": 1.1131836528295957e-09', "电流或单位异常", GROUND)
    replace("单相预测被替换", "ft/FT-T01-007/output/ground-plan.csv", b"N02-C01", b"N02-C02", "预报摘要不符", GROUND)
    replace("三相预测被替换", DATA+"heat-plan.csv", b"N03-C01", b"N03-C02", "须核对补测前封存的计划", FEEDERS)
    event("独立库核验缺失",IEC,12,"event","unknown","库或安装不符")
    event("保留成功标记但写后值不同",IEC,70,"readback",6,"写入回读不符")
    event("恢复记录指向另一对象",IEC,299,"obj",["TypLne","CAB11_95"],"恢复未核验")
    event("命令回读与实际选项不同",IEC,80,"current/i_lvtol",6,"选项变化")
    event("故障类型与计划不同",IEC,79,"fault_id",2,"故障对象或类型不同")
    event("求解前的旧有效标记仍为真",IEC,82,"before",1,"求解未准入")
    event("命令返回失败但标记有效",IEC,82,"rc",1,"求解未准入")
    event("命令返回零但结果无效",IEC,82,"valid",0,"求解未准入")
    event("零序替代警告",IEC,83,"zero_substitution",True,"窗口不合格")
    event("短路电流为负",IEC,84,"fields/m:Ikss/value",-1,"负幅值")
    event("三相结果缺少必需通道",IEC,84,"fields/m:Ith",None,"未检出必需通道")
    event("无馈入被标为可判灵敏度",ISLAND,727,"sensitivity_usable",True,"无馈入未闭合")
    event("源端原始读数非零但仍报无馈入",ISLAND,724,"fields/m:Ikss:bus1/value",.1,"无馈入未闭合")
    event("纯变流器岛被提升等级",ISLAND,642,"row/confidence","B","故障等级或用途不符")
    event("缺参工况实际调用了短路","spikes/SP-07/output-radial.txt",1126,"short_calls",1,"缺参拒绝无依据")
    event("单相端口侧被更换",PORTS,2402,"port","buslv","工况或端口顺序有变化",GROUND)
    event("未检出的单相端口量被填成零",PORTS,2403,"fields/m:Ik:bushv:A",
          dict(description="稳态短路电流",unit="kA",value=0.),"现场可见性或有效性不符",GROUND)
    event("限次失败后仍有测量","spikes/SP-11/output-limit.txt",303,"event","measurement","失败后仍读取了结果",OBSERVE)
    cell("中止批次用于补岛号",DATA+"provenance.csv",2,"island_ref","spikes/SP-07/output-island.txt:1",
         "未完成批次混入主表或岛号补证",PROCESSES)
    cell("现场记录区段起点不同","ft/FT-T01-004/input/runs.csv",2,"first_line","2","FT 区段不符")
    cell("原版超差被改成一致","compare/compare_detail.csv",202,"verdict","一致","独立复核不一致")
    cell("上限筛查改成数值比较","compare/scope.csv",2245,"test","数值","原版比较的判据或证据位置不同")
    cell("补比较被改成一致","compare/supplement.csv",2,"verdict","一致","补比较的判据或证据位置不同")
    cell("差异与原始证据错位","compare/evidence.csv",3,"detail_line","204","差异索引错位")
    cell("单相故障选相错误",DATA+"phases.csv",2,"selected","B","主表故障选相不符")
    cell("非故障相电流被改变",DATA+"phases.csv",2,"C_ka","0.2","三相测量与选相结果不符")
    cell("上限结果被标为可正式使用",DATA+"converter-limits.csv",2,"formal_use","True","纯变流器用途未受限")
    cell("序网络预测与残差不符",DATA+"sequence.csv",2,"model_ka","10.51","序网络与比对点错位")
    cell("潮流模型预测被改变",DATA+"lf-model.csv",875,"pf_model","-2.18","潮流复算与两侧原值不同")
    cell("热效应引用的稳态条件被改变",DATA+"heat-points.csv",2,"pf_ik_ka","0","稳态条件不符")
    cell("遗漏并列极值",DATA+"lf-summary.csv",24,"u_min_bus_at_precision","F6N8","参考明细、汇总与极值模型不符")
    cell("三绕组汇总漏项被隐去",DATA+"lf-summary.csv",22,"t3w_mw","0","参考汇总的损耗范围不符")
    cell("低电压被标为高电压",DATA+"screen-check.csv",2,"direction","高","运行筛查与主表不符")
    cell("有功越限被取消",DATA+"generator-limits.csv",9,"exceeds","False","有功上限与实测不符")
    cell("出力上限替换为另一属性",DATA+"generator-limits.csv",9,"pmax_mw","9999","有功上限与实测不符")
    cell("岛内缺参考源证据被删除",DATA+"negative.csv",3,"buses_without_reference","","缺陷工况与现场拒绝或拓扑不符")
    replace("电压界被标为现场结论",DATA+"voltage-bound.json",b'"pf_executed": false',b'"pf_executed": true',
            "缺陷工况无解旁证不符",OVERVIEW)
    cell("潮流关联到了另一工况",DATA+"coverage.csv",2,"lf_ref","spikes/SP-04/output.txt:169","主表工况不完整")
    cell("故障计划少一项",DATA+"coverage.csv",2,"sc_planned","7","故障计划不符")
    # 不依赖文件摘要：直接在有意改动的副本里运行各步核查，要求在相应的语义检查处停止。
    replace("原始记录含两个同名返回码",IEC,b'"rc": 0, "valid": 1',b'"rc": 1, "rc": 0, "valid": 1',
            "原文含重复字段",CORE)
    replace("电流为非有限值",IEC,b"10.505000948017777",b"NaN","原文含非有限数值",CORE)
    replace("电流超出浮点范围",IEC,b"10.505000948017777",b"1e999","原文含非有限数值",CORE)
    event("布尔值冒充求解返回码",IEC,82,"rc",False,"求解未准入")
    event("测量值被改成布尔值",IEC,84,"fields/m:Ikss/value",True,"结果或单位无效")
    event("警告计数和分类不符",IEC,83,"warnings",1,"窗口不合格")
    events(MAPPING,ISLAND,[
        (117,"fields/ip_ctrl/value",True,"重开参考机标志变为布尔值","重开属性类型、单位或说明不同"),
        (117,"fields/ip_ctrl/description","并网开关","同名字段说明被替换","重开属性类型、单位或说明不同"),
        (121,"expected",1,"中立输入布尔值变为整数","输入错位"),
        (121,"raw",[True],"参考机回读整数被转换成布尔值","原始存储值或单位错位"),
        (121,"actual",True,"参考机标志丢失原始整数类型","重建结果与现场换算不同"),
    ])
    event("开关分闸值未换算为布尔值","spikes/SP-07/output.txt",626,"actual",0,"重建结果与现场换算不同",MAPPING)
    events(MOTOR,"spikes/SP-01/output-motor2.txt",[
        (30,"fields/sgn/unit","MVA","电机额定容量单位混用","方案 A 初始对象或量纲不同"),
        (56,"rpm",3000.,"切换前额定转速被改写","切换前额定点不自洽"),
        (73,"initial/amazn",1.,"电机转矩占位记录被改写","方案 A 占位量范围不同"),
        (74,"sgn_relative",0.,"电机额定误差被清零","额定点检查与类型回读不符"),
        (75,"choice","B","电机采用未获准方案","电机类型初始状态或写入顺序不同"),
        (105,"reciprocal",False,"电机端口反向引用丢失","M3 接线、类型或阻抗不符"),
        (125,"options/iopt_cur",1,"电机贡献试验改为最小方式","M3 倍数、选项或故障身份不符"),
        (129,"obj",["ElmXnet","AIPF_GRID"],"用外网替换电机电流测点","M3 求解或测量点不符"),
        (139,"rated_a",331.5,"堵转电流误作额定电流","M3 电流复算不同"),
        (141,"readback",5.,"堵转倍数未恢复","M3 恢复后电流不同"),
    ])
    events(COMPLETE,"spikes/SP-05/output-full.txt",[
        (245,"reference",["DG2"],"完整法参考源不同","完整法故障对象或参考源不同"),
        (246,"current/iopt_at",1,"完整法初始潮流错误启用调压","完整法初始化或短路选项不同"),
        (247,"current/ildfinit",0,"完整法关闭潮流初始化","完整法初始化或短路选项不同"),
        (252,"fields/m:phiupref/unit","rad","故障前相角量纲不符","完整法通道、对象或单位不同"),
        (253,"lf_u",.99,"用其他潮流作为初值对照","完整法故障前相量或初始判定不同"),
        (256,"source_ka/DG1",0.,"完整法电源贡献未对应实测","完整法故障总量或源端不同"),
        (257,"row/ik_ka",0.,"完整法稳态缺项被补零","完整法结果行、缺项或等级不符"),
        (647,"row/confidence","B","纯变流器完整法被提升为 B","完整法结果行、缺项或等级不符"),
    ])
    events(COMPLETE,"spikes/SP-05/output-injection.txt",[
        (260,"lf",1,"短路后误报潮流仍有效","补测有效标记不符"),
        (262,"sc/m:upref",1.,"补测相量改用单算潮流","补测故障与原潮流或故障前相量不符"),
        (267,"fields/imax/value",1.2,"变流器限流倍数被替换","电压跌落和电流源口径不符"),
        (267,"fields/m:phii:bus1/unit","rad","变流器电流相角单位变化","通道或单位异常"),
    ])
    events(RESTORE,"spikes/SP-06/output.txt",[
        (318,"scenario_attributes/TypLne.rtemp",1,"共用类型被当成运行方式属性","运行方式覆盖证据不符"),
        (320,"path","AIPF_SP06_BASE","运行方式工程路径丢失","运行方式创建证据不符"),
        (449,"plan",[],"漏掉母联及主变投退","隔离试验工况或修改项不符"),
        (452,"values/T1/outserv",0,"主变停运未应用","隔离试验写入、应用或逆序恢复不符"),
        (566,"obj",["ElmTr3","T1"],"逆序恢复对象类别错误","隔离试验写入、应用或逆序恢复不符"),
        (850,"scenario",None,"运行方式未激活","隔离方式不符"),
        (965,"save",1,"临时运行方式被保存","临时运行方式未正确丢弃"),
        (966,"values/T1/outserv",1,"丢弃后仍有停运状态","恢复不一致"),
    ])
    events(PFD,"spikes/SP-08/output-load.txt",[
        (26,"size",1,"归档身份不一致","文件身份变化"),
        (30,"obj",["ComPfdimport","AIPF_OTHER"],"导入选项写在另一命令","归档命令对象或选项不符"),
        (32,"rc",1,"PFD 导入返回失败","归档命令失败"),
        (34,"previous_objects_preserved",False,"导入覆盖已有工程","新增工程或改名不符"),
        (35,"obj",["IntPrj","AIPF_N07_3W_SG"],"改名指向另一工程","新增工程或改名不符"),
    ])
    event("归档夹带外部文件","spikes/SP-08/output.txt",1539,"fields/exportExternalFiles/value",1,
          "导出工程或附加数据范围不符",PFD)
    events(IMAGES,"spikes/SP-09/output.txt",[
        (334,"fields/iGenType/value",1,"单线图布局范围变化","单线图电网或布局范围不符"),
        (337,"rc",1,"布局执行未成功","图形命令或消息窗口异常"),
        (340,"fields/pDataObj/value",["ElmTerm","F2N5"],"图元引用另一网络的母线","图页或图元引用不符"),
        (341,"graphics",16,"少一个网络图元","布局或图元覆盖不完整"),
        (391,"file","N08-1.png","图片导出文件错位","导出失败"),
        (397,"sha256","00","同页第二次导出的摘要不同","重复导出不一致"),
    ])
    replace("PNG 字节变动","ft/FT-T01-009/output/N01.png",b"\x89PNG",b"\x89PNX","原图摘要不符",IMAGES)
    events(TIMINGS,"spikes/SP-10/output.txt",[
        (1537,"case/load_scale","1.0","批量倍率与工况表不同","耗时批次顺序不符"),
        (1540,"seconds",10.,"潮流调用超过计算采集时段","潮流或恢复不符"),
        (1849,"total_s",1.,"分段时间超过工况总时间","分段计时或恢复次序不符"),
        (12222,"branches",49,"首断面支路数少一条","汇总复算不符"),
        (13028,"faults",50,"扫描数量不完整","估时复算失败"),
        (13028,"estimated_1000_lf_s",1.,"千工况外推误用调用时间","估时复算失败"),
        (13028,"open_and_audit_s",300.,"批量计时长于整个进程","批量分段耗时超过工作进程"),
    ])
    events(OBSERVE,"spikes/SP-11/output.txt",[
        (251,"fields/ncapa/value",0,"电容器未投入","电容器铭牌、量纲或投运状态不同"),
        (252,"fields/typ_id/value",["TypLod","AIPF_SP11_U2"],"基线负荷已带试验类型","负荷基线不同"),
        (296,"obj",["ElmShnt","LD_K1"],"负荷对象类别变化","观察对象、类别或顺序不符"),
        (309,"current/usp_up",1.08,"自动调压带宽变化","调压设定、带宽或恢复不符"),
        (311,"target_pu",1.05,"自动调压目标不等于基线减 0.02","调压对象或目标不同"),
        (346,"fields/m:nntap/value",-1.,"以输入档位代替实际档位","结果档位矛盾"),
        (395,"equal",False,"调压后基线未复原","恢复次数或差异记录不正确"),
        (404,"current/kpu",1.,"有功电压指数不为 2","负荷类型或电压指数不符"),
        (407,"current/typ_id",None,"负荷没有挂试验类型","负荷类型引用或清理不同"),
        (464,"absent",False,"试验类型删除未核实","试验类型未移除"),
    ])
    events(OBSERVE,"spikes/SP-11/output-limit.txt",[
        (298,"read_electrical_results",True,"限次失败后允许读取","限次试验的选项或顺序不符"),
        (301,"accepted",True,"限次无效解被接收","限次未被拒绝"),
        (306,"current/itrlx",1,"迭代上限未恢复","限次试验的选项或顺序不符"),
        (308,"values/T1/nntap",0,"限次后分接位置错误","调节试验拓扑或运行状态未复原"),
        (319,"readback",True,"限次失败后访问模式未恢复","失败后恢复不完整"),
    ])
    event("收紧判据时误用 MVA","spikes/SP-11/output-tight.txt",304,"unit","MVA","判据收紧倍数或单位不同",OBSERVE)
    events(REPEATS,"spikes/SP-07/output-feeders.txt",[
        (2769,"values/QF_PCC/on_off",1,"复测解列工况的并网开关仍闭合","复测运行方式与基准不同"),
        (2771,"case/reference_source","BESS1","复测原计划参考源变化","工况计划与输入不符"),
        (2772,"current/iopt_lim",1,"复测命令选项与主表不同","复测求解选项不同"),
        (2776,"region",2,"分区编号变化并错误合岛","复测分区与独立拓扑不同"),
        (2777,"fields/m:u/description","相电压","同点测量描述被改变","复测读数、描述或单位不同"),
    ])
    event("复测支路端口颠倒",PORTS,354,"ports",["bus2","bus1"],"复测支路类型或端口不同",REPEATS)
    event("完整法复读相量变化","spikes/SP-05/output-injection.txt",261,"fields/m:upref/value",.98,
          "重复读取不同",REPEATS)
    cell("跨进程复核丢弃中止标识","ft/workers.csv",33,"status","complete","求解批次与进程表不符",REPEATS)
    # 局部改变时序文件或事件中的一个字段，直接检验语义，不依赖最后的文件摘要。
    def method(name, call, old, new, title, reason, program=REPEATS):
        prefix = ("\n"+str(call)+"\t").encode("ascii")
        replace(title, "spikes/"+name, prefix+old.encode("ascii")+b"\t", prefix+new.encode("ascii")+b"\t",
                reason, program)

    method("SP-04/calls-run-1.tsv",5,"GetActiveProject","GetAttribute","切入内部单位前读取数值",
           "数值访问发生在内部模式以外",PROCESSES)
    method("SP-04/calls-run-1.tsv",2199,"GetAttribute","GetClassName","写后立即取值被替换",
           "写与回读之间有其他调用",PROCESSES)
    events(PROCESSES,IEC,[
        (15,"requested",True,"访问模式枚举改为布尔值","访问模式切换异常"),
        (70,"at","2026-12-26T10:51:11.000+08:00","写入记录时间早于回读","回读事件的进程、时间或时序字段不符"),
    ])
    motor = "SP-07/calls-motor-1.tsv"
    method(motor,1659,"ResetCalculation","GetFullName","短路前未重置","清零次数与求解尝试数不符")
    method(motor,1660,"IsShcValid","IsLdfValid","重置后检查的结果类型错误","求解前重置、有效性或窗口时序不同")
    method(motor,1666,"Clear","Flush","求解前旧窗口未清空","求解前重置、有效性或窗口时序不同")
    method(motor,1672,"IsShcValid","IsLdfValid","求解后检查的结果类型错误","求解后有效性或窗口时序不同")
    method(motor,1675,"GetContent","GetAttribute","窗口消息读完前读取电气量","求解后有效性或窗口时序不同")
    method("SP-05/calls-audit-1.tsv",1188,"HasAttribute","IsLdfValid","为历史中断添加有效性调用","中断调用的返回记录不符")
    method("SP-11/calls-limit-1.tsv",1955,"GetContent","GetAttribute","限次错误窗口少读一组","求解后有效性或窗口时序不同")
    events(REPEATS,"spikes/SP-07/output-motor.txt",[
        (19,"project",["IntPrj","AIPF_OTHER"],"激活记录属于另一工程","激活工程或算例与盘点不同"),
        (20,"unique",False,"活动电网名不唯一","活动电网核对失败"),
        (24,"paths/sc","AIPF_OTHER.IntCase\\短路计算.ComShc","同名短路命令在另一算例","工程、电网、算例或命令路径不同"),
        (249,"path","<REDACTED>\\AIPF_N11_60HZ.IntPrj\\AIPF_OTHER.ElmNet\\LV048.ElmTerm",
         "同工程另一电网的同名故障点","故障点全路径、方法或相制不同"),
        (249,"fault_id",False,"三相故障枚举改为布尔值","故障点全路径、方法或相制不同"),
        (251,"at","2026-12-27T19:52:21.000+08:00","计算前窗口记录晚于执行","求解前重置、有效性或窗口时序不同"),
    ])
    event("故障岛错误使用另一岛的外网","spikes/SP-07/output-island-checked.txt",536,"reference",["GRID"],
          "故障岛电源或馈入预期与拓扑不同",REPEATS)
    events(REPEATS,"spikes/SP-07/output-feeders.txt",[
        (2769,"values/QF_PCC/on_off",False,"跨批开关枚举被布尔值替代","复测运行方式与基准不同"),
        (2772,"current/iopt_lim",False,"跨批命令枚举被布尔值替代","复测求解选项不同"),
        (2778,"row/angle_deg",False,"跨批零度相角被布尔值替代","复测公共结果不同"),
    ])
    # 父子事件、保存值、写入和整组复读分别设错。新进程重开不能替代历史恢复。
    events(PROCESSES,IEC,[
        (2,"elevated",0,"普通权限预检标记丢失类型","普通权限、进程占用或次序不符"),
        (7,"at","2026-12-26T10:50:55.721+08:00","加载结束时刻与时序表不同","进程阶段与逐调用时间不符"),
        (8,"pid",41660,"工作进程记录误归父进程","事件进程归属或先后次序不符"),
        (12,"no_project",1,"连接时空工程标记改为整数","连接环境不符"),
        (13,"at","2026-12-26T10:51:12.164","事件时间缺时区","事件时间未记录时区"),
        (13,"messages",-1,"窗口消息数为负","窗口计数、分类或类型不符"),
        (25,"at","2026-12-26T10:51:28.608+08:00","写入回读事件拖至下次写入后","回读事件的进程、时间或时序字段不符"),
        (80,"current/iopt_cur",False,"短路命令复读中的零值类型变化","求解选项与写后值或未改动的基线不符"),
        (84,"at","2026-12-26T10:51:43.100+08:00","同一工作进程内时间倒退","事件进程归属或先后次序不符"),
        (297,"obj",["TypLne","CAB11_95"],"只调换恢复时的写入对象","恢复写入、回读与整组原值不符"),
        (297,"readback",200.00001,"回读在写入容差内但没有恢复原值","恢复写入、回读与整组原值不符"),
        (379,"current/outserv",False,"恢复整组复读时枚举变为布尔值","保存和恢复不符"),
        (380,"verified",1,"恢复核实标志变成整数","恢复未核验"),
        (418,"at","2026-12-26T10:53:22.000+08:00","工作进程退出后仍产生工作事件","事件进程归属或先后次序不符"),
        (419,"exit_code",False,"退出码类型与归档不同","进程首尾与归档不符"),
        (422,"at","2026-12-26T10:53:22.000+08:00","父进程归档事件时间倒退","事件进程归属或先后次序不符"),
    ])
    event("电机专项早期写入时间错位","spikes/SP-01/output-motor2.txt",33,"end_ms",1798252647971,
          "早期写入时序不符",PROCESSES)
    event("中断未恢复组被删除","spikes/SP-05/output-audit.txt",200,"event","unknown",
          "未核验恢复的保存组与历史记录不同",PROCESSES)
    event("中断后重开潮流命令改变","spikes/SP-05/output-joint.txt",199,"current/iopt_lim",1,
          "重开命令与中断前保存值或对象不同",PROCESSES)
    event("完整法初始化复读与写入不同","spikes/SP-05/output-full.txt",246,"current/iopt_net",1,
          "求解选项与写后值或未改动的基线不符",PROCESSES)
    event("未修改的外环上限与探针原值不同","spikes/SP-11/output-fields.txt",265,"current/ictrlx",21,
          "求解选项与写后值或未改动的基线不符",PROCESSES)
    events(PROCESSES,"spikes/SP-11/output-limit.txt",[
        (212,"pid",0,"记录进程号不在本批","进程号不符"),
        (296,"values/itrlx",24,"内层保存值与恢复值不同","恢复写入、回读与整组原值不符"),
        (302,"messages",2,"限次窗口的消息少于告警和错误之和","窗口计数、分类或类型不符"),
        (302,"categories/短路",True,"告警分类计数写成布尔值","窗口计数、分类或类型不符"),
        (305,"key","ictrlx","中止批内层恢复写入另一选项","恢复写入、回读与整组原值不符"),
    ])
    measured = "spikes/SP-07/output-motor.txt"
    event("结束时未检查全库日志",measured,6,"entire_database_at_exit",False,"历史日志改变或检查范围不同",PROCESSES)
    event("原版结果行的零度相角被替换为布尔值",IEC,36,"row/angle_deg",False,"母线测量复算")
    event("原版潮流行岛号写成真值",ISLAND,219,"row/island",True,"岛号与测量不同")
    event("原版支路行颠倒端口",ISLAND,228,"ports",["bus2","bus1"],"支路类型或端口不符")
    # 查询调用与事件在同一毫秒时按调用顺序消耗，后续读数不能复用前一组的调用。
    method("SP-04/calls-run-1.tsv",580,"GetActiveStudyCase","GetActiveProject","早期算例核查缺失",
           "求解前活动上下文或命令复读时序不同")
    method(motor,1638,"IsCalcRelevant","GetFullName","没有核实电网在役","求解前活动上下文或命令复读时序不同")
    method(motor,1648,"GetAttribute","GetClassName","清零前命令少读一项","求解前活动上下文或命令复读时序不同")
    method(motor,1265,"GetAttribute","GetClassName","电气岛结果取值丢失","带电判断或分区调用时序不同")
    method(motor,1266,"GetRegion","IsEnergized","分区查询被带电判断代替","带电判断或分区调用时序不同")
    method(motor,1712,"GetAttribute","GetAttributeUnit","故障母线少一次取值","测量区间内取值调用不足")
    method(motor,1714,"GetAttribute","GetClassName","相邻设备端口少一次取值","测量区间内取值调用不足")
    events(REPEATS,measured,[
        (19,"scenario",["IntScenario","AIPF_OTHER"],"工程首次激活带有另一运行方式","激活工程或算例与盘点不同"),
        (20,"matches_project_folder_active",[1,True,1],"电网唯一性计数类型改变","活动电网核对失败"),
        (206,"unit","kV","岛号字段附带电压单位","岛号属性、单位或取值不符"),
        (206,"region",True,"分区编号为布尔值","分区或带电状态异常"),
        (206,"bus","B138B","岛号测点与紧接的电压测点不同","带电母线、测量与结果行不同"),
        (250,"at","2026-12-27T19:52:19.052+08:00","选项记录早于复读完成","求解前活动上下文或命令复读时序不同"),
        (252,"trial/end_ms",1798372339095,"求解时段包含后续有效性调用","本次求解的计时或接收记录不符"),
        (253,"at","2026-12-27T19:52:19.105+08:00","窗口记录晚于清空操作","求解后有效性或窗口时序不同"),
        (254,"at","2026-12-27T19:52:19.110+08:00","清窗尚未复查完就记录测量","测量或结果超出当次求解区间"),
        (255,"obj",["ElmSym","M_LV"],"电机测点的对象类别改变","测量对象与电网盘点不同"),
        (255,"pid",6004,"测量归属到父进程","测量或结果超出当次求解区间"),
        (257,"at","2026-12-27T19:52:19.226+08:00","结果行延至下次改动后","测量或结果超出当次求解区间"),
    ])
    event("失电前读取的状态为带电",IEC,330,"status",1,"带电母线、测量与结果行不同",REPEATS)
    event("运行方式试验的求解实际未激活场景","spikes/SP-06/output.txt",850,"scenario",None,
          "求解时运行方式与计划不同",REPEATS)
    event("负向试验之后有电源探针结果","spikes/SP-11/output-limit.txt",303,"event","source_probe",
          "中断或无效求解仍有结果",REPEATS)
    event("单相支路零电流被布尔值替代",PORTS,2403,"fields/m:Ikss:bushv:B/value",False,
          "当次测量描述、单位或类型不同",REPEATS)
    event("单相支路相角量纲变化",PORTS,2403,"fields/m:phii:bushv:A/unit","rad",
          "当次测量描述、单位或类型不同",REPEATS)
    # 命令的每一项都须能回到同一批次内的写入或未改基线，不能用另一故障的记录补齐。
    events(PROCESSES,"spikes/SP-07/output-build-island.txt",[
        (323,"readback",.53000001,"限内回读被替换成另一近似值","限内非同值回读与单精度舍入不同"),
        (323,"unit","kvar","同一负荷属性的写入单位变动","同类写入属性的单位或说明变化"),
    ])
    cell("正式建网记录将回读取整为请求值",DATA+"model-writes.csv",1688,"readback","0.53",
         "正式建网写入表与逐调用记录不同",PROCESSES)
    event("完整法初始化的工况标签错位","spikes/SP-05/output-full.txt",246,"label",
          "N04-C01|LD1|3ph|complete-initialization","完整法初始化与短路复读不相邻",PROCESSES)
    commands = "ft/command-sources.csv"
    replace("用前一故障点的设置代替最近一次写入",commands,b'""shcobj"":3601,',b'""shcobj"":3600,',
            "命令选项来源不是本次盘点后的最近写入",REPEATS)
    cell("故障定位回读不再紧接写入","ft/write-ledger.csv",3601,"read_call","1631",
         "命令选项无法回溯到同一进程的写后值",REPEATS)
    cell("完整法初始化挂到消息窗口",commands,45,"solve_options_ref","spikes/SP-05/output-full.txt:248",
         "命令来源与求解不对应",REPEATS)
    cell("未改选项的总数被减少",commands,251,"baseline_fields","6","命令来源的字段范围或计数不同",REPEATS)
    cell("限次试验基线来自其他进程",commands,512,"baseline_ref","spikes/SP-11/output-fields.txt:250",
         "未改选项的基线定位不同",REPEATS)
    cell("故障定位的对象引用误作名称","ft/write-ledger.csv",3601,"readback_json",'"LV048"',
         "命令选项无法回溯到同一进程的写后值",REPEATS)
    events(REPEATS,"spikes/SP-07/output-angles.txt",[
        (1951,"fields/m:I:bus1/description","电流, 幅值","IEC 源侧电流套用潮流说明","测量说明或单位与计算方法及事实不符"),
        (1952,"fields/m:I:bus1/value",.23,"同一短路探针的两种端电流读数不同","IEC 探针电流与同端初始电流不同"),
    ])
    event("已测变流器电压降改为未检出","spikes/SP-05/output-injection.txt",267,"fields/c:du1ss",None,
          "测量可见性与增补事实或主表范围不同",REPEATS)
    cell("电流结果在增补表中误列为操作","facts/pf2024-facts-additions.csv",309,"topic","operation",
         "测量说明或单位与计算方法及事实不符",REPEATS)
    # 本批线路和变压器都有 c:Ploss。端口校核覆盖批量及中止记录，后者只作诊断。
    event("开路电缆的现场损耗被删去","spikes/SP-07/output.txt",763,"fields/c:Ploss",None,
          "未检出必需通道：L4.c:Ploss")
    event("三绕组损耗漏计低压端","spikes/SP-07/output-station.txt",879,"fields/c:Ploss/value",
          13.219405586324612-12.162870204172442,"有功损耗通道与各端功率和不符")
    event("双绕组第三端空栏误填零","spikes/SP-07/output-island-checked.txt",419,"row/p_third_mw",0.,
          "支路类型或端口不符")
    batch = "spikes/SP-10/output.txt"
    event("批量回放的支路损耗被取整",batch,5305,"fields/c:Ploss/value",.000221,
          "有功损耗通道与各端功率和不符","spikes/SP-10/batch_check.py")
    events(REPEATS,batch,[
        (5099,"row/angle_deg",False,"批量母线零度相角被布尔值替代","支路对应的母线电压或相角不同"),
        (5305,"fields/m:I:bus1/value",.02741887401062222,"线路首端功率误配末端电流","相连端功率与电压电流不同"),
        (5305,"fields/c:Ploss/value",.000222,"各端有功和与损耗通道不一致","各端有功和、损耗读数与结果行不同"),
        (5306,"row/case_id","N08-B10","支路被移到上一断面","潮流行与求解标签不同"),
        (5306,"row/from_bus","F4N4","线路首端母线换成末端","支路测量侧或母线不同"),
        (5306,"row/i_ka",.027317303254525235,"线路结果未取两端最大值","支路电流选端或负载率不同"),
    ])
    events(REPEATS,"spikes/SP-07/output-island.txt",[
        (488,"values/QF_PCC/on_off",1,"中止批的解列开关被改成闭合","开关与当次快照不同"),
        (488,"values/T1/outserv",1,"开路变压器误作整台停运","支路投退与当次快照不同"),
    ])
    events(REPEATS,"spikes/SP-07/output-details.txt",[
        (1280,"values/T3W/n3tap_h",0,"中止批的三绕组输入档位错误","输入档位与当次快照不同"),
        (1308,"row/q_third_mvar",0.,"中止批三绕组低压侧无功被清零","支路端口功率或电流不同"),
    ])
    cell("开路支路的长度引用了其他记录",DATA+"field-checks.csv",197,"stored_ref","spikes/SP-07/output.txt:560",
         "开路支路参数与重开原文不同",REPEATS)
    cell("开路电缆的电容回读被输入值代替",DATA+"field-checks.csv",245,"actual","330",
         "开路支路参数换算或来源不同",REPEATS)
    cell("开路主变的铜损单位被改动",DATA+"field-checks.csv",1651,"units","MW;MVA",
         "开路支路参数与重开原文不同",REPEATS)
    cell("主表开路端微小有功被当作零","pf-results/lf_branch.csv",24,"p_to_mw","0.0",
         "支路原始结果与主表不同",REPEATS)
    # 负载率由重开铭牌和同一次的各侧电流复算。同步改动测量和结果，也必须能识别。
    radial = "spikes/SP-07/output-radial.txt"
    title = "倒送工况的通道、结果与主表都改成高压侧负载率"
    hv = 13.08659169827545
    with edits(title,radial,[(531,"fields/c:loading/value",hv),(532,"row/loading_pct",hv)]):
        cell(title,"pf-results/lf_branch.csv",57,"loading_pct",str(hv),"负载率与重开铭牌逐端复算不同",REPEATS)
    title = "变压器主表电流误取负载率较高的低压端"
    with edits(title,radial,[(532,"row/i_ka",.13765995405390605)]):
        cell(title,"pf-results/lf_branch.csv",57,"i_ka","0.13765995405390605","支路电流选端或负载率不同",REPEATS)
    title = "中止批三绕组以中压端负载率代替最大值"
    with edits(title,"spikes/SP-07/output-details.txt",[(1307,"fields/c:loading/value",33.85709806841709),
                                                       (1308,"row/loading_pct",33.85709806841709)]):
        test(title,REPEATS,error="负载率与重开铭牌逐端复算不同")
    events(REPEATS,"spikes/SP-07/output.txt",[
        (511,"fields/typ_id/value",["TypTr2","T33_11_20MVA"],"过载主变指向其他容量类型","支路类型引用与输入不同"),
        (556,"fields/nlnum/value",True,"并联回数为布尔值","线路并联数不符"),
        (684,"fields/InomAir/value",.32,"只把空气中额定电流改为中立输入","线路两项额定电流不同"),
        (684,"fields/sline/unit","A","线路额定电流错用安培","额定量单位、类型或正值不符"),
    ])
    events(REPEATS,"spikes/SP-07/output-station.txt",[
        (806,"fields/strn3_l/value",40.,"低压绕组误取高压额定容量","重开铭牌与输入单精度值不同"),
        (810,"fields/utrn3_m/unit","V","中压绕组铭牌误用伏特","额定量单位、类型或正值不符"),
        (812,"fields/utrn3_l/value",10.,"低压绕组误用母线电压基准","重开铭牌与输入单精度值不同"),
    ])
    for line,key,value,title in (
        (249,"stored_ref","spikes/SP-07/output.txt:226","同名电缆引用另一工程的重开记录"),
        (297,"ref","spikes/SP-07/output-radial.txt:91","主变类型引用混用实测和比较行"),
        (409,"actual","20","容量的浮点回读被改为整数"),
        (923,"attributes","strn3_h","相同容量指向另一绕组"),
        (927,"units","V","低压额定电压对应表的单位变动"),
    ):
        cell(title,DATA+"field-checks.csv",line,key,value,"铭牌或类型对应表与重开原文不同",REPEATS)
    cell("主变过载在筛查表标为低于下限",DATA+"screen-check.csv",7,"direction","低","逐端过载与运行筛查不同",REPEATS)
    cell("线路过载的筛查引用首端测量行",DATA+"screen-check.csv",9,"ref","spikes/SP-07/output.txt:1249",
         "逐端过载与运行筛查不同",REPEATS)
    events(REPEATS,batch,[
        (5097,"region",2,"批量断面分区编号造成错误分岛","实测岛号、分区与独立拓扑不同"),
        (5250,"expected",[["B33"]],"批量拓扑保留成功标志但预期分组改变","实测岛号、分区与独立拓扑不同"),
        (11082,"outserv",True,"批量停运标记使用布尔值","停运支路标记与独立拓扑不同"),
        (11082,"element","T2","批量停运记录指向在运对象","停运支路标记与独立拓扑不同"),
    ])
    event("补测的失电母线误标为带电点","spikes/SP-07/output-partition.txt",436,"bus","F1A",
          "失电标记与独立拓扑不同",REPEATS)
    event("早期工况的停运证明仍是投入",IEC,308,"outserv/L_F2",0,"早期线路投退与工况不同",REPEATS)
    check(snapshot(folder) == before, "负向试验后副本未复原")
    test("LF 副本从空目录首次登记", REPLAY, "--record", writes=True)
    after = snapshot(folder)
    check(after.keys()-before.keys() == {replay.PREFIX+MANIFEST, replay.PREFIX+SUMMARY}
          and all(after.get(k) == v for k,v in before.items()), "登记时意外写入")
    for name in (MANIFEST,SUMMARY):
        published = replay.TASK/name
        if published.exists():
            check(normalized(published) == normalized(task/name), "临时登记与已交记录不同："+name)
    test("不能再次登记覆盖", REPLAY, "--record", error="不能覆盖已登记的复现记录")
    test("再次复算且所有文件保持原字节", REPLAY)
    for title,name,error in (
        ("缺交付清单",MANIFEST,"缺交付清单或复现记录"),
        ("缺现场测量原文",PORTS,"原文、时序或标准错误数量不同"),
        ("缺历史补证","ft/originals.csv","缺少原始补证"),
        ("缺已交派生表","pf-results/sc_results.csv","已交清单文件数不符"),
    ):
        with change(task/name, None):
            test(title,REPLAY,error=error)
    replace("已登记端口测量的微小变动", PORTS, b"1.1131836528295957e-09", b"1.1131836528295956e-09",
            "已交清单内容不符："+replay.PREFIX+PORTS)
    replace("已登记主表数值变动", "pf-results/sc_results.csv", b"10.505000948017777", b"10.505000948017778",
            "已交清单内容不符：results/T01/pf-results/sc_results.csv")
    cell("复测认作新增的主表点","ft/solve-ledger.csv",706,"role","主表",
         "已交清单内容不符：results/T01/ft/solve-ledger.csv",REPLAY)
    cell("未完成的恢复组被标成已核实","ft/restorations.csv",9,"verified","True",
         "已交清单内容不符：results/T01/ft/restorations.csv",REPLAY)
    cell("单相探针零值被从计数中移除","ft/measurement-channels.csv",143,"zero_count","0",
         "已交清单内容不符：results/T01/ft/measurement-channels.csv",REPLAY)
    cell("已登记的单相峰值不符项被隐藏",DATA+"ground-test.csv",43,"check_ip_a_ka","相符",
         "已交清单内容不符："+replay.PREFIX+DATA+"ground-test.csv",REPLAY)
    cell("已登记的开路端电压误用母线值","ft/open-ports.csv",3,"implied_u2_kv","10.653725814864043",
         "已交清单内容不符：results/T01/ft/open-ports.csv",REPLAY)
    cell("已登记的最大负载率侧被改为高压端","ft/branch-loading.csv",57,"loading_port","bushv",
         "已交清单内容不符：results/T01/ft/branch-loading.csv",REPLAY)
    replace("清单自身变动", MANIFEST, b"rebuilt", b"altered", "已交清单摘要不符")
    replace("登记解释器被改动", SUMMARY, b"3.12.10", b"3.12.11", "已交复现记录与清单或登记环境不同")
    replace("登记平台被改动", SUMMARY, b"Windows", b"Unknown", "已交复现记录与清单或登记环境不同")
    replace("登记位数被改动", SUMMARY, b'"bits": 64', b'"bits": 32', "已交复现记录与清单或登记环境不同")
    replace("登记过程被改动", SUMMARY, b'"exit_code": 0', b'"exit_code": 1', "已交复现记录与清单或登记环境不同")
    with change(task/MANIFEST, (task/MANIFEST).read_bytes().replace(b",rebuilt,2,",b",rebuilt,1,",1)):
        receipt = json.loads((task/SUMMARY).read_bytes())
        receipt["manifest_sha256_lf"] = sha(normalized(task/MANIFEST))
        with change(task/SUMMARY,replay.encoded(receipt)):
            test("清单与摘要同步修改但生成步骤非法", REPLAY, error="生成步骤不符")
    for name,error in (("other","未登记目录"),("spikes/SP-12","未登记目录"),("replay","有未登记项")):
        directory = task/name
        with change(directory/"extra.txt",b"extra\n"):
            test("额外文件："+name, REPLAY, error=error)
        if name!="replay":
            directory.rmdir()
    # 直接检验相量和计时的关系，先排除依靠清单摘要才发现问题的情形。
    injection = "spikes/SP-05/output-injection.txt"
    balance = "潮流出力、母线电压或电源端电流不符"
    vector = "电压项相量未解释设备端电流差额"
    events(COMPLETE,injection,[
        (234,"values/BESS_A/reference",1,"变流器潮流参考标记变为整数",balance),
        (233,"fields/m:P:bus1/unit","kW","变流器潮流有功单位错用千瓦","完整法通道、对象或单位不同"),
        (232,"fields/m:Q:bus1/value",-.2,"设备潮流无功和出力快照异号",balance),
        (299,"fields/m:phii:bus1/value",-154.27384927085625,"异母线故障的光伏电流方向相反",vector),
        (327,"fields/m:phii:bus1/value",-154.47620382042647,"同设备零残压对照的电流相角反向",vector),
    ])
    title = "同时改动潮流源端电流和快照但保留原功率"
    with edits(title,injection,[(231,"fields/m:I:bus1/value",0.),(234,"values/BESS_A/i_ka",0.)]):
        test(title,COMPLETE,error=balance)
    for field, value, title, reason in (
        ("m:phiu",-126.05695968281628,"光伏接入母线残压相角反向",vector),
        ("m:u",0.,"把异母线残压误作金属性故障点的零电压","电源接入点残压或端电流不符"),
    ):
        with edits(title,injection,[(293,"fields/"+field+"/value",value),(294,"sc/"+field,value)]):
            test(title,COMPLETE,error=reason)
    mismatch = "求解和逐调用计时不对应"
    events(TIMINGS,batch,[
        (3999,"trial/start_ms",1798373025696,"批量潮流的起始时戳偏移一毫秒",mismatch),
        (12266,"seconds",True,"把扫描前基准潮流耗时写成布尔值",mismatch),
        (12823,"trial/end_ms",1798373177210.,"扫描的毫秒时戳为浮点数",mismatch),
        (13038,"trace","calls-other-1.tsv","批量出口记录换用其他调用表","批量调用时序文件不同"),
        (12820,"fault_id",False,"扫描与独立工况的故障枚举类型不同","扫描与独立核心样本不同"),
    ])
    trace = "SP-10/calls-run-1.tsv"
    method(trace,79815,"Execute","GetContent","扫描前单列的基准潮流调用缺失",
           "批量、基准潮流与扫描的执行范围不同",TIMINGS)
    method(trace,85173,"IsShcValid","IsLdfValid","扫描后检查了潮流有效标志",mismatch,TIMINGS)
    method(trace,28432,"GetOutputWindow","GetContent","批量潮流前未取得窗口",mismatch,TIMINGS)
    cell("已登记的光伏相量被用于正式结论","ft/FT-T01-005/output/terminal-phasors.csv",7,"formal_use","True",
         "已交清单内容不符：results/T01/ft/FT-T01-005/output/terminal-phasors.csv",REPLAY)
    cell("已登记的扫描调用时序被换成外层秒数","ft/FT-T01-010/output/scan.csv",2,"trace_s","0.18194319994654506",
         "已交清单内容不符：results/T01/ft/FT-T01-010/output/scan.csv",REPLAY)
    # 完整法：不靠清单验证故障、测量、运行快照和另进程重开记录之间的关系。
    events(COMPLETE,"spikes/SP-05/output-full.txt",[
        (212,"case/reference_source","DG2","完整法计划换用另一台参考机","完整法现场工况或故障计划不同"),
        (243,"obj",["ComShc","其他命令"],"完整法上下文指向同类另一命令","完整法初始化或短路选项不同"),
        (328,"fields/iIgnLneCap/value",False,"完整法计入线路电容的枚举被改成布尔值","完整法命令上下文不符"),
        (632,"fields/curerr/unit","%","完整法电流容差被标作百分数","完整法命令上下文不符"),
    ])
    state = "节点复算的工程或运行方式不同"
    grid = "节点复算的电网对象数或摘要引用不同"
    events(COMPLETE,injection,[
        (19,"scenario","其他方式","节点复算引用其他运行方式","完整法工程、算例或活动电网不符"),
        (20,"matches_project_folder_active",[1,1,0],"完整法目标电网未激活","完整法工程、算例或活动电网不符"),
        (21,"classes/StaCubic",8,"活动电网实有间隔少于盘点",grid),
        (22,"refs_to_created",[False],"摘要电网引用未指回目标电网",grid),
        (28,"fields/frnom/unit","kHz","节点复算的电网频率量纲不符","节点复算的回读对象、属性或单位不同"),
        (36,"fields/outserv/value",1,"故障母线重开时已停运","节点复算的潮流电压基准或投退不同"),
        (54,"fields/dline/value",.6,"线路重开长度被换成中立输入","节点复算的重开值与换算记录不同"),
        (64,"fields/outserv/value",False,"线路投退的枚举被转换为布尔值","节点复算的接线或投退不同"),
        (71,"fields/bus2/value",["StaCubic","L_PV_bus1"],"光伏线路两端引用同一间隔","节点复算的接线或投退不同"),
        (84,"fields/scale0/value",.9,"节点复算采用不同负荷缩放","重开负荷与运行快照不同"),
        (109,"fields/iNoShcContr/value",1,"参考储能的短路贡献被禁用","重开电源与运行快照不同"),
        (135,"fields/Kfactor/value",1.,"变流器补测与重开电流增益不同","完整法电源探针与重开设置不同"),
        (171,"fields/cline/unit","nF/km","线路电容微法与纳法混用","节点复算的回读对象、属性或单位不同"),
        (179,"fields/frnom/value",60.,"线路频率与重开电网不同","线路类型、并联数或频率不同"),
        (201,"checked",66,"重开核对遗漏一项但仍记为无差异","节点复算的回读覆盖或顺序不同"),
        (211,"values/PV1/pgini",0.,"只改变求解前快照中的光伏有功",state),
        (212,"groups",[],"补测缺少参考源所在岛","完整法单算潮流的电气岛或工况不同"),
        (213,"current/iopt_pq",False,"单算潮流的负荷选项类型不同","完整法单算潮流选项不同"),
        (260,"sc",True,"补测短路有效标志以布尔值代替整数","补测有效标记不符"),
        (267,"pid",1,"同母线端电流引用其他工作进程","完整法求解与测量不在同一工作进程"),
        (267,"fields/m:u:bus1",dict(value=0.,unit="p.u.",description="电压"),"变流器缺测设备端电压被填零",
         "变流器通道可见性变化"),
        (268,"same_bus",1,"探针物理同点标记改成整数","变流器现场记录错位"),
        (330,"changed",1,"无运行方式调整却记录恢复了一项",state),
    ])
    for i,title in ((263,"无源末端零电压被替换成反推值"),(291,"负荷故障点零电压被替换成反推值")):
        with edits(title,injection,[(i,"fields/m:u/value",5e-8),(i+1,"sc/m:u",5e-8)]):
            test(title,COMPLETE,error="零电压或邻接关系超出反推范围")
    # 单相和三相分开回到原测量。N01 无端口补测，仍须核实同点两种故障的主表和来源。
    paired = "单相与三相配对的主表、选相或原始行不符"
    origin = "同点单相与三相的故障量、频率或来源不同"
    scope = "配对故障的测量进程、持续时间或取量不同"
    events(GROUND,IEC,[
        (216,"path","<REDACTED>\\AIPF_N01_RAD.IntPrj\\其他电网.ElmNet\\B11.ElmTerm",
         "同名三相故障母线属于另一电网","配对故障的算例、命令或母线路径不同"),
        (221,"fields/m:Ith/unit","A","配对用的三相热等效单位被替换","量纲或读数异常"),
        (263,"fields/m:Ikss:B/value",0,"非故障相的实测浮点零被换成整数",scope),
        (264,"pid",1,"单相峰值测量与主表求解跨进程",scope),
        (264,"fields/m:ip:A/description","","配对用的单相峰值没有量的说明",scope),
    ])
    for name,line,key,value,title,reason in (
        ("pf-results/sc_results.csv",10,"ip_ka","23.804053319793578","三相主表误取单相峰值",paired),
        ("pf-results/sc_results.csv",14,"ith_ka","8.83438766733629","单相主表误取三相热等效",paired),
        (DATA+"provenance.csv",32,"output_line","14","三相来源行号指向单相主表",paired),
        (DATA+"provenance.csv",36,"result_ref","spikes/SP-04/output.txt:224","单相来源指向三相原文",paired),
        (DATA+"ground.csv",6,"ith_delta_ka","0","原单相热等效差额被消除",origin),
        (DATA+"heat-points.csv",6,"hz","60","同点三相频率被改成六十赫兹",origin),
        (DATA+"heat-points.csv",6,"route","分路相加","同点三相来路改为分路相加","同点单相与三相的来路分类不同"),
        (DATA+"ground-paths.csv",10,"b_imag","0","仅零序支路丢失分流虚部","单相分流系数与原序网络不同"),
    ):
        cell(title,name,line,key,value,reason,GROUND)
    zero = "零序复核的回读及换算依据不同"
    for line,key,value,title in (
        (24,"attributes","snss","零序核查用最大短路容量替代最小容量"),
        (87,"actual","330.0","零序电容换算值被中立标称值替换"),
        (105,"stored_ref","spikes/SP-07/output.txt:222","架空线零序参数误引电缆原文"),
        (113,"units","MW;MVA","用于变压器修正的铜损换算单位不同"),
        (118,"attributes","uktr","零序电阻分量引用了正序短路电压"),
    ):
        cell(title,DATA+"field-checks.csv",line,key,value,zero,GROUND)
    events(GROUND,"spikes/SP-07/output.txt",[
        (24,"built",True,"把首次建网当成另进程零序回读","零序参数未对应同一重开工程及回读区间"),
        (262,"fields/cline0/value",.005,"零序原始存储值与现场换算记录不同","原始存储值或单位错位"),
    ])
    # 只在独立副本改变径向算式，节点矩阵和依据网络保持原样。
    replace("径向复算把整段充电电纳重复放在两端",GROUND,b"h = 1j*math.pi",b"h = 2j*math.pi",
            "单路正序或径向零序分流与矩阵核对不同",GROUND)
    events(GROUND,PORTS,[
        (2095,"built",True,"单相补测被标为现场新建工程","单相补测工程或间隔核对不同"),
        (2402,"cubicle","T1_bushv.StaCubic","单相端口只保留间隔短名","端口侧不符"),
        (2403,"pid",1,"零值端口来自另一进程","单相补测跨工作进程"),
        (2403,"fields/m:Ikss:bushv:C/value",1e-10,"无馈入端口出现非零 C 相读数","零值端口的分相实测变化"),
        (2404,"valid",True,"单相补测有效标志被填成布尔值","现场可见性或有效性不符"),
        (2420,"fields/m:Ikss:bus1:A/value",1e-10,"最小方式未计入的电机出现正电流","零值端口的分相实测变化"),
    ])
    title = "同步改写端口热等效读数和未检出清单"
    with edits(title,PORTS,[(2403,"fields/m:Ith:bushv:A",dict(description="热等效短路电流",unit="kA",value=0.)),
                            (2404,"missing/T1",["m:Ik:bushv:A"])]):
        test(title,GROUND,error="现场可见性或有效性不符")
    complete_dir = "ft/FT-T01-005/output/"
    for name,line,key,value,title in (
        (complete_dir+"node-balance.csv",11,"measured_pu","4.230001583199403e-08","已登记的反推电压覆盖实测零值"),
        (complete_dir+"node-sources.csv",8,"angle_source","PV1","已登记的光伏电流用自身定角"),
        (DATA+"ground-transfer.csv",2,"original_outside_1e_6","False","已登记的单路超差标记被消除"),
        (DATA+"ground-zero.csv",3,"measured_port_peak_ka","0","未补测的架空线支路峰值被填零"),
    ):
        cell(title,name,line,key,value,"已交清单内容不符："+replay.PREFIX+name,REPLAY)
    replace("无馈入端口的必要下界判定被反转",DATA+"ground-test.json",b'"below_minimum": true',
            b'"below_minimum": false',"已交清单内容不符："+replay.PREFIX+DATA+"ground-test.json")
    check(after == snapshot(folder), "变更试验后副本未复原")
    for name in replay.files(task):
        file = task/name
        if file.suffix not in (".png",".py",".md"):
            file.write_bytes(normalized(file).replace(b"\n",b"\r\n"))
    check(b"\r\n" in (task/PORTS).read_bytes() and b"\r\n" in (task/MANIFEST).read_bytes(), "未形成 CRLF 副本")
    test("CRLF 副本检查同一登记并重建", REPLAY)
    return outcomes


def main():
    check(len(sys.argv) == 1 and __debug__ and replay.environment() == replay.RECORDED, "需要同版登记环境且启用断言")
    roles = replay.catalogue()
    if replay.PROOF.exists():
        replay.precheck(replay.TASK/MANIFEST,replay.TASK/SUMMARY)
    before = {n:sha((replay.REPO/n).read_bytes()) for n in roles}
    with replay.temporary() as folder:
        outcomes = run_tests(Path(folder),roles)
    check(not Path(folder).exists() and roles == replay.catalogue()
          and all(sha((replay.REPO/n).read_bytes()) == value for n,value in before.items()), "临时清理或原件复核失败")
    denied = sum(bool(x[-1]) for x in outcomes)
    lines = ["T01 离线复现回归：Windows CPython 3.12.10 x64，未启动 PF。"]
    for i,(title,script,status,reason) in enumerate(outcomes,1):
        lines.append(f"{i:02}  {script}  {title}  {status}"+("："+reason if reason else ""))
    lines.append(f"总计 {len(outcomes)}，正常 {len(outcomes)-denied}，预期拒绝 {denied}，失败 0，跳过 0。原件未变，临时目录已清理。")
    output = "\n".join(lines)+"\n"
    log = replay.TASK/TESTLOG
    if log.exists():
        check(normalized(log) == output.encode("utf8"), "测试结果与已交日志不符")
    print(output,end="")


if __name__ == "__main__":
    main()
