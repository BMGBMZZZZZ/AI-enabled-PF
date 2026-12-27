"""单相接地的补测范围。只按原工况和故障所在的实际母线选择端口。"""
from neutral import require, state


CASES_TO_OBSERVE = ("N02-C01", "N02-C02", "N02-C03", "N02-C04", "N02-C05",
                    "N03-C03", "N11-C01", "N11-C02")
ENDS = {"lines": (("frm", "bus1"), ("to", "bus2")),
        "trafos": (("hv", "bushv"), ("lv", "buslv")),
        "ext_grids": (("bus", "bus1"),), "motors": (("bus", "bus1"),),
        "switches": (("bus", "bus1"), ("element", "bus2"))}
CHANNELS = (("Ikss", "ABC"), ("phii", "ABC"), ("ip", "A"), ("Ik", "A"), ("Ith", "A"))


def connected(d, case, loc):
    """不合并等电位节点。停运、开断端省略，最小方式未计入的在运电机仍列观察。"""
    off, sw = state(d, case)
    opened = {(q["element"], q["bus"]) for q in d["switches"] if q["kind"] != "bus_bus" and not sw[q["name"]]}
    result = []
    for section, ends in ENDS.items():
        for x in d[section]:
            name = x["name"]
            if section == "switches" and (x["kind"] != "bus_bus" or not sw[name]):
                continue
            if name in off or (name, loc) in opened:
                continue
            for field, port in ends:
                if x[field] == loc:
                    result.append((name, port))
    require(result and len(result) == len({k for k, p in result}), "单相端口为空或重名")
    return sorted(result)


def attributes(port):
    end = ":"+port if port else ""
    return {"m:"+v+end+":"+ph: "deg" if v == "phii" else "kA" for v, phases in CHANNELS for ph in phases}
