"""分路热效应的补测计划。只从中立拓扑寻找故障母线朝向电源的各个端口。"""
from collections import defaultdict

from neutral import ENDPOINTS, islands, require, state


# 只覆盖列出的五个树状网络；不重复 SP-04 的低压试验或 N10 的调度越限工况。
TEST_CASES = ("N03-C01", "N03-C03", "N04-C01", "N04-C02", "N07-C01", "N07-C03",
              "N09-C01", "N09-C02", "N11-C01")
PORTS = {"lines": ("bus1","bus2"), "trafos": ("bushv","buslv"), "trafos3w": ("bushv","busmv","buslv")}


def incident(data, case, loc):
    """以设备为中间节点，三绕组按一个三端设备处理。树上从故障点至每台源的来路唯一。"""
    require(case["case_id"] in TEST_CASES, "不在分路观察清单中")
    off, sw = state(data, case)
    group, = [g for g in islands(data, case) if loc in g["buses"]]
    require(group["reference"] and not group["missing_limit"], "电源资料不足")
    graph = defaultdict(list)
    opened = set()
    for q in data["switches"]:
        require(q["kind"] != "bus_bus", "本补测不跨母联")
        if not sw[q["name"]]:
            opened.add((q["element"], q["bus"]))
    first = {}
    for kind, keys in ENDPOINTS.items():
        for el in data[kind]:
            name = el["name"]
            for k, port in zip(keys, PORTS[kind], strict=True):
                b = el[k]
                if name not in off and (name, b) not in opened and b in group["buses"]:
                    graph[name].append(b)
                    graph[b].append(name)
                    if b == loc:
                        first[name] = port
    require(sum(map(len, graph.values())) == 2*(len(graph)-1) and loc in graph, "补测范围非树状")
    source = {}
    for kind in ("ext_grids", "sync_gens", "converters", "motors"):
        for item in data[kind]:
            name, b = item["name"], item["bus"]
            if b in group["buses"] and name not in off and (name, b) not in opened:
                source[name] = b
    parents = {loc: None}
    todo = [loc]
    while todo:
        node = todo.pop()
        for other in graph[node]:
            if other not in parents:
                parents[other] = node
                todo.append(other)
    require(set(graph) == set(parents), "来路不连通")
    by_port = defaultdict(list)
    for name, node in source.items():
        if node == loc:
            by_port[name, "bus1"].append(name)
            continue
        while parents[node] != loc:
            node = parents[node]
        by_port[node, first[node]].append(name)
    require(by_port, "缺少带电来路")
    return [dict(element=n, port=p, sources=sorted(v)) for (n,p),v in sorted(by_port.items())]
