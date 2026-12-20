"""E-08 只改本次实验工程的负荷功率显示设置，测量 API 两种访问模式。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import network as net
import session as s
from session import call, check, emit


def snapshot(m, label):
    mode = call(m.app, "IsAttributeModeInternal")
    load = net.inspect(m.load, "plini qlini", "load_attributes")
    line = net.inspect(m.line, "dline", "line_attributes")
    emit("snapshot", label=label, internal=mode, power=load["plini"], length=line["dline"])
    return load["plini"], line["dline"]


def settings(m):
    net.inspect(m.project, "pPrjSettings cspqexp clenexp", "project_units")
    candidates = call(m.project, "GetContents", "*.SetPrj", 1)
    if call(m.project, "HasAttribute", "pPrjSettings"):
        linked = net.get(m.project, "pPrjSettings")
        if linked is not None and linked not in candidates:
            candidates.append(linked)
    emit("settings", candidates=[net.path(m.project, x) for x in candidates])
    for obj in candidates:
        net.inspect(obj, "cspqexp clenexp cspqexpgen ldfPowerExp shcPowerExp ilenunit", "prefixes")
    return candidates


def inspect(app, pf):
    m = net.build(app)
    settings(m)
    snapshot(m, "initial")
    net.delete(app, m.project)


def switch(app, internal):
    call(app, "SetAttributeModeInternal", int(internal))
    actual = call(app, "IsAttributeModeInternal")
    emit("mode", requested=int(internal), readback=actual)
    check(actual == internal, "属性访问模式回读不符")


def display_check(m, label):
    power, length = snapshot(m, label)
    factor = {"kW": 0.001, "MW": 1.0}
    check(power["unit"] in factor and length["unit"] == "km", "显示单位未核实")
    mw = power["value"] * factor[power["unit"]]
    emit("normalized", label=label, power_mw=mw, length_km=length["value"])
    check(mw == 3.0 and length["value"] == 2.0, "显示值换算不一致")
    return power


def compare(app, pf):
    m = net.build(app)
    config, = settings(m)
    check(net.get(m.project, "pPrjSettings") == config, "设置对象与项目引用不一致")
    original = net.get(config, "cspqexp")
    kilo = net.get(config, "clenexp")
    initial_mode = call(app, "IsAttributeModeInternal")
    check(original == "M" and kilo == "k" and initial_mode == 0, "单位盘点与初始状态不符")
    try:
        first = display_check(m, "display-M")
        switch(app, True)
        raw_m, length_m = snapshot(m, "internal-M")
        switch(app, False)
        net.write(config, "cspqexp", kilo)
        net.inspect(m.project, "cspqexp clenexp", "project_after")
        shown = display_check(m, "display-k")
        net.write(m.load, "plini", shown["value"])
        switch(app, True)
        raw_k, length_k = snapshot(m, "internal-k")
        emit("unit_comparison", display_changed=first["unit"] != shown["unit"],
             same_internal_power=raw_k["value"] == raw_m["value"],
             same_internal_length=length_k["value"] == length_m["value"])
        check(raw_k["value"] == raw_m["value"] and length_k["value"] == length_m["value"],
              "切换显示后内部数值不一致")
        net.write(m.load, "plini", raw_m["value"])
        switch(app, False)
        display_check(m, "after-internal-write")
    finally:
        switch(app, initial_mode)
        net.write(config, "cspqexp", original)
        net.inspect(m.project, "cspqexp clenexp", "project_restored")
        check(display_check(m, "restored") == first, "显示单位恢复不一致")
    net.loadflow(m, pf)
    net.delete(app, m.project)


if __name__ == "__main__":
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    check(stage in ("", "inspect"), "仅支持 inspect 或无参数")
    with s.run(__file__, stage) as db:
        s.sample(db, stage or "units", inspect if stage else compare)
