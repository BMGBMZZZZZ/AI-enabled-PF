"""用独立探针盘点本机原生布局和图片导出能力。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import call, check, emit, net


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


if __name__ == "__main__":
    lab.stage(__file__, {"fields":fields})
