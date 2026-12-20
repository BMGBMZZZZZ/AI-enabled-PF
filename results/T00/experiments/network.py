"""E-05 最小网络，其他实验仅在自己的空库复用其创建步骤。"""
import math
import re
import time
from collections import Counter
from types import SimpleNamespace
from session import call, check, emit, warning_category, RISK

PROJECT = "AIPF_T00_MIN"
GRID = "AIPF_T00_GRID"


def get(obj, key):
    return call(obj, "GetAttribute", key)


def name(obj):
    return get(obj, "loc_name")


def value(item):
    if item is None or isinstance(item, (str, int, float, bool)):
        return item
    if isinstance(item, (list, tuple)):
        return [value(v) for v in item]
    return [call(item, "GetClassName"), name(item)]


def inspect(obj, keys, event="fields"):
    picked = {}
    for key in keys.split():
        if call(obj, "HasAttribute", key):
            picked[key] = {"description": call(obj, "GetAttributeDescription", key),
                           "unit": call(obj, "GetAttributeUnit", key), "value": value(get(obj, key))}
        else:
            picked[key] = None
    emit(event, obj=value(obj), fields=picked)
    return picked


def write(obj, key, target, *, exact=True):
    check(call(obj, "HasAttribute", key), "无此属性：" + key)
    desc = call(obj, "GetAttributeDescription", key)
    unit = call(obj, "GetAttributeUnit", key)
    call(obj, "SetAttribute", key, target)
    actual = get(obj, key)
    ok = (math.isclose(actual, target, rel_tol=1e-6, abs_tol=1e-10)
          if isinstance(target, float) else target == actual)
    emit("write", obj=value(obj), key=key, description=desc, unit=unit, requested=value(target),
         readback=value(actual), matches=ok)
    check(ok or not exact, "写后回读不符：" + key)
    return actual


def verify(obj, cls, label):
    check(obj is not None and value(obj) == [cls, label], "对象身份不符：" + label)
    emit("object", requested=[cls, label], readback=value(obj))
    return obj


def create(parent, cls, label):
    obj = verify(call(parent, "CreateObject", cls, label), cls, label)
    check(call(obj, "GetParent") == parent, "父对象不符")
    return obj


def activate(app, project):
    if call(app, "GetActiveProject") is None:
        check(call(project, "Activate") == 0, "工程激活失败")
    check(call(app, "GetActiveProject") == project, "活动工程不匹配")
    case = call(app, "GetActiveStudyCase")
    if case is None:
        cases = call(project, "GetContents", "*.IntCase", 1)
        if not cases:
            cases = [create(call(app, "GetProjectFolder", "study", 1), "IntCase", "AIPF_T00_CASE")]
        check(len(cases) == 1, "未找到唯一算例")
        check(call(cases[0], "Activate") == 0, "算例激活失败")
        case = call(app, "GetActiveStudyCase")
        check(case == cases[0], "算例回读不符")
    scenario = call(app, "GetActiveScenario")
    emit("context", project=value(project), case=value(case), case_path=path(project, case),
         scenario=value(scenario))
    check(scenario is None and call(case, "GetClassName") == "IntCase", "活动上下文异常")
    return case


def path(project, obj):
    root = call(project, "GetFullName")
    full = call(obj, "GetFullName")
    check(root.rsplit("\\", 1)[-1] == PROJECT + ".IntPrj" and
          (full == root or full.startswith(root + "\\")), "对象不在本次工程内")
    return "<REDACTED>\\" + PROJECT + ".IntPrj" + full[len(root):]


def check_grids(app, project, case, target, folder, *, empty=True):
    # 对象句柄与父目录、完整路径交叉核对；不用 PF 本地化的名称或返回顺序选网。
    all_grids = call(project, "GetContents", "*.ElmNet", 1)
    in_folder = call(folder, "GetContents", "*.ElmNet", 0)
    active = call(app, "GetCalcRelevantObjects", "*.ElmNet")
    summary = call(app, "GetSummaryGrid")
    counts = [items.count(target) for items in (all_grids, in_folder, active)]
    target_path = path(project, target)
    unique = (counts == [1, 1, 1] and call(target, "GetParent") == folder and
              target_path == path(project, folder) + "\\" + GRID + ".ElmNet" and
              sum(path(project, g) == target_path for g in all_grids) == 1 and
              call(app, "GetActiveProject") == project and call(app, "GetActiveStudyCase") == case)
    emit("grid_identity", target=target_path, matches_project_folder_active=counts,
         unique=unique, summary_exists=summary is not None)
    check(unique and summary is not None and summary != target, "无法唯一确认自建电网")
    check(call(summary, "GetParent") == case and summary in all_grids, "汇总电网归属不符")
    check(all(g in all_grids for g in active), "活动电网超出工程范围")
    safe = True
    for grid in all_grids:
        parent = call(grid, "GetParent")
        direct = call(grid, "GetContents")
        contents = call(grid, "GetContents", "*.*", 1)
        classes = Counter(call(child, "GetClassName") for child in contents)
        refs = [child for child in contents if call(child, "GetClassName") == "IntRef"]
        targets = [bool(call(ref, "HasAttribute", "obj_id")) and get(ref, "obj_id") == target
                   for ref in refs]
        relevant = call(grid, "IsCalcRelevant")
        role = "created" if grid == target else "summary" if grid == summary else "other"
        emit("grid_inventory", role=role, obj=value(grid), path=path(project, grid),
             parent=value(parent), parent_path=path(project, parent), direct=len(direct),
             recursive=len(contents), classes=classes, refs_to_created=targets,
             calc_relevant=relevant, listed=grid in active)
        if grid == target:
            safe &= bool(relevant) and (not empty or not (direct or contents))
        else:
            # 仅允许无元件的容器或指向活动电网的引用；未知对象先停止。
            safe &= (all(child in contents for child in direct) and set(classes) <= {"IntRef"}
                     and all(targets))
    check(safe, "电网内含元件、未识别对象或自建网未激活")
    emit("grid_verified", target=target_path, before_elements=empty)


def new_grid(app):
    user = call(app, "GetCurrentUser")
    check(not call(user, "GetContents", PROJECT + ".IntPrj", 0), "已有同名工程")
    # 省略可选电网参数，单独创建并保留 CreateObject 返回的电网对象。
    project = verify(call(app, "CreateProject", PROJECT), "IntPrj", PROJECT)
    check(call(project, "GetParent") == user, "工程父级不符")
    case = activate(app, project)
    folder = call(app, "GetProjectFolder", "netdat", 1)
    check(folder is not None and call(folder, "GetProjectFolderType") == "netdat", "网络数据目录不符")
    before = call(project, "GetContents", "*.ElmNet", 1)
    grid = create(folder, "ElmNet", GRID)
    check(grid not in before, "创建电网返回既有对象")
    active = call(grid, "IsCalcRelevant")
    rc = None if active else call(grid, "Activate")
    emit("grid_activation", initially_active=active, rc=rc, readback=call(grid, "IsCalcRelevant"))
    check(active or rc == 0, "电网激活失败")
    check_grids(app, project, case, grid, folder)
    return project, case, grid


def grid_only(app, pf):
    project, case, grid = new_grid(app)
    delete(app, project)


def command(app, case, cls):
    items = call(case, "GetContents", "*." + cls, 0)
    check(len(items) <= 1, "重复命令")
    obj = items[0] if items else call(app, "GetFromStudyCase", cls)
    check(call(obj, "GetClassName") == cls and call(obj, "GetParent") == case, "命令归属不符")
    emit("command", identity=value(obj), existed=bool(items))
    return obj


def skeleton(app):
    project, case, grid = new_grid(app)
    equip = call(app, "GetProjectFolder", "equip", 1)
    check(equip is not None, "未找到设备类型库")
    return SimpleNamespace(app=app, project=project, case=case, grid=grid,
                           a=create(grid, "ElmTerm", "AIPF_A"), b=create(grid, "ElmTerm", "AIPF_B"),
                           line=create(grid, "ElmLne", "AIPF_AB"), typ=create(equip, "TypLne", "AIPF_AB_type"),
                           source=create(grid, "ElmXnet", "AIPF_Source"), load=create(grid, "ElmLod", "AIPF_Load"),
                           lf=command(app, case, "ComLdf"), sc=command(app, case, "ComShc"))


def delete(app, project):
    verify(project, "IntPrj", PROJECT)
    user = call(app, "GetCurrentUser")
    check(call(project, "Deactivate") == 0 and call(app, "GetActiveProject") is None, "停用失败")
    rc = call(project, "Delete")
    absent = not call(user, "GetContents", PROJECT + ".IntPrj", 0)
    emit("delete", name=PROJECT, rc=rc, absent=absent)
    check(rc == 0 and absent, "删除失败")


LF_KEYS = "iopt_net iopt_lim iopt_at iopt_asht iopt_pq iopt_lod itrlx ictrlx errlf erreq"
SC_KEYS = ("iopt_shc iopt_mde iec_pub iopt_cur iopt_allbus shcobj iopt_cdef cfac_use cfac_def "
           "cfac cfac_min cfacMax cfacMin iopt_tdef temp iopt_peak iopt_peak_full Ta Tk Rf Xf "
           "iopt_asc iopt_calc iopt_cnf iopt_ikdig iopt_popt")


def inventory(app, pf):
    m = skeleton(app)
    for obj, keys in [(m.grid, "frnom"), (m.a, "uknom systype"), (m.line, "bus1 bus2 typ_id dline nlnum"),
                      (m.typ, "uline sline InomAir frnom rline xline cline bline rline0 xline0 cline0 tmax rtemp"),
                      (m.source, "bus1 bustp usetp phiini snss rntxn xntrn cmax cmin snssmin rntxnmin"),
                      (m.load, "bus1 mode_inp plini qlini i_sym typ_id"),
                      (m.lf, LF_KEYS), (m.sc, SC_KEYS)]:
        inspect(obj, keys)
    delete(app, m.project)


def connect(m, bus, element, port, label):
    cubicle = create(bus, "StaCubic", label)
    write(element, port, cubicle)
    attached = get(element, port)
    matches = (attached == cubicle and call(attached, "GetParent") == bus
               and get(cubicle, "obj_id") == element)
    emit("port", bus=path(m.project, bus), element=path(m.project, element),
         port=port, cubicle=path(m.project, cubicle), reciprocal=matches)
    check(matches, "端口连线不符")


def configure(obj, **settings):
    for key, requested in settings.items():
        write(obj, key, requested)


def build(app):
    m = skeleton(app)
    configure(m.grid, frnom=50.0)
    for bus in [m.a, m.b]:
        configure(bus, uknom=11.0)
    configure(m.typ, uline=11.0, frnom=50.0, sline=0.32, InomAir=0.32,
              rline=0.164, xline=0.105, cline=0.0)
    configure(m.line, typ_id=m.typ, dline=2.0, nlnum=1)
    configure(m.source, bustp="SL", usetp=1.0, phiini=0.0, snss=500.0, rntxn=0.1, cmax=1.10)
    configure(m.load, plini=3.0, qlini=1.0)
    connect(m, m.a, m.source, "bus1", "AIPF_Source_A")
    connect(m, m.a, m.line, "bus1", "AIPF_AB_A")
    connect(m, m.b, m.line, "bus2", "AIPF_AB_B")
    connect(m, m.b, m.load, "bus1", "AIPF_Load_B")
    check_grids(app, m.project, m.case, m.grid, call(app, "GetProjectFolder", "netdat"), empty=False)
    for cls, expected in [("ElmTerm", [m.a, m.b]), ("ElmLne", [m.line]),
                          ("ElmXnet", [m.source]), ("ElmLod", [m.load])]:
        active = call(app, "GetCalcRelevantObjects", "*." + cls, 0)
        emit("active_elements", cls=cls, elements=[path(m.project, obj) for obj in active])
        check(len(active) == len(expected) and all(active.count(obj) == 1 for obj in expected),
              "投运元件不匹配")
    check(get(m.line, "typ_id") == m.typ and get(m.source, "bustp") == "SL", "类型或参考节点不符")
    return m


def solve(m, pf, kind, label, *, zero_control=False):
    command = {"lf": m.lf, "sc": m.sc}[kind]
    mode = pf.OutputWindow.MessageType
    window = call(m.app, "GetOutputWindow")
    call(window, "Clear")
    call(window, "Flush")
    check(not call(window, "GetContent", mode.Warn) and not call(window, "GetContent", mode.Error),
          "原生消息未清空")
    start = time.perf_counter()
    rc = call(command, "Execute")
    elapsed = time.perf_counter() - start
    valid = call(m.app, "IsLdfValid" if kind == "lf" else "IsShcValid")
    call(window, "Flush")
    warnings = call(window, "GetContent", mode.Warn)
    errors = call(window, "GetContent", mode.Error)
    lines = call(window, "GetContent")
    # 仅保留标识和计数，避免把输出窗口原文或用户路径写入证据。
    markers = ("IEC", "60909", "VDE", "0102", "2016", "Complete", "完整", "完全法",
               "三相", "两相", "单相", "接地", "最大", "最小", "直流", "不平衡", "平衡")
    text = " ".join(lines)
    flags = [marker for marker in markers if marker.casefold() in text.casefold()]
    categories = [key for key in ("收敛", "参数", "参考", "限值", "零序", "阻抗", "电压", "电流",
                                  "converg", "reference", "impedance", "limit", "voltage", "current")
                  if re.search(key, " ".join(warnings + errors), re.I)]
    counts = Counter(warning_category(line) for line in warnings)
    risk = any(RISK.search(line) for line in warnings)
    categories.extend(counts)
    emit("solve", label=label, kind=kind, rc=rc, valid=valid, elapsed_s=elapsed,
         zero_control=zero_control, zero_warning_count=counts["线路零序阻抗采用正序值"],
         warning_categories=counts, risk=risk,
         warning_count=len(warnings), error_count=len(errors), categories=categories,
         message_count=len(lines), markers=flags)
    check(rc == 0 and valid == 1 and not errors and not risk, "求解状态或原生消息触发停止条件")
    return elapsed


def read_measurements(obj, keys, required):
    fields = inspect(obj, keys, "measurement")
    for attr, unit in required.items():
        item = fields[attr]
        check(item is not None and item["unit"].strip() == unit, "必需结果缺失或单位异常：" + attr)
    for attr, item in fields.items():
        if item is None:
            continue
        v = item["value"]
        check(isinstance(v, (float, int)) and math.isfinite(v), "结果缺失或非有限值：" + attr)
        # 相角与端口有功、无功带符号；电流、电压幅值、短路容量等不能为负。
        if not attr.startswith(("m:phi", "m:P:", "m:Q:")):
            check(v >= 0, "非负量出现负值：" + attr)
    return {key: row["value"] for key, row in fields.items() if row is not None}


def balanced_results(m):
    buses = [read_measurements(bus, "m:u m:U m:phiu", {"m:u": "p.u.", "m:phiu": "deg"})
             for bus in (m.a, m.b)]
    line = read_measurements(m.line, "m:P:bus1 m:Q:bus1 m:P:bus2 m:Q:bus2 m:I:bus1 m:I:bus2 "
                             "c:loading c:LossP c:Ploss",
                             {"m:P:bus1": "MW", "m:Q:bus1": "Mvar", "m:P:bus2": "MW",
                              "m:Q:bus2": "Mvar", "m:I:bus1": "kA", "c:loading": "%"})
    check(math.isclose(buses[0]["m:u"], 1.0, abs_tol=1e-6) and
          abs(buses[0]["m:phiu"]) < 1e-5 and abs(line["m:P:bus2"] + 3.0) < 0.005 and
          abs(line["m:Q:bus2"] + 1.0) < 0.005, "参考节点或恒功率负荷不符")
    return dict(u_b_pu=buses[1]["m:u"], angle_b_deg=buses[1]["m:phiu"],
                p_a_mw=line["m:P:bus1"], q_a_mvar=line["m:Q:bus1"], i_a_ka=line["m:I:bus1"],
                loss_mw=line["m:P:bus1"] + line["m:P:bus2"], loading_pct=line["c:loading"])


def loadflow(m, pf):
    configure(m.lf, iopt_net=0, iopt_lim=0, iopt_at=0, iopt_asht=0, iopt_pq=0)
    inspect(m.lf, LF_KEYS, "lf_options")
    solve(m, pf, "lf", "balanced")
    return balanced_results(m)


def short_circuit(m, pf):
    # LL-08 的候选编号；按本机选项回读、输出窗口标识和两处故障电流复核。
    configure(m.sc, iopt_mde=1, iec_pub=2016, iopt_cur=0, iopt_shc="3psc",
              iopt_allbus=2, iopt_cdef=0, Rf=0.0, Xf=0.0, Ta=0.1, Tk=1.0)
    inspect(m.sc, SC_KEYS, "sc_options")
    fault = call(m.sc, "GetFaultType")
    emit("fault", type_id=fault, locations=[path(m.project, bus) for bus in (m.a, m.b)])
    check(fault == 0 and get(m.sc, "iopt_allbus") == 2 and get(m.sc, "iopt_cur") == 0,
          "三相最大短路设置不匹配")
    solve(m, pf, "sc", "all_buses")
    result = {}
    for side, bus in [("a", m.a), ("b", m.b)]:
        row = read_measurements(bus, "m:Ikss m:ip m:Ib m:Ik m:Ith m:Skss", {"m:Ikss": "kA"})
        result[f"ikss_{side}_ka"] = row["m:Ikss"]
    return result
