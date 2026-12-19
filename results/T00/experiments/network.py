"""E-05 最小网络，其他实验仅在自己的空库复用其创建步骤。"""
import math
from collections import Counter
from types import SimpleNamespace
from session import call, check, emit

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
