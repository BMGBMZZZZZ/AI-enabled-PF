"""核对布局、图元、求解及两次 PNG 的原始摘要。默认仅使用交付文件。"""
import argparse
from hashlib import sha256
from pathlib import Path
import struct
import sys
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, dump, read_csv
from neutral import SECTIONS, inputs, islands, network, require, suite
from records import read, unique, write

OUT = ROOT/"ft/FT-T01-009/output"


def inspect_png(blob,obs):
    require(len(blob)==obs["bytes"] and sha256(blob).hexdigest()==obs["sha256"],"原图摘要不符")
    require(blob[:8]==b"\x89PNG\r\n\x1a\n","PNG 文件头错误")
    offset,blocks,raster = 8,[],[]
    while offset<len(blob):
        size,tag = struct.unpack_from(">I4s",blob,offset)
        start = offset+8
        payload = blob[start:start+size]
        offset = start+size+4
        crc, = struct.unpack_from(">I",blob,offset-4)
        require(zlib.crc32(tag+payload)==crc,"PNG 校验不符")
        require(tag in (b"IHDR",b"sRGB",b"gAMA",b"pHYs",b"IDAT",b"IEND"),"须人工检查附加块")
        blocks.append(tag)
        if tag==b"IHDR":
            require(struct.unpack(">IIBBBBB",payload)==(obs["width"],obs["height"],8,6,0,0,0),"图像尺寸或模式不同")
        if tag==b"IDAT":
            raster.append(payload)
    require(blocks[0]==b"IHDR" and blocks[-1]==b"IEND" and offset==len(blob),"PNG 不完整")
    data = zlib.decompress(b"".join(raster))
    stride = obs["width"]*4+1
    require(len(data)==obs["height"]*stride and max(data[::stride])<=4,"扫描行异常")
    return len(raster)


def invocation(data, item, kind):
    before,after = data[item["line"]-2],data[item["line"]]
    require(before["event"]==after["event"]=="window" and before["label"]=="before_"+kind
            and after["label"]=="after_"+kind and not before["warnings"] and not after["warnings"]
            and item["rc"]==0 and "failure" not in item["trial"] and 0<item["seconds"]<120,
            "图形命令或消息窗口异常："+item["ref"])


def audit(local=False):
    inputs()
    data = read(9)
    job, = [r for r in data if r["event"]=="exit"]
    warnings = job["workspace_log"]["warnings"]
    require(len(warnings)==8 and all(r["category"]=="图层辅助模块长度断言" and
            r["calls"]==[[2045,"Execute"]] for r in warnings), "布局工作库告警范围不符")
    results = []
    details = []
    for code in ("N01","N08"):
        model = network(code)
        def pick(event):
            return [r for r in data if r["event"]==event and r["code"]==code]
        layout, = pick("layout_execute")
        new, = pick("new_diagrams")
        page, = pick("drawing")
        invocation(data,layout,"layout")
        cfg,setting = data[layout["line"]-4:layout["line"]-2]
        require(cfg["event"]=="layout_options" and cfg["obj"]==["ComSgllayout","AIPF_NewLayout"]
                and cfg["fields"]["iAction"]["value"]==cfg["fields"]["iGenType"]["value"]==0
                and cfg["fields"]["pGrids"]["value"] is None and setting["event"]=="write"
                and setting["obj"]==cfg["obj"] and setting["key"]=="pGrids"
                and setting["readback"]==["ElmNet","AIPF_"+code+"_GRID"], "单线图电网或布局范围不符")
        objects = {o["name"] for k in SECTIONS for o in model[k]}
        require(layout["rc"]==0 and new["classes"]=={"IntGrfnet":1} and new["count"]==1 and
                page["graphics"]==len(objects) and sorted(objects)==page["represented"] and not page["missing_buses"],
                "布局或图元覆盖不完整")
        solve, = [r for r in data if r["event"]=="solve" and r["label"]==code+"-diagram"]
        sample = data[page["line"]-2]
        require(page["diagram"].startswith("<REDACTED>\\AIPF_"+model["id"]+".IntPrj\\")
                and page["diagram"].endswith("\\AIPF_"+code+"_GRID.IntGrfnet") and sample["event"]=="shape_fields"
                and sample["obj"][0]=="IntGrf" and sample["fields"]["pDataObj"]["value"] in
                [["ElmTerm",b["name"]] for b in model["buses"]], "图页或图元引用不符")
        require(layout["line"]<new["line"]<sample["line"]<page["line"]<solve["line"],"布局或求解顺序不符")
        start = data[page["line"]:solve["line"]-1]
        writes = [r for r in start if r["event"]=="write" and r["obj"][0]=="ComWr"]
        top, = [r for r in start if r["event"]=="topology"]
        cid = code+"-C01"
        require([(r["key"],r["readback"]) for r in writes]==[("iopt_savas",0),("drawPageFrame",0)]
                and all(r["obj"]==["ComWr","AIPF_ExportGraphic"] for r in writes)
                and top["case_id"]==cid and top["groups"]==islands(model,suite()[cid])
                and solve["kind"]=="lf", "导出选项或运行方式错误")
        counts = {}
        for name,key in (("lf_bus","bus"),("lf_branch","element")):
            ref = unique((r for r in read_csv(ROOT/("pf-results/"+name+".csv")) if r["case_id"]==code+"-C01"),key)
            saved = unique((r["row"] for r in data if r["event"]==name and r["row"]["case_id"]==solve["label"]),key)
            require(ref.keys()==saved.keys(),"原始潮流范围不符")
            for k,row in saved.items():
                require({col:str(v) for col,v in row.items() if col!="case_id"}==
                        {col:v for col,v in ref[k].items() if col!="case_id"},"导出前潮流与基准不同")
            counts[name] = len(saved)
        first,second = pick("image")
        exports = pick("export_graphic")
        require([r["index"] for r in exports]==[1,2] and first["sha256"]==second["sha256"] and
                solve["line"]<exports[0]["line"]<first["line"]<exports[1]["line"]<second["line"],"重复导出不一致")
        target = OUT/(code+".png")
        for result,obs in zip(exports,(first,second)):
            invocation(data,result,"image")
            require(result["rc"]==0 and result["file"]==obs["file"]==f"{code}-{result['index']}.png","导出失败")
            src = ROOT/"workspace/diagrams"/obs["file"] if local else target
            blob = src.read_bytes()
            blocks = inspect_png(blob,obs)
            if not target.exists() and local and result["index"]==1:
                OUT.mkdir(exist_ok=True,parents=True)
                with target.open("xb") as f:
                    f.write(blob)
            require(target.read_bytes()==blob,"导出原件不同")
            details.append(dict(code=code,export=result["index"],seconds=result["seconds"],file=target.name,
                                width=obs["width"],height=obs["height"],bytes=len(blob),blocks=blocks,
                                sha256=obs["sha256"],export_ref=result["ref"],image_ref=obs["ref"]))
        results.append(dict(code=code,layout_s=layout["seconds"],graphics=page["graphics"],objects=len(objects),
                            missing=0,**counts,lf_exact=True,layout_ref=layout["ref"],drawing_ref=page["ref"],
                            solve_ref=solve["ref"]))
    write(OUT/"drawings.csv",results)
    write(OUT/"exports.csv",details)
    dump(OUT/"warnings.json",warnings)
    print(dict(graphics=[r["graphics"] for r in results],exports=len(details),warnings=len(warnings),local=local))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local",action="store_true",help="核对工作库中两次导出的原件，首次保存每组的第一份")
    audit(parser.parse_args().local)
