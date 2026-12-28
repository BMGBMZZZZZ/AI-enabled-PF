"""T01 路径三的固定现场步骤。一次命令至多运行本阶段的隔离工作进程。"""
import argparse
from contextlib import contextmanager
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dispatch
from lab import call, check, emit, net
from models import construct, project
from n01 import configure, motor_keys, same, write
import neutral
from readback import audit
import rework_session as session
from solve import LF
from study import FULL, IEC, calculate, commands, execute, lf_results, read, short_one


N02_ORDER = ("N02-C01", "N02-C03", "N02-C05", "N02-C01")
N04_CASES = ("N04-C01", "N04-C02")
SYNC_FIELDS = "sgn ugn frequ cosn rstr xdss xdsss xl xqss x2sy r2sy"


def checkpoint(m, label):
    operating = dispatch.snapshot(m, label)
    options = {name: {key: net.value(net.get(cmd, key)) for key in keys}
               for name, cmd, keys in (("loadflow", m.lf, LF), ("shortcircuit", m.sc, {**IEC, **FULL}))}
    mode = call(m.app, "IsAttributeModeInternal")
    variants = call(m.app, "GetActiveNetworkVariations")
    stage = call(m.app, "GetRecordingStage")
    controls = {name: {key: net.value(net.get(m.obj[name], key)) for key in
                       ("rembar", "psym", "usetp", "outserv", "i_ctrl", "selBus", "uset_mode", "imode", "i_droop")}
                for name in m.controls}
    check(mode and not variants and stage is None, "访问模式或基线变体异常")
    emit("baseline_checkpoint", label=label, network=m.data["id"], paths=m.paths, options=options,
         operating=operating, controls=controls, internal=mode, variations=0, recording_stage=None)


class RestoreReadFailure:
    """只替代这一次恢复回读；实际的 PF 写入仍在 N02 专用失败样本库内执行。"""
    def __init__(self, command):
        self.command = command
        self.armed = False

    def __getattr__(self, name):
        return getattr(self.command, name)

    def GetAttribute(self, key):
        if self.armed and key == "iopt_lim":
            self.armed = False
            emit("injected_failure", kind="command_restore_read", attribute=key,
                 called_native_get=False)
            raise RuntimeError("试验注入：恢复后读值不可得")
        return self.command.GetAttribute(key)


def p03_stop(app, pf):
    construct(app, pf, ["N02"])
    cases = neutral.suite()
    with project(app, pf, "N02") as m:
        audit(m)
        checkpoint(m, "before_failure")
        with commands(m), session.operating_case(m, cases[N02_ORDER[0]]) as groups:
            calculate(m, cases[N02_ORDER[0]], groups, run="p03-not-admissible")
        with session.operating_case(m, cases[N02_ORDER[1]]):
            command = RestoreReadFailure(m.lf)
            with session.command_restore(command, ("iopt_lim",)):
                write(command, "iopt_lim", 1)
                command.armed = True
        raise RuntimeError("试验要求隔离但执行路径仍可继续")


def p04_rebuild(app, pf):
    construct(app, pf, ["N02"])
    cases = neutral.suite()
    with project(app, pf, "N02") as m:
        audit(m)
        checkpoint(m, "rebuilt")
        result = []
        with commands(m):
            for cid in N02_ORDER:
                with session.operating_case(m, cases[cid]) as groups:
                    result.append(calculate(m, cases[cid], groups, run="p04-rebuilt"))
        emit("rebuild_repeat", cases=N02_ORDER, matches=result[0] == result[-1])
        check(result[0] == result[-1], "N02 首尾基线结果不一致")
        checkpoint(m, "after_cases")
        audit(m)


def reopen(app, pf, code):
    with project(app, pf, code) as m:
        audit(m)
        checkpoint(m, "reopened")
        if code == "N01":
            motor, = m.data["motors"]
            net.inspect(m.typ["TYPE_" + motor["name"]], motor_keys, "motor_reopened")
    # 现场脚本只清理由本轮已录用阶段构建的同名工程，留在专用库的回收站。
    check(call(m.project, "Activate") == 0 and call(app, "GetActiveProject") == m.project,
          "清理前工程身份不符")
    net.delete(app, m.project)


def p04_reopen(app, pf):
    reopen(app, pf, "N02")


@contextmanager
def test_type(app, name, cls):
    net.PROJECT = "AIPF_T01_" + name
    net.GRID = "AIPF_" + name + "_GRID"
    prj, _, _ = net.new_grid(app)
    item = net.create(call(app, "GetProjectFolder", "equip", 1), cls, "AIPF_" + name + "_TYPE")
    emit("probe_type", full_path=net.path(prj, item), cls=cls)
    try:
        yield item
    except Exception:
        emit("quarantine", name=net.PROJECT, reason="未核实的专项样本")
        if call(app, "GetActiveProject") == prj and call(app, "GetActiveScenario") is None:
            rc = call(prj, "Deactivate")
            emit("deactivated", project=net.PROJECT, rc=rc, idle=call(app, "GetActiveProject") is None,
                 retained=True, quarantine=True)
        raise
    net.delete(app, prj)


def p01_default(app, pf):
    motor, = neutral.network("N01")["motors"]
    with test_type(app, "MOTOR_MODE", "TypAsmo") as typ:
        old = net.inspect(typ, motor_keys, "default_motor")
        check(old["i_mode"]["value"] == 1 and old["cosn"]["unit"].strip() == "", "电机模式或单位不同")
        write(typ, "ugn", float(motor["un_kv"]))
        prior = net.get(typ, "cosn")
        write(typ, "cosn", motor["cos_phi"])
        # 若行为发生变化，也只恢复初值并留证，不能由一次回读开放此属性。
        write(typ, "cosn", prior)
        emit("probe_returned", attribute="cosn", change_authorized=False)


def p01_motor(app, pf):
    construct(app, pf, ["N01"])
    case = neutral.suite()["N01-C01"]
    with project(app, pf, "N01") as m:
        audit(m)
        checkpoint(m, "motor_clean")
        motor, = m.data["motors"]
        name, bus = motor["name"], motor["bus"]
        typ = m.typ["TYPE_" + name]
        fields = net.inspect(typ, motor_keys, "motor_baseline")
        original = {key: v["value"] for key, v in fields.items() if v is not None}
        check(original["i_mode"] == 0 and original["i_optpn"] == 1 and original["i_trans"] == 0
              and fields["aiaznshc"]["unit"].strip() == "p.u." and original["aiaznshc"] == motor["i_lr_pu"],
              "方案 A 的类型状态或单位不符")
        current = []
        with commands(m), session.operating_case(m, case) as groups:
            configure(m.sc, **{k: v for k, v in IEC.items() if k != "shcobj"})
            group, = [g for g in groups if bus in g["buses"]]
            for label, value in (("before", original["aiaznshc"]), ("trial", 5.), ("restored", original["aiaznshc"])):
                if label != "before":
                    write(typ, "aiaznshc", value)
                observed = net.inspect(typ, motor_keys, "motor_linkage")
                differences = [k for k, v in original.items() if k != "aiaznshc" and observed[k]["value"] != v]
                emit("motor_type_check", stage=label, requested=value, differences=differences)
                check(not differences and same(observed["aiaznshc"]["value"], value), "堵转倍数的联动超出范围")
                execute(m, "lf", "motor-" + label + "-lf", LF)
                lf = lf_results(m, case["case_id"], groups)
                short_one(m, case, lf, bus, "3ph", group)
                key = "m:Ikss:bus1"
                amps = 1000 * read(m, name, [key])[key]
                rated = original["sgn"] / (math.sqrt(3) * original["ugn"])
                hand = 1.10 * value * rated
                ok = abs(amps / hand - 1) <= .01
                emit("motor_contribution", stage=label, measured_a=amps, hand_a=hand, matches=ok,
                     variable=key, path=m.paths[name], fault_bus=bus)
                check(ok, "堵转倍数与自身电流不符")
                current.append(amps)
        check(current[0] == current[-1] and current[1] < current[0], "恢复后电机贡献不一致")
        audit(m)
        checkpoint(m, "motor_restored")


def p01_reopen(app, pf):
    reopen(app, pf, "N01")


def p02_ordinary(app, pf):
    source = neutral.network("N04")["sync_gens"][0]
    with test_type(app, "SYNC_UNSAT", "TypSym") as typ:
        # 与原试验同额定点、相同写入次序；不调整漏抗消除错误。
        configure(typ, sgn=source["sn_mva"], ugn=float(source["un_kv"]),
                  cosn=source["cos_phi_n"], rstr=source["ra_pu"])
        fields = net.inspect(typ, SYNC_FIELDS, "ordinary_before")
        check(fields["xdss"]["unit"].strip() == "p.u." and fields["xdsss"]["unit"].strip() == "p.u.",
              "同步机次暂态电抗单位不符")
        write(typ, "xdss", source["xd2_pu"])
        net.inspect(typ, SYNC_FIELDS, "ordinary_after")
        write(typ, "xdss", fields["xdss"]["value"])
        emit("probe_returned", attribute="xdss", change_authorized=False)


def n04_rebuild(app, pf):
    construct(app, pf, ["N04"])
    cases = neutral.suite()
    with project(app, pf, "N04") as m:
        audit(m)
        checkpoint(m, "n04_clean")
        with commands(m, complete=True):
            for cid in N04_CASES:
                case = cases[cid]
                plan = neutral.faults(m.data, case)
                with session.operating_case(m, case) as groups:
                    lf = calculate(m, case, groups, run="n04-new-library")
                    configure(m.sc, **{k: v for k, v in FULL.items() if k != "shcobj"})
                    net.inspect(m.sc, "ildfinit iopt_tap iIgnLoad iIgnShnt iIgnLneCap iIgnTrfMag maxiter curerr",
                                "command_context")
                    for bus, fault in plan:
                        group, = [g for g in groups if bus in g["buses"]]
                        short_one(m, case, lf, bus, fault, group, complete=True)
                    emit("coverage", case_id=cid, complete=True, planned=len(plan), completed=len(plan),
                         failed=0, unevaluated=0, run="n04-new-library")
        checkpoint(m, "n04_restored")
        audit(m)


def n04_reopen(app, pf):
    reopen(app, pf, "N04")


STAGES = {
    "p03-stop": ("db-n02-failed", p03_stop, True, "N02"),
    "p04-rebuild": ("db-n02-rebuilt", p04_rebuild, True, "N02"),
    "p04-reopen": ("db-n02-rebuilt", p04_reopen, False, "N02"),
    "p01-default": ("db-motor-default", p01_default, True, "N01"),
    "p01-motor": ("db-motor-verified", p01_motor, True, "N01"),
    "p01-reopen": ("db-motor-verified", p01_reopen, False, "N01"),
    "p02-ordinary": ("db-sync-ordinary", p02_ordinary, True, "N04"),
    "n04-rebuild": ("db-n04-rebuilt", n04_rebuild, True, "N04"),
    "n04-reopen": ("db-n04-rebuilt", n04_reopen, False, "N04"),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", help="唯一运行编号，仅小写字母、数字和连字符")
    parser.add_argument("phase", choices=STAGES)
    args = parser.parse_args()
    check(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", args.run), "运行编号不合法")
    library, action, fresh, network = STAGES[args.phase]
    spikes = Path(__file__).resolve().parent
    sources = ["guarded.py", "rework_session.py", "rework.py", "lab.py", "models.py", "n01.py", "neutral.py",
               "readback.py", "dispatch.py", "study.py", "solve.py"]
    t00 = spikes.parents[1] / "T00" / "experiments"
    sources = [spikes / p for p in sources] + [t00 / p for p in ("network.py", "probe.py", "session.py")]
    inputs = [neutral.NETWORKS[network], neutral.CASES / "suites/core.csv", neutral.CASES / "MANIFEST.sha256"]
    session.run(session.LOCAL / args.run, args.phase, library, action, fresh=fresh, inputs=inputs + sources)


if __name__ == "__main__":
    main()
