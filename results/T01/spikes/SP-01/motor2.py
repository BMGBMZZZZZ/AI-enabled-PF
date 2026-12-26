"""v0.2 的 M2、M3。候选写入仅针对本轮新建的两种电机类型。"""
from datetime import datetime
import json
import math
import re
import time
from types import SimpleNamespace

import lab
from lab import call, check, emit, net, s
import motor

PROJECT, GRID = "AIPF_T01_MOTOR2", "AIPF_MOTOR2_GRID"
KEYS = motor.KEYS + " amazn amkzn"
PLACEHOLDERS = "anend aiazn amazn amkzn rstr xstr xm rrtrA xrtrA".split()
R = motor.RATINGS
START = dict(ugn=R["ugn"], i_optpn=1, pgn=R["pgn"], aiaznshc=R["aiaznshc"], rtoxshc=R["rtoxshc"])
END = dict(i_mode=0, cosn=R["cosn"], effic=R["effic"])
BACKUP = dict(ugn=R["ugn"], i_optpn=0, sgn=956.938, aiaznshc=R["aiaznshc"], rtoxshc=R["rtoxshc"])


def previous():
    """离线查指定错误；只导出分类和是否点名参数。"""
    records = []
    for file in lab.DB.rglob("*.log"):
        for line in file.read_bytes().splitlines():
            rec = s.classify(line, 51924)
            if rec and rec[:2] == ("2026-12-25 23:51:29.688", "ERROR"):
                text = s.HEADER.match(line)[4].decode("utf8")
                check(not rec[4] and rec[2] == lab.MOTOR_ERROR, "旧错误涉及风险或分类不符")
                records.append(dict(worker=51924, stamp=rec[0], category=rec[2], risk=rec[4],
                                    type_conversion=bool(re.search("变换.*AIPF_mode0.*TypAsmo.*参数问题", text)),
                                    named_attributes=[k for k in KEYS.split() if re.search(r"\b"+k+r"\b", text)]))
    check(len(records) == 1 and records[0]["type_conversion"], "旧错误定位不唯一")
    print(json.dumps(records[0], ensure_ascii=False))
    return records[0]


def cleanup(app):
    net.PROJECT, net.GRID = motor.PROJECT, motor.GRID
    user = call(app, "GetCurrentUser")
    items = call(user, "GetContents", motor.PROJECT+".IntPrj", 0)
    emit("previous_project", name=motor.PROJECT, count=len(items))
    if not items:
        return
    if (len(items) != 1 or call(items[0], "GetParent") != user or
            net.value(items[0]) != ["IntPrj", motor.PROJECT]):
        emit("retained", name=motor.PROJECT, reason="工程身份未确认")
        return
    project, = items
    check(call(project, "Activate") == 0 and call(app, "GetActiveProject") == project, "核对前次工程失败")
    grids = call(project, "GetContents", motor.GRID+".ElmNet", 1)
    confirmed = (len(grids) == 1 and net.name(grids[0]) == motor.GRID and
                 call(grids[0], "GetParent") == call(app, "GetProjectFolder", "netdat", 0))
    emit("previous_identity", project=net.path(project, project),
         grids=[net.path(project, g) for g in grids], confirmed=confirmed)
    if confirmed:
        net.delete(app, project)
    else:
        check(call(project, "Deactivate") == 0 and call(app, "GetActiveProject") is None, "停用失败")
        emit("retained", name=motor.PROJECT, reason="无法核对前次试验电网")


def consistency(values, stage):
    sync = 60*values["frequ"]/values["nppol"]
    derived = values["sgn"]*values["cosn"]*values["effic"]/100
    delta = motor.relative(derived, values["pgn"])
    ok = (values["i_mode"] == 1 and 0 < values["anend"] < sync and 0 < values["effic"] < 100
          and 0 < values["cosn"] <= 1 and delta <= 1e-6)
    emit("consistency", stage=stage, sync_rpm=sync, rpm=values["anend"], efficiency_pct=values["effic"],
         pgn_kw=values["pgn"], derived_kw=derived, relative=delta, matches=ok)
    return ok


class TypeTrial:
    read = motor.Observation.read

    def __init__(self, m, pf, choice):
        check(net.PROJECT == PROJECT and call(m.app, "GetActiveProject") == m.project
              and net.name(m.project) == PROJECT and choice in ("A", "B"), "超出专项权限")
        self.m, self.pf, self.choice = m, pf, choice
        self.tag = "A0" if choice == "A" else "B1"
        self.name = "AIPF_M2_" + choice
        self.obj = net.create(m.equip, "TypAsmo", self.name)
        emit("type_path", tag=self.tag, path=net.path(m.project, self.obj))
        self.meta = net.inspect(self.obj, KEYS, "motor_initial")
        self.keys = KEYS.split()
        check(all(self.meta.values()), "缺失专项属性")
        self.initial = {k: x["value"] for k, x in self.meta.items()}
        check(self.initial["i_mode"] == 1, "新类型初始模式不符")
        for k, unit in dict(ugn="kV", pgn="kW", sgn="kVA", cosn="", effic="%", anend="rpm",
                            frequ="Hz", aiaznshc="p.u.", rtoxshc="").items():
            check(self.meta[k]["unit"].strip() == unit, "单位异常：" + k)
        self.errors, self.mismatch = [], []
        self.pending = list(({**START, **END} if choice == "A" else BACKUP).items())

    def write(self, key, target):
        check(self.pending.pop(0) == (key, target) and net.PROJECT == PROJECT and
              net.value(self.obj) == ["TypAsmo", self.name], "专项类型或写入顺序错误")
        lab.window(self.m.app, self.pf, self.tag + "-before-" + key, clear=True)
        emit("observation_only", tag=self.tag, key=key, requested=target, mismatch_allowed=True)
        timing = {}
        old = s.expected_rejection
        count = len(self.errors)

        def scoped(record, unused):
            if record[1] != "ERROR" or record[2] != lab.MOTOR_ERROR or record[4]:
                return False
            ms = round(datetime.fromisoformat(record[0]).timestamp()*1000)
            if not timing["start_ms"]-1000 <= ms <= timing["end_ms"]+1000:
                return False
            self.errors.append(key)
            emit("motor_error_observed", object=self.name, key=key, stamp=record[0], category=record[2],
                 begin_ms=timing["start_ms"], end_ms=timing["end_ms"], disqualified=True)
            return True

        # 实测 SetAttribute 的起止，不给读取和其他类型的写入单独开例外。
        s._timed(self.obj, "SetAttribute", key, target, trial=timing)
        s.expected_rejection = scoped
        try:
            s._guard()
            value = net.get(self.obj, key)
            ok = (math.isclose(target, value, rel_tol=1e-6) if isinstance(target, float) else value == target)
            if not ok:
                self.mismatch.append(key)
            emit("write", obj=["TypAsmo", self.name], key=key, requested=target, readback=value,
                 description=self.meta[key]["description"], unit=self.meta[key]["unit"], matches=ok, **timing)
            check("failure" not in timing, "类型写入产生接口异常")
            values = self.read("after_" + key)
            self.messages(key, count, timing)
            time.sleep(max(0, (timing["end_ms"]+1002-s.now_ms())/1000))
            s._guard()
        finally:
            s.expected_rejection = old
        return values

    def messages(self, key, count, timing):
        # 原生窗口若重复报同一条类型转换错误，须核对对象、时段、工作库记录和风险。
        window = call(self.m.app, "GetOutputWindow")
        call(window, "Flush")
        kinds = self.pf.OutputWindow.MessageType
        errors = call(window, "GetContent", kinds.Error)
        warnings = call(window, "GetContent", kinds.Warn)
        within = s.now_ms() <= timing["end_ms"]+1000
        paired = within and len(errors) <= len(self.errors)-count and all(
            self.name in msg and "参数问题" in msg and "变换" in msg for msg in errors)
        risks = any(s.RISK.search(x) or lab.EXTRA_RISK.search(x) or lab.zero_substitution(x)
                    for x in warnings+errors)
        emit("observation_window", tag=self.tag, key=key, errors=len(errors), warnings=len(warnings),
             categories=[s.warning_category(x) for x in warnings], paired_errors=len(errors) if paired else 0,
             risk=risks)
        check(not risks and (not errors or paired), "类型写入出现未经授权的窗口错误或风险")
        call(window, "Clear")
        call(window, "Flush")
        check(not call(window, "GetContent", kinds.Error) and not call(window, "GetContent", kinds.Warn),
              "窗口未清空")


def changes(a, b):
    return {k: [a[k], b[k]] for k in PLACEHOLDERS if a[k] != b[k]}


def experiment(m, pf):
    a = TypeTrial(m, pf, "A")
    for key, target in START.items():
        before = a.write(key, target)
    if not consistency(before, "M2-2b"):
        return "M2-2b"
    switched = a.write("i_mode", 0)
    intermediate = a.write("cosn", R["cosn"])
    a.write("effic", R["effic"])
    final = a.read("M2-2e")
    emit("placeholders", keys=PLACEHOLDERS, initial={k: before[k] for k in PLACEHOLDERS},
         switch=changes(before, switched), cosn=changes(switched, intermediate), effic=changes(intermediate, final))
    ok = motor.rated(a, "M2-2e", final) and not a.errors and not a.mismatch
    emit("candidate", choice="A", eligible=ok, errors=a.errors, mismatches=a.mismatch, order=list(START)+list(END))
    if ok:
        return motor.m3(m, pf, a)
    b = TypeTrial(m, pf, "B")
    for key, value in BACKUP.items():
        b.write(key, value)
    backup = b.read("M2-3")
    emit("candidate", choice="B", eligible=False, errors=b.errors, mismatches=b.mismatch, order=list(BACKUP),
         sgn_relative=motor.relative(backup["sgn"], BACKUP["sgn"]), observation_only=True)
    motor.minimal_grid(m, b)
    motor.contribution(m, pf, b, "M3-b-observation", 6)
    b.read("M3-b-observation-final")
    return "M2-3"


def trial(app, pf):
    cleanup(app)
    net.PROJECT, net.GRID = PROJECT, GRID
    project, case, grid = net.new_grid(app)
    m = SimpleNamespace(app=app, project=project, case=case, grid=grid,
                        equip=call(app, "GetProjectFolder", "equip", 1))
    stop = experiment(m, pf)
    emit("motor_gate", stopped=stop, passed=stop is None)
    lab.window(app, pf, "before_delete", clear=True)
    check(call(app, "GetActiveProject") == project and net.name(grid) == GRID
          and call(project, "GetContents", GRID+".ElmNet", 1) == [grid], "专项工程清理前身份不符")
    net.delete(app, project)
