"""离线复核的公共读取逻辑。派生表只使用登记的原始文件，不按最后一次尝试自动选取。"""
from collections import defaultdict
import json
import math

from evidence import ROOT, digest, lf_bytes, source, table
from neutral import require


def logfile(number,stage=""):
    return source(number).with_name("output"+("-"+stage if stage else "")+".txt")


def raw(path):
    name = path.relative_to(ROOT).as_posix()
    def fields(items):
        result = dict(items)
        if len(result)!=len(items):
            raise ValueError("原文含重复字段："+ref)
        return result
    def number(text):
        value = float(text)
        if not math.isfinite(value):
            raise ValueError("原文含非有限数值："+ref)
        return value
    result = []
    for i,line in enumerate(lf_bytes(path).splitlines(),1):
        ref = f"{name}:{i}"
        record = json.loads(line,object_pairs_hook=fields,parse_constant=number,parse_float=number)
        require(isinstance(record,dict) and "event" in record and "line" not in record and "ref" not in record,
                "事件或定位字段不符："+ref)
        result.append(dict(record,line=i,ref=ref))
    return result


def unique(rows,keys):
    rows = list(rows)
    result = {tuple(r[k] for k in keys.split()):r for r in rows}
    require(len(rows)==len(result),"重复记录："+keys)
    return result


def matches(actual,expected):
    if isinstance(actual,bool) or isinstance(expected,bool):
        return actual is expected
    if isinstance(expected,float):
        return (isinstance(actual,(float,int)) and math.isfinite(actual) and math.isfinite(expected)
                and abs(actual-expected)<=1e-6*abs(expected))
    return actual==expected


def same(a,b):
    """核对原始记录的类型和值，嵌套字段也不将布尔值等同于整数。"""
    return json.dumps(a,sort_keys=True,allow_nan=False)==json.dumps(b,sort_keys=True,allow_nan=False)


def validate(rows):
    """只认父进程已完成、调用成功、有对应消息窗口和立即回读的批次。"""
    origin = rows[0]["ref"]
    require(rows[0]["event"]=="run" and rows[-1]["event"]=="complete","未完成："+origin)
    exits = [r for r in rows if r["event"]=="exit"]
    require(len(exits)==1 and same(exits[0]["exit_code"],0) and exits[0]["done"] is True and
            exits[0]["timeout"] is False and exits[0]["release_timeout"] is False,"工作进程异常："+origin)
    for w in exits[0]["workspace_log"]["warnings"]:
        require(not w["stop"] and len(w["calls"])==1 and w["level"]=="WARN","工作库告警未闭合："+origin)
    modes = [r for r in rows if r["event"]=="mode"]
    original, = [r["mode"] for r in rows if r["event"]=="original_mode"]
    require(type(original) is bool and same([(r["requested"],r["readback"]) for r in modes],
            [(1,True),(original,original)]),"访问模式切换异常："+origin)
    connections = [r for r in rows if r["event"]=="connected"]
    require(len(connections)==1 and all(connections[0][k] is True for k in
            ("workspace_matches","installation_matches","no_project")),"库或安装不符："+origin)
    saved = defaultdict(list)
    for i,r in enumerate(rows):
        e, ref = r["event"], r["ref"]
        if e=="write":
            require(r["matches"] is True and type(r["requested"]) is type(r["readback"])
                    and matches(r["readback"],r["requested"]),"写入回读不符："+ref)
        elif e=="window":
            require(not (r["errors"] or r["risks"] or r["zero_substitution"] or r["categories"].get("未收敛"))
                    and sum(r["categories"].values())==r["warnings"],"窗口不合格："+ref)
        elif e=="solve":
            require(all(type(r[k]) is int for k in ("before","rc","valid")) and
                    (r["before"],r["rc"],r["valid"])==(0,0,1) and r.get("accepted",True) is True
                    and "failure" not in r.get("trial",{}),"求解未准入："+ref)
            require([x["event"] for x in rows[i-2:i+2]]==["options","window","solve","window"]
                    and rows[i-2]["label"]==rows[i+1]["label"]==r["label"]
                    and rows[i-1]["label"]==r["label"]+"-before","消息窗口或选项错位："+ref)
        elif e=="measurement":
            for attr,t in r["fields"].items():
                if t is None:
                    continue
                require(type(t["value"]) in (int,float) and math.isfinite(t["value"]) and t["unit"].strip(),
                        "结果或单位无效："+ref)
                if attr.split(":")[1] in ("I","u","Ikss","ip","Ib","Ith","Ik","Skss","loading"):
                    require(t["value"]>=0,"负幅值："+ref)
        elif e=="saved":
            saved[tuple(r["obj"])].append(r["values"])
        elif e=="options":
            require(not r["differences"],"参数变化："+ref)
            if r["label"]=="restored":
                prior = saved[tuple(r["command"])]
                require(prior and same(prior.pop(),r["current"]),"保存和恢复不符："+ref)
                after = rows[i+1]
                require(after["event"]=="restore" and after["verified"] is True and after["obj"]==r["command"],
                        "恢复未核验："+ref)
        elif e in ("restored_state","readback_summary","topology"):
            require(not r.get("differences") and r.get("verified",True) is True,"工况或回读不符："+ref)
        elif e=="timing":
            prior = rows[i-1]
            times = [r[k] for k in ("setup_s","calculation_and_readout_s","teardown_s")]
            require(prior["event"]=="restored_state" and prior["case_id"]==r["case_id"]
                    and 0<=prior["seconds"]<=r["teardown_s"] and min(times)>0
                    and sum(times)<=r["total_s"] and math.isfinite(r["total_s"]), "分段计时或恢复次序不符："+ref)
        elif e in ("partition","comparison","consistency"):
            require(r["matches"] is True,"对象或拓扑不符："+ref)
        elif e=="deactivated":
            require(same(r["rc"],0) and r["idle"] is True,"工程未停用："+ref)
        elif e in ("worker_error","quarantine","log_stop","halt"):
            raise ValueError("历史异常不能进入基准："+ref)
    require(not any(saved.values()),"尚有未恢复项："+origin)
    return rows


def read(number,stage=""):
    return validate(raw(logfile(number,stage)))


def write(path,rows):
    require(rows,"空表："+str(path))
    table(path," ".join(rows[0]),rows)


def origin_file(number,stage):
    path = logfile(number,stage)
    return dict(file=path.relative_to(ROOT).as_posix(),sha256_lf=digest(path))
