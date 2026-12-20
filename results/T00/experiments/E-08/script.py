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


if __name__ == "__main__":
    with s.run(__file__, "inspect") as db:
        s.sample(db, "inspect", inspect)
