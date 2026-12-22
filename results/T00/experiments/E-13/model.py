"""E-13 的持久基准与重连对照；重连时不重建缺少的对象或命令。"""
import math
from types import SimpleNamespace

import network as net
from session import call, check, emit, RISK


def startup_messages(app, pf):
    window = call(app, "GetOutputWindow")
    call(window, "Flush")
    messages = call(window, "GetContent")
    errors = call(window, "GetContent", pf.OutputWindow.MessageType.Error)
    risks = sum(bool(RISK.search(x)) for x in messages)
    emit("startup_window", messages=len(messages), errors=len(errors), risk_count=risks)
    check(not errors and not risks, "重连时发现原生错误或风险")


def existing(parent, cls, name=None):
    items = call(parent, "GetContents", (name or "*") + "." + cls, 0)
    check(len(items) == 1, "未找到唯一的 " + cls)
    obj = items[0]
    check(call(obj, "GetParent") == parent and call(obj, "GetClassName") == cls
          and (name is None or net.name(obj) == name), "对象、类或父级不符：" + cls)
    return obj


def reopen(app, case_path):
    user = call(app, "GetCurrentUser")
    project = existing(user, "IntPrj", net.PROJECT)
    check(call(project, "Activate") == 0 and call(app, "GetActiveProject") == project,
          "隔离工程激活失败")
    cases = [x for x in call(project, "GetContents", "*.IntCase", 1) if net.path(project, x) == case_path]
    check(len(cases) == 1, "基准算例不唯一或已丢失")
    case = cases[0]
    if call(app, "GetActiveStudyCase") is None:
        check(call(case, "Activate") == 0, "未能激活基准算例")
    check(call(app, "GetActiveStudyCase") == case and call(app, "GetActiveScenario") is None,
          "算例或场景变化")
    emit("reactivated", project=net.value(project), case_path=net.path(project, case), no_scenario=True)
    data = call(app, "GetProjectFolder", "netdat", 0)
    equip = call(app, "GetProjectFolder", "equip", 0)
    check(data is not None and equip is not None, "网络数据或设备类型目录缺失")
    grid = existing(data, "ElmNet", net.GRID)
    net.check_grids(app, project, case, grid, data, empty=False)
    return SimpleNamespace(app=app, project=project, case=case, grid=grid,
                           a=existing(grid, "ElmTerm", "AIPF_A"), b=existing(grid, "ElmTerm", "AIPF_B"),
                           line=existing(grid, "ElmLne", "AIPF_AB"), typ=existing(equip, "TypLne", "AIPF_AB_type"),
                           source=existing(grid, "ElmXnet", "AIPF_Source"), load=existing(grid, "ElmLod", "AIPF_Load"),
                           lf=existing(case, "ComLdf"), sc=existing(case, "ComShc"))


def snapshot(m):
    check(net.get(m.line, "typ_id") == m.typ, "线路类型引用变化")
    for cls, items in (("ElmTerm", [m.a, m.b]), ("ElmLne", [m.line]),
                       ("ElmXnet", [m.source]), ("ElmLod", [m.load])):
        active = call(m.app, "GetCalcRelevantObjects", "*." + cls, 0)
        check(len(active) == len(items) and all(active.count(obj) == 1 for obj in items),
              "投运元件变化：" + cls)
    paths = {}
    for role in ("case", "grid", "a", "b", "line", "typ", "source", "load", "lf", "sc"):
        paths[role] = net.path(m.project, getattr(m, role))
    for element, port, bus, label in [(m.source, "bus1", m.a, "AIPF_Source_A"),
                                      (m.line, "bus1", m.a, "AIPF_AB_A"),
                                      (m.line, "bus2", m.b, "AIPF_AB_B"),
                                      (m.load, "bus1", m.b, "AIPF_Load_B")]:
        cubicle = existing(bus, "StaCubic", label)
        check(net.get(element, port) == cubicle and net.get(cubicle, "obj_id") == element,
              "端口双向核对失败：" + label)
        paths[label] = net.path(m.project, cubicle)
    contents = sorted(net.path(m.project, obj) for obj in call(m.grid, "GetContents", "*.*", 1))
    expected = sorted(v for k, v in paths.items() if k not in ("case", "grid", "typ", "lf", "sc"))
    check(contents == expected, "自建网内对象有增减")
    fields = {}
    for role, keys in [("grid", "frnom"), ("a", "uknom"), ("b", "uknom"),
                       ("typ", "uline frnom sline InomAir rline xline cline"),
                       ("line", "dline nlnum"), ("source", "bustp usetp phiini snss rntxn cmax"),
                       ("load", "plini qlini"), ("lf", net.LF_KEYS)]:
        raw = net.inspect(getattr(m, role), keys, "model_fields")
        check(all(item is not None for item in raw.values()), "基准字段缺失：" + role)
        fields[role] = {k: [item["value"], item["unit"]] for k, item in raw.items()}
    return dict(paths=paths, fields=fields)


def compare(m, pf, label, baseline):
    actual = snapshot(m)
    unchanged = actual == baseline["model"]
    emit("integrity", label=label, model=actual, matches=unchanged)
    check(unchanged, "重连后对象路径、选项、参数或单位发生变化")
    net.solve(m, pf, "lf", label)
    values = net.balanced_results(m)
    ref = baseline["flow"]
    delta = {k: values[k]-ref[k] for k in ref}
    equal = all(math.isclose(values[k], ref[k], abs_tol=1e-10, rel_tol=1e-8) for k in ref)
    emit("comparison", label=label, measured=values, difference=delta, exact=values == ref,
         abs_tol=1e-10, rel_tol=1e-8, matches=equal)
    check(equal, "重连潮流偏离基准")
