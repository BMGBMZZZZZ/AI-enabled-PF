"""PFD 往返试验。只使用本轮自行导出的 N02、N07；原件和绝对路径保持在专用库之外的忽略目录。"""
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import call, check, emit, net, s
from models import project
from n01 import existing, write
from neutral import network, suite
from readback import audit
from study import sequence

PROBE = "AIPF_T01_ARCHIVE"
CODES = ("N02","N07")
FOLDER = lab.ROOT/"workspace"/"roundtrip"
IO = "AIPF_T01_PFD_"


def fields(app, pf):
    net.PROJECT, net.GRID = PROBE, "AIPF_ARCHIVE_GRID"
    prj, case, grid = net.new_grid(app)
    for cls,keys in [("ComPfdexport","g_file g_objects g_derivedFlat g_undo exportExternalFiles "
                     "exportCurrentState exportModBy versionExport versionVersion format"),
                     ("ComPfdimport","g_file g_target activatePrj g_noprjs g_noobjs")]:
        obj = net.create(case, cls, "AIPF_"+cls)
        for k in keys.split():
            if not call(obj, "HasAttribute", k):
                emit("absent", cls=cls, key=k)
                continue
            value = net.get(obj,k)
            desc = call(obj, "GetAttributeDescription", k)
            unit = call(obj, "GetAttributeUnit", k)
            if k in ("g_file", "g_target") and value:
                value = "<REDACTED>"
            emit("archive_field", cls=cls, key=k, value=net.value(value), description=desc, unit=unit)
    lab.window(app, pf, "archive-probe")
    net.delete(app, prj)


def archive(code):
    check(code in CODES and FOLDER.resolve()==FOLDER and not FOLDER.is_junction(), "归档路径不符")
    target = FOLDER/("AIPF_T01_"+code+".pfd")
    check(not target.is_symlink(), "归档路径为链接")
    return target


def receipt(code):
    f = archive(code)
    body = f.read_bytes()
    check(body and f.is_file(), "归档文件不存在或为空")
    return dict(file=f.name, size=len(body), sha256=sha256(body).hexdigest())


def sensitive(obj, key, target, safe):
    """路径和 PF 用户引用逐项精确回读，证据中保留占位符。"""
    check(key in ("g_file","g_target") and call(obj,"HasAttribute",key), "归档命令属性缺失")
    description = call(obj,"GetAttributeDescription",key)
    unit, ident = call(obj,"GetAttributeUnit",key), net.value(obj)
    w,r = {},{}
    s._timed(obj,"SetAttribute",key,target,trial=w)
    actual = s._timed(obj,"GetAttribute",key,trial=r)
    ok = actual == target and "failure" not in w and "failure" not in r
    emit("write", obj=ident, key=key, description=description, unit=unit, requested=safe,
         readback=safe if ok else "<REDACTED>", matches=ok, write=w, read=r)
    s._guard()
    check(ok, "归档命令未正确写入："+key)


def solve(app,pf,after=False):
    for code in CODES:
        imported = "AIPF_T01_RT_"+code if after else None
        with project(app,pf,code,imported=imported) as m:
            audit(m)
            tests = [x for x in suite().values() if x["network"]==m.data["id"] and x["expect"]=="ok"]
            paths = sorted(p.split(".IntPrj",1)[1] for p in m.paths.values())
            phase = "after" if after else "before"
            emit("roundtrip_inventory", code=code, phase=phase, relative_paths=paths)
            trials = sequence(m,tests,run=phase)
            emit("roundtrip_calculated", code=code, phase=phase, cases=len(trials),
                 faults=sum(len(x["sc_results"]) for x in trials))


def io_project(app,action):
    net.PROJECT, net.GRID = IO+action, "AIPF_IO_GRID"
    return net.new_grid(app)[:2]


def execute_io(app,pf,cmd,code,action):
    label = action+"-"+code
    lab.window(app,pf,label+"-before",clear=True)
    start,trial = perf_counter(),{}
    rc = s._timed(cmd,"Execute",trial=trial)
    emit("archive_execute", code=code, action=action, seconds=perf_counter()-start, rc=rc, trial=trial)
    s._guard()
    lab.window(app,pf,label,clear=True)
    check(rc==0 and "failure" not in trial,"归档命令失败")


def export(app,pf):
    check(not FOLDER.exists(), "已有归档，拒绝覆盖")
    solve(app,pf)
    user = call(app,"GetCurrentUser")
    prj,case = io_project(app,"EXPORT")
    FOLDER.mkdir(exist_ok=False)
    for code in CODES:
        src = existing(user,"IntPrj","AIPF_"+network(code)["id"])
        check(call(app,"GetActiveProject")==prj and prj!=src, "源工程未停用")
        cmd = net.create(case,"ComPfdexport",IO+"OUT_"+code)
        f = archive(code)
        check(not f.exists(), "目标已存在")
        write(cmd,"g_objects",[src])
        sensitive(cmd,"g_file",str(f),"<WORKSPACE>/workspace/roundtrip/"+f.name)
        settings = net.inspect(cmd,"g_objects g_undo exportExternalFiles exportCurrentState exportModBy format",
                               "export_options")
        check(net.get(cmd,"g_objects")==[src] and net.get(cmd,"g_file")==str(f) and
              all(settings[k]["value"]==0 for k in ("g_undo","exportExternalFiles","exportModBy")),
              "导出选择或关联数据范围不符")
        execute_io(app,pf,cmd,code,"export")
        emit("exported", code=code, original=net.name(src), **receipt(code))
    net.delete(app,prj)


def validate_archives():
    rows = list(map(json.loads, Path(__file__).with_name("output.txt").read_text(encoding="utf8").splitlines()))
    check(rows[-1]["event"]=="complete", "导出过程未完成")
    for code in CODES:
        rec, = [r for r in rows if r["event"]=="exported" and r["code"]==code]
        check(all(rec[k]==v for k,v in receipt(code).items()) and rec["original"]=="AIPF_"+network(code)["id"],
              "来源或摘要不符")


def load(app,pf):
    validate_archives()
    user = call(app,"GetCurrentUser")
    prj,case = io_project(app,"IMPORT")
    for code in CODES:
        original = "AIPF_"+network(code)["id"]
        copy = "AIPF_T01_RT_"+code
        before = call(user,"GetContents","*.IntPrj",0)
        check(not any(call(user,"GetContents",x+".IntPrj",0) for x in (original,copy)),"目标已有同名工程")
        emit("import_input", code=code, before_count=len(before), **receipt(code))
        cmd = net.create(case,"ComPfdimport",IO+"IN_"+code)
        f = archive(code)
        sensitive(cmd,"g_file",str(f),"<WORKSPACE>/workspace/roundtrip/"+f.name)
        sensitive(cmd,"g_target",user,"<REDACTED>")
        write(cmd,"activatePrj",0)
        check(net.get(cmd,"g_file")==str(f) and net.get(cmd,"g_target")==user and
              net.get(cmd,"activatePrj")==0,"导入参数改变")
        execute_io(app,pf,cmd,code,"import")
        after = call(user,"GetContents","*.IntPrj",0)
        new = [p for p in after if p not in before]
        imported = call(cmd,"GetImportedObjects")
        check(len(new)==1 and len(after)==len(before)+1 and call(app,"GetActiveProject")==prj,
              "导入工程数量或活动上下文不符")
        obj, = new
        check(obj==existing(user,"IntPrj",original) and obj in imported,"新增对象不能与导入命令核对")
        emit("imported", code=code, added=net.value(obj), imported_count=len(imported),
             previous_objects_preserved=all(p in after for p in before), active_unchanged=True)
        write(obj,"loc_name",copy)
        check(existing(user,"IntPrj",copy)==obj and not call(user,"GetContents",original+".IntPrj",0),
              "导入副本重命名失败")
        emit("retained",name=copy,reason="独立导入库；另起进程回读重算")
    call(app,"CommitTransaction")
    net.delete(app,prj)
    validate_archives()


def recalculate(app,pf):
    validate_archives()
    solve(app,pf,True)
    validate_archives()


if __name__ == "__main__":
    if sys.argv[1] in ("load","recalculate"):
        validate_archives()
        lab.DB = lab.ROOT/"workspace"/"t01-import"
        lab.MARKER = lab.DB.with_suffix(".json")
        if sys.argv[1]=="load":
            check(len(sys.argv)==2, "独立导入库只能初始化一次")
            lab.run(__file__,load,"load",initialize=True)
        else:
            lab.stage(__file__,{"recalculate":recalculate})
    else:
        lab.stage(__file__, {"fields":fields,"run":export})
