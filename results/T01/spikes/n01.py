"""N01 现场共用：按类型、父对象和完整路径核对数据库对象。"""
import csv
import json
import math
from types import SimpleNamespace

import lab
from lab import call, check, emit, net

spec = json.loads(lab.SOURCE.read_text(encoding="utf-8-sig"))
with (lab.REPO/"cases/suites/core.csv").open(encoding="utf-8-sig") as f:
    cases = {x["case_id"]: x for x in csv.DictReader(f) if x["network"] == spec["id"]}
classes = dict(buses="ElmTerm", ext_grids="ElmXnet", trafos="ElmTr2", lines="ElmLne",
               loads="ElmLod", motors="ElmAsm")
ports = dict(ext_grids={"bus": "bus1"}, trafos={"hv": "bushv", "lv": "buslv"},
             lines={"frm": "bus1", "to": "bus2"}, loads={"bus": "bus1"}, motors={"bus": "bus1"})
types = {"TypLne": list(spec["line_types"]), "TypTr2": list(spec["trafo_types"]),
         "TypAsmo": ["TYPE_"+row["name"] for row in spec["motors"]]}
motor_keys = ("i_mode i_optpn i_cage i_sat i_cdisp nppol frequ ugn sgn pgn cosn effic "
              "anend aiazn aiaznshc rtoxshc rstr xstr xm rrtrA xrtrA i_trans amazn amkzn")


def same(a, b):
    if isinstance(b, float):
        return isinstance(a, (float, int)) and math.isfinite(a) and abs(a-b) <= 1e-6*abs(b)
    return a == b


def write(obj, key, value):
    actual = net.write(obj, key, value)
    check(same(actual, value), "超出写后限差：" + key)
    return actual


def configure(obj, **attrs):
    for key, value in attrs.items():
        write(obj, key, value)


def existing(parent, cls, name=None):
    found = call(parent, "GetContents", (name or "*")+"."+cls, 0)
    check(len(found) == 1, "无法唯一定位：" + (name or cls))
    obj, = found
    check(call(obj, "GetParent") == parent and call(obj, "GetClassName") == cls
          and (not name or net.name(obj) == name), "对象归属不符")
    return obj


def create_or_open(app, build=False):
    if build:
        project, case, grid = net.new_grid(app)
    else:
        project = existing(call(app, "GetCurrentUser"), "IntPrj", net.PROJECT)
        check(call(project, "Activate") == 0 and call(app, "GetActiveProject") == project, "工程激活失败")
        case = existing(call(app, "GetProjectFolder", "study", 0), "IntCase")
        if call(app, "GetActiveStudyCase") is None:
            check(call(case, "Activate") == 0, "算例未激活")
        check(call(app, "GetActiveStudyCase") == case and call(app, "GetActiveScenario") is None,
              "算例或场景不符")
        grid = existing(call(app, "GetProjectFolder", "netdat", 0), "ElmNet", net.GRID)
    equip = call(app, "GetProjectFolder", "equip", int(build))
    check(equip is not None and net.PROJECT == "AIPF_"+spec["id"], "类型库或项目不符")
    m = SimpleNamespace(app=app, project=project, case=case, grid=grid, equip=equip, obj={}, typ={})
    get = net.create if build else existing
    for cls, names in types.items():
        for name in names:
            m.typ[name] = get(equip, cls, name)
    for section, cls in classes.items():
        for row in spec[section]:
            m.obj[row["name"]] = get(grid, cls, row["name"])
    for cls, attr in [("ComLdf", "lf"), ("ComShc", "sc")]:
        setattr(m, attr, net.command(app, case, cls) if build else existing(case, cls))
    if not build:
        verify(m)
    return m


def verify(m):
    app = m.app
    net.check_grids(app, m.project, m.case, m.grid, call(app, "GetProjectFolder", "netdat", 0), empty=False)
    check(call(app, "GetActiveScenario") is None, "存在活动场景")
    paths = {name: net.path(m.project, obj) for name, obj in
             {**m.obj, **m.typ, "case": m.case, "grid": m.grid, "lf": m.lf, "sc": m.sc}.items()}
    for section, cls in classes.items():
        items = call(app, "GetCalcRelevantObjects", "*."+cls, 0)
        check(len(items) == len(spec[section]) and all(items.count(m.obj[x["name"]]) == 1
              for x in spec[section]), "计算相关集合不符：" + cls)
        for row in spec[section]:
            name = row["name"]
            obj = m.obj[name]
            typ = "TYPE_"+name if section == "motors" else row.get("type")
            if typ:
                check(net.get(obj, "typ_id") == m.typ[typ], "类型引用不符：" + name)
            for field, port in ports.get(section, {}).items():
                bus = m.obj[row[field]]
                label = name+"_"+port
                cub = existing(bus, "StaCubic", label)
                check(net.get(obj, port) == cub and net.get(cub, "obj_id") == obj, "接线不符：" + label)
                paths[label] = net.path(m.project, cub)
    contents = sorted(net.path(m.project, o) for o in call(m.grid, "GetContents", "*.*", 1))
    check(contents == sorted(v for v in paths.values() if v.startswith(paths["grid"]+"\\")), "网内对象有增减")
    emit("inventory", paths=paths, elements=len(m.obj), types=len(m.typ), cubicles=len(contents)-len(m.obj),
         scenario=None, reciprocal=True)
    if (lab.ROOT/"spikes/SP-01/output.txt").exists() and not getattr(m, "building", False):
        source = (lab.ROOT/"spikes/SP-01/output.txt").read_text(encoding="utf8")
        baseline, = [r for r in map(json.loads, source.splitlines()) if r["event"] == "inventory"]
        check(paths == baseline["paths"], "跨进程路径变化")


def finish(m, pf):
    lab.window(m.app, pf, "before_deactivate", clear=True)
    rc = call(m.project, "Deactivate")
    idle = call(m.app, "GetActiveProject") is None
    emit("deactivated", project=net.PROJECT, rc=rc, idle=idle, retained=True)
    check(rc == 0 and idle, "停用失败")
