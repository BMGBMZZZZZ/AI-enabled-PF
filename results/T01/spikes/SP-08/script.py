"""PFD 往返试验。只使用本轮自行导出的 N02、N07；原件和绝对路径保持在专用库之外的忽略目录。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab
from lab import call, check, emit, net

PROBE = "AIPF_T01_ARCHIVE"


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


if __name__ == "__main__":
    lab.stage(__file__, {"fields":fields})
