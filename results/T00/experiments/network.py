"""E-05 最小网络，其他实验仅在自己的空库复用其创建步骤。"""
import math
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
        check(len(cases) == 1, "未找到唯一算例")
        check(call(cases[0], "Activate") == 0, "算例激活失败")
        case = call(app, "GetActiveStudyCase")
    grids = call(app, "GetCalcRelevantObjects", "*.ElmNet")
    emit("context", project=value(project), case=value(case), grids=value(grids),
         scenario=value(call(app, "GetActiveScenario")))
    check(case is not None and len(grids) == 1, "活动上下文不唯一")
    return case, verify(grids[0], "ElmNet", GRID)


def command(app, case, cls):
    items = call(case, "GetContents", "*." + cls, 0)
    check(len(items) <= 1, "重复命令")
    obj = items[0] if items else call(app, "GetFromStudyCase", cls)
    check(call(obj, "GetClassName") == cls and call(obj, "GetParent") == case, "命令归属不符")
    emit("command", identity=value(obj), existed=bool(items))
    return obj


def skeleton(app):
    user = call(app, "GetCurrentUser")
    check(not call(user, "GetContents", PROJECT + ".IntPrj", 0), "已有同名工程")
    project = verify(call(app, "CreateProject", PROJECT, GRID), "IntPrj", PROJECT)
    case, grid = activate(app, project)
    equip = call(app, "GetProjectFolder", "equip", 1)
    check(equip is not None, "未找到设备类型库")
    return SimpleNamespace(app=app, project=project, case=case, grid=grid,
                           a=create(grid, "ElmTerm", "A"), b=create(grid, "ElmTerm", "B"),
                           line=create(grid, "ElmLne", "AB"), typ=create(equip, "TypLne", "AB_type"),
                           source=create(grid, "ElmXnet", "Source"), load=create(grid, "ElmLod", "Load"),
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
