"""用独立探针盘点本机原生布局和图片导出能力。"""
from collections import Counter
from hashlib import sha256
from pathlib import Path
from time import perf_counter
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import call, check, emit, net, s
from n01 import configure, existing
from models import project
from neutral import suite
from dispatch import apply
from readback import audit
from study import commands, execute, lf_results, LF

FOLDER = lab.ROOT/"workspace"/"diagrams"


def fields(app, pf):
    net.PROJECT, net.GRID = "AIPF_T01_LAYOUT", "AIPF_LAYOUT_GRID"
    project, case, grid = net.new_grid(app)
    for cls, keys in [("ComSgllayout", "iAction iGenType pGrids pageAction adjustDiagramSize orthoType "
                        "iShowBays iShowSites reduceCompositeNodes"),
                      ("ComWr", "iopt_md iopt_rd iopt_savas imageWidth imageHeight drawPageFrame pExpObj")]:
        found = call(app, "GetClassId", cls) > 0
        emit("class_probe", cls=cls, found=found,
             description=call(app,"GetClassDescription",cls) if found else None)
        if not found:
            continue
        cmd = net.create(case, cls, "AIPF_"+cls)
        net.inspect(cmd, keys)
    for cls in ("IntGrfnet","IntGrf","SetSelect"):
        emit("diagram_objects", cls=cls, count=len(call(project,"GetContents","*."+cls,1)))
    lab.window(app, pf, "layout_probe")
    net.delete(app, project)


def layout(m):
    before = call(m.project, "GetContents", "*.IntGrfnet", 1)
    check(not before, "已有图纸；需核实后选取")
    cmd = net.create(m.case, "ComSgllayout", "AIPF_NewLayout")
    # 采用本机初始的“生成新图”和“整个电网”，仅提供已经核对身份的目标电网。
    cfg = net.inspect(cmd, "iAction iGenType pGrids pageAction adjustDiagramSize", "layout_options")
    check(cfg["iAction"]["value"]==cfg["iGenType"]["value"]==0, "布局初始值变化")
    configure(cmd, pGrids=m.grid)
    check(net.get(cmd,"pGrids")==m.grid and net.get(cmd,"iAction")==net.get(cmd,"iGenType")==0,
          "布局范围变化")
    lab.window(m.app,m.pf,"before_layout",clear=True)
    start,trial = perf_counter(),{}
    rc = s._timed(cmd,"Execute",trial=trial)
    emit("layout_execute", code=m.code, rc=rc, seconds=perf_counter()-start, trial=trial)
    s._guard()
    lab.window(m.app,m.pf,"after_layout",clear=True)
    diagrams = call(m.project, "GetContents", "*.IntGrfnet", 1)
    emit("new_diagrams", code=m.code, count=len(diagrams),
         classes=Counter(call(x,"GetClassName") for x in diagrams))
    check(rc==0 and "failure" not in trial and len(diagrams)==1, "未生成唯一单线图")
    return diagrams[0]


def inspect_diagram(m,page):
    shapes = call(page, "GetContents", "*.IntGrf", 1)
    found = []
    for i,shape in enumerate(shapes):
        if i==0:
            net.inspect(shape, "pDataObj rCenterX rCenterY", "shape_fields")
        if not call(shape,"HasAttribute","pDataObj"):
            continue
        obj = net.get(shape,"pDataObj")
        if obj is not None:
            found.extend(n for n,o in m.obj.items() if o==obj)
    buses = {b["name"] for b in m.data["buses"]}
    emit("drawing", code=m.code, diagram=net.path(m.project,page), graphics=len(shapes),
         represented=sorted(set(found)), missing_buses=sorted(buses-set(found)))
    check(shapes and buses<=set(found), "图纸缺少母线图元")


def render(m,page,cmd,run):
    check(call(m.app,"IsLdfValid")==1 and net.get(cmd,"iopt_savas")==0, "潮流无效或会调用保存对话框")
    file = FOLDER/f"{m.code}-{run}.png"
    check(not file.exists() and not file.is_symlink(), "目标文件已存在")
    # Python Reference §5.4.57：直接传图页句柄及含扩展名的路径，避免交互选择。
    lab.window(m.app,m.pf,"before_image",clear=True)
    start,trial = perf_counter(),{}
    rc = s._timed(cmd,"ExportGraphicTab",page,str(file),trial=trial)
    elapsed = perf_counter()-start
    emit("export_graphic", code=m.code, rc=rc, index=run, file=file.name, seconds=elapsed, trial=trial)
    s._guard()
    lab.window(m.app,m.pf,"after_image",clear=True)
    check(rc==0 and "failure" not in trial and file.is_file(), "图片没有写出")
    blob = file.read_bytes()
    check(blob.startswith(b"\x89PNG\r\n\x1a\n") and blob[12:16]==b"IHDR" and blob[-8:-4]==b"IEND","PNG 结构异常")
    emit("image", code=m.code, file=file.name, bytes=len(blob), sha256=sha256(blob).hexdigest(),
         width=int.from_bytes(blob[16:20],"big"), height=int.from_bytes(blob[20:24],"big"))


def run(app,pf):
    FOLDER.mkdir(exist_ok=True)
    check(FOLDER.resolve()==FOLDER and not FOLDER.is_junction(), "导出目录不符")
    for code in ("N01","N08"):
        with project(app,pf,code) as m:
            audit(m)
            page = layout(m)
            inspect_diagram(m,page)
            cmd = net.create(m.case,"ComWr","AIPF_ExportGraphic")
            configure(cmd,iopt_savas=0,drawPageFrame=0)
            with commands(m,short=False), apply(m,suite()[code+"-C01"]) as groups:
                execute(m,"lf",code+"-diagram",LF)
                lf_results(m,code+"-diagram",groups)
                for n in (1,2):
                    render(m,page,cmd,n)
            call(app,"CommitTransaction")
            emit("retained", name=net.PROJECT, reason="保留试验单线图和导出命令，工作方式已恢复")


if __name__ == "__main__":
    lab.stage(__file__, {"fields":fields,"run":run})
