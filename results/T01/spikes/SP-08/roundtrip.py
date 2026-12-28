"""PFD 异库往返离线复核。仅允许已登记的两个工程改名，所有数字按现场精度比较。"""
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import ROOT, dump
from neutral import faults, inputs, network, require, suite
from records import read, write

OUT = ROOT/"ft/FT-T01-008/output"


def select(rows, event, **keys):
    return [x for x in rows if x["event"] == event and all(x[k]==v for k,v in keys.items())]


def fingerprint(rows):
    raw = json.dumps(rows, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",",":"))
    return sha256(raw.encode("utf8")).hexdigest()


def payload(row):
    return {k:v for k,v in row.items() if k not in {"at","pid","line","ref","phase"}}


def check(local=False):
    inputs()
    before, load, after = [read(8,s) for s in ("","load","recalculate")]
    require([b[0]["workspace"] for b in (before,load,after)]==["t01-pf","t01-import","t01-import"]
            and len({select(b,"exit")[0]["worker"] for b in (before,load,after)})==3,
            "工作库或进程不独立")
    init, = select(load,"workspace")
    require(init["new"] and init["initially_empty"] and init["identity_verified"],"导入库不干净")
    archives, comparisons, cases = [],[],[]
    for i, code in enumerate(("N02","N07"),1):
        data = network(code)
        original, renamed = "AIPF_"+data["id"], "AIPF_T01_RT_"+code
        sent, = select(before,"exported",code=code)
        received, = select(load,"import_input",code=code)
        added, = select(load,"imported",code=code)
        rename, = select(load,"write",key="loc_name",requested=renamed)
        require(sent["original"]==original and sent["file"]=="AIPF_T01_"+code+".pfd" and sent["size"]>0
                and all(sent[k]==received[k] for k in ("file","size","sha256")), "文件身份变化")
        if local:
            blob = (ROOT/"workspace/roundtrip"/sent["file"]).read_bytes()
            require(sha256(blob).hexdigest()==sent["sha256"] and len(blob)==sent["size"],"本机归档变化")
        require(received["before_count"]==i and added["added"]==["IntPrj",original]
                and added["imported_count"]==1 and added["previous_objects_preserved"] and added["active_unchanged"]
                and rename["obj"]==added["added"] and rename["readback"]==renamed,"新增工程或改名不符")
        times = {}
        for rows,action in ((before,"export"),(load,"import")):
            ev, = select(rows,"archive_execute",action=action,code=code)
            pre,post = rows[ev["line"]-2],rows[ev["line"]]
            label = action+"-"+code
            require(ev["rc"]==0 and "failure" not in ev["trial"] and 0<ev["seconds"]<120
                    and pre["event"]==post["event"]=="window" and pre["label"]==label+"-before"
                    and post["label"]==label and not pre["warnings"] and not post["warnings"],"归档命令失败")
            exporting = action=="export"
            cmd = ["ComPfd"+action,"AIPF_T01_PFD_"+("OUT_" if exporting else "IN_")+code]
            settings = select(rows,"write",obj=cmd)
            expected = {"g_file":"<WORKSPACE>/workspace/roundtrip/"+sent["file"]}
            if exporting:
                expected["g_objects"] = [["IntPrj",original]]
                current, = select(rows,"export_options",obj=cmd)
                require({k:v["value"] for k,v in current["fields"].items()}==
                        dict(g_objects=expected["g_objects"],g_undo=0,exportExternalFiles=0,exportCurrentState=1,
                             exportModBy=0,format=-1) and current["line"]<ev["line"]<sent["line"],
                        "导出工程或附加数据范围不符")
            else:
                expected.update(g_target="<REDACTED>",activatePrj=0)
                require(received["line"]<ev["line"]<added["line"]<rename["line"], "导入与改名次序不符")
            require(len(settings)==len(expected) and {r["key"]:r["readback"] for r in settings}==expected
                    and all(r["line"]<ev["line"] for r in settings),"归档命令对象或选项不符")
            times[action+"_s"] = ev["seconds"]
        blocks = []
        tests = [x for x in suite().values() if x["network"]==data["id"] and x["expect"]=="ok"]
        for rows,phase,prj in ((before,"before",original),(after,"after",renamed)):
            marker, = select(rows,"roundtrip_inventory",code=code,phase=phase)
            done, = select(rows,"roundtrip_calculated",code=code,phase=phase)
            inv, = select(rows,"inventory",network=data["id"])
            require(all(p.startswith("<REDACTED>\\"+prj+".IntPrj\\") for p in inv["paths"].values())
                    and sorted(p.split(".IntPrj",1)[1] for p in inv["paths"].values())==marker["relative_paths"],
                    "工程内路径发生变化")
            block = rows[inv["line"]-1:done["line"]]
            stored, = [x for x in select(block,"stored") if x["obj"][0]=="IntPrj"]
            require(stored["obj"]==["IntPrj",prj] and stored["fields"]["loc_name"]["value"]==prj,"持久化名称不符")
            require([x["case"] for x in select(block,"plan")]==tests and done["cases"]==len(tests)
                    and done["faults"]==sum(len(faults(data,x)) for x in tests)
                    and len(select(block,"solve"))==done["cases"]+done["faults"],"重算范围不同")
            blocks.append(block)
        archives.append(dict(code=code,original=original,renamed=renamed,file=sent["file"],size=sent["size"],
                             sha256=sent["sha256"],**times,relative_paths=len(marker["relative_paths"]),
                             export_ref=sent["ref"],input_ref=received["ref"],import_ref=added["ref"],
                             rename_ref=rename["ref"],reopen_ref=stored["ref"]))
        for event in ("roundtrip_inventory","stored","comparison","topology","state","options","island",
                      "command_context","measurement","lf_bus","lf_branch","sources_lf","sc_observation","sc_results"):
            a,b = ([x for x in select(block,event)
                    if not (event=="stored" and x["obj"][0]=="IntPrj")
                    and not (event=="comparison" and x["section"]=="network" and x["field"]=="id")]
                   for block in blocks)
            pre,post = [list(map(payload,part)) for part in (a,b)]
            require(pre and pre==post, "往返不等："+code+"."+event)
            comparisons.append(dict(code=code,event=event,records=len(pre),exact=True,
                      before_sha256=fingerprint(pre),after_sha256=fingerprint(post),
                      before_first=a[0]["ref"],before_last=a[-1]["ref"],after_first=b[0]["ref"],after_last=b[-1]["ref"]))
        for test in tests:
            cid = test["case_id"]
            spans = []
            for block in blocks:
                start, = select(block,"solve",label=cid+"-lf")
                end, = select(block,"restored_state",case_id=cid)
                spans.append([x for x in block if start["line"]<=x["line"]<=end["line"]])
            measured = [[payload(x) for x in select(part,"measurement")] for part in spans]
            require(measured[0]==measured[1] and measured[0],"测量不一致："+cid)
            counts = {e:len(select(spans[0],e)) for e in ("lf_bus","lf_branch","sc_results")}
            require(counts["sc_results"]==len(faults(data,test)),"缺故障点："+cid)
            cases.append(dict(case_id=cid,**counts,records=len(measured[0]),
                     channels=sum(len(x["fields"]) for x in measured[0]),exact=True,
                     before_sha256=fingerprint(measured[0]),after_sha256=fingerprint(measured[1]),
                     before_ref=spans[0][0]["ref"],after_ref=spans[1][0]["ref"]))
    write(OUT/"archives.csv",archives)
    write(OUT/"comparisons.csv",comparisons)
    write(OUT/"cases.csv",cases)
    result = dict(projects=len(archives),cases=len(cases),changed_values=0,
                  **{k:sum(x[k] for x in cases) for k in ("lf_bus","lf_branch","sc_results","records","channels")})
    dump(OUT/"roundtrip.json",result)
    print(result)


if __name__=="__main__":
    require(sys.argv[1:] in ([],["--local"]),"仅允许附加 --local 复核原件")
    check(bool(sys.argv[1:]))
