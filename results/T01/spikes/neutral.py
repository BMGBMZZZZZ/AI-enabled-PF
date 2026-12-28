"""T01 中立网络输入、逐点计划和电气岛独立核算。仅使用案例定义，不读参考值。"""
import csv
import hashlib
import json
from pathlib import Path

CASES = Path(__file__).resolve().parents[3]/"cases"
NETWORKS = {f.stem.split("_", 1)[0]: f for f in sorted((CASES/"networks").glob("*.json"))}
SECTIONS = ("buses", "ext_grids", "trafos", "trafos3w", "lines", "loads", "motors",
            "shunts", "sync_gens", "converters", "switches")
TYPES = ("line_types", "trafo_types", "trafo3w_types")
METADATA = ("schema", "id", "title", "purpose", "data_status", "f_hz")
ENDPOINTS = {"lines": ("frm", "to"), "trafos": ("hv", "lv"), "trafos3w": ("hv", "mv", "lv")}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inputs():
    manifest = (CASES/"MANIFEST.sha256").read_text(encoding="utf-8-sig").splitlines()
    require(len(manifest) == 25 and len(NETWORKS) == 12, "案例文件数发生变化")
    for line in manifest:
        expected, name = line.split("  ", 1)
        data = (CASES/name).read_bytes()
        require(expected in {hashlib.sha256(raw).hexdigest() for raw in
                              (data, data.replace(b"\r\n", b"\n"), data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))},
                "案例摘要不符：" + name)


def network(code):
    path = NETWORKS[code]
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    require(set(data) == set(SECTIONS + TYPES + METADATA) and data["id"] == path.stem
            and data["schema"] == "pf-neutral-network/1.0", "中立网络版本或字段不符")
    names = [row["name"] for s in SECTIONS for row in data[s]] + [k for s in TYPES for k in data[s]]
    require(len(names) == len(set(names)), "对象名重复")
    return data


def suite(file="core"):
    with (CASES/"suites"/(file+".csv")).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    by_id = {r["case_id"]: r for r in rows}
    require(len(rows) == len(by_id), "重复的工况键")
    return by_id


def split(text):
    return text.split(";") if text else []


def faults(data, case):
    if case["calc"] == "lf":
        return []
    loc = case["sc_locations"]
    buses = [b["name"] for b in data["buses"]] if loc == "all_buses" else split(loc)
    plan = [(bus, ft) for ft in split(case["sc_fault_types"]) for bus in buses]
    require(case["calc"] == "lf+sc" and case["sc_method"] == "iec60909" and plan
            and case["sc_minmax"] in ("max", "min") and len(plan) == len(set(plan)), "故障计划异常")
    return plan


def state(data, case):
    require(case["network"] == data["id"], "网络与工况不符")
    off = set(split(case["outage"]))
    sw = {r["name"]: r["closed"] for r in data["switches"]}
    require(off <= {x["name"] for s in SECTIONS[1:-1] for x in data[s]}, "未知停运元件")
    for token in split(case["switch_overrides"]):
        name, action = token.split("=")
        require(name in sw, "未知开关")
        sw[name] = {"closed": True, "open": False}[action]
    return off, sw


def islands(data, case):
    """按端口断开、母联和停运建立连通分量。编号不依赖 PF 内部排序。"""
    off, sw = state(data, case)
    graph = {x["name"]: set() for x in data["buses"]}
    isolated = set()
    for r in data["switches"]:
        a, b = r["bus"], r["element"]
        if r["kind"] == "bus_bus":
            if sw[r["name"]]:
                graph[a].add(b)
                graph[b].add(a)
        elif not sw[r["name"]]:
            isolated.add((b, a))
    for section, ends in ENDPOINTS.items():
        for x in data[section]:
            if x["name"] in off:
                continue
            connected = {x[k] for k in ends if (x["name"], x[k]) not in isolated}
            for bus in connected:
                graph[bus].update(connected - {bus})
    groups = []
    remaining = set(graph)
    while remaining:
        todo, buses = {min(remaining)}, set()
        while todo:
            u = todo.pop()
            buses.add(u)
            todo.update(graph[u] - buses)
        remaining -= buses

        def active(kind):
            return [x for x in data[kind] if x["bus"] in buses and x["name"] not in off
                    and (x["name"], x["bus"]) not in isolated]

        grid, sg, inv = (active(k) for k in ("ext_grids", "sync_gens", "converters"))
        ref = [x["name"] for x in grid] + [x["name"] for x in sg+inv if x["name"] == case["reference_source"]
                                           and x.get("control", "grid_forming") == "grid_forming"]
        groups.append(dict(buses=sorted(buses), reference=ref, external=[x["name"] for x in grid],
                           synchronous=[x["name"] for x in sg], converters=[x["name"] for x in inv],
                           missing_limit=[x["name"] for x in inv if x["k_limit"] is None],
                           loads=[x["name"] for x in active("loads")+active("motors")],
                           converter_only=bool(inv and not (grid or sg))))
    return groups
