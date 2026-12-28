"""只读加强核查。--history 需完整本地 Git；--local 需现场原件和原环境。均不启动 PF。"""
from collections import Counter
import csv
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from evidence import ROOT, digest, lf_bytes, read_csv
from processes import FT, WORKERS, read_trace, signals
from records import require

INITIAL = "37f8b6240edaa900f2a8f6705caba61dcfc7c934:results/T01/"
BASE = "4545f2d00003e59226f0f15c5a768290846c8300"
T00 = [f"results/T00/experiments/{s}.py" for s in ("probe","network","session")]
SNAPSHOT = ("report.md","discrepancies.csv","modelling-map.csv","facts/pf2024-facts-additions.csv",
            "pf-results/lf_bus.csv","pf-results/lf_branch.csv","pf-results/sc_results.csv",
            "compare/compare_detail.csv","compare/compare_summary.csv","compare/scope.csv","compare/scope.json")


def confirm(csv_name, rows, json_name, result):
    """按原发布格式在内存中序列化。既有核查记录缺失或不一致时直接失败。"""
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    require(lf_bytes(FT/csv_name) == stream.getvalue().encode("utf-8-sig"),"核查明细不符："+csv_name)
    data = json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)+"\n"
    require(lf_bytes(FT/json_name) == data.encode("utf8"),"核查汇总不符："+json_name)


def git_files(names):
    git = shutil.which("git")
    if not git and os.name=="nt":
        git = Path(os.environ["ProgramFiles"])/"Git/cmd/git.exe"
    allowed = (r"(?:cases|results/T01/spikes)/[A-Za-z0-9_./-]+|results/T01/ft/FT-T01-007/output/(?:heat|ground)-plan\.csv"
               r"|results/T00/experiments/(?:probe|network|session)\.py")
    require(git and all((re.fullmatch(r"[0-9a-f]{40}:(?:"+allowed+r")",s) and ".." not in s)
                        or (s.startswith(INITIAL) and s[len(INITIAL):] in SNAPSHOT)
                        for s in names),"需要 Git 和仓库内的文件标识")
    data = subprocess.run([git,"cat-file","--batch"],cwd=ROOT,input=("\n".join(names)+"\n").encode("ascii"),
                          check=True,stdout=subprocess.PIPE,timeout=90).stdout
    offset = 0
    result = {}
    for name in names:
        end = data.index(b"\n",offset)
        head = data[offset:end].split()
        offset = end+1
        if head[-1]==b"missing":
            result[name] = None
            continue
        require(head[1]==b"blob","只允许检查文件内容")
        size = int(head[-1])
        result[name] = hashlib.sha256(data[offset:offset+size].replace(b"\r\n",b"\n")).hexdigest()
        offset += size+1
    require(offset==len(data),"Git 输出边界不符")
    return result


def history():
    rows = []
    scripts = set()
    for path in sorted((ROOT/"spikes").glob("SP-*/output*.txt")):
        with path.open(encoding="utf8") as f:
            h = json.loads(f.readline())
            s = json.loads(f.readline())
        scripts.update(h["revision"]+":results/T01/spikes/"+rel for rel in ("lab.py",path.parent.name+"/script.py"))
        first = s["event"]!="sources"
        sources = {"cases/networks/N01_RAD.json":h["model_sha256_lf"]} if first else s["sha256_lf"]
        for name,sha in sources.items():
            rows.append(dict(source=path.relative_to(ROOT).as_posix()+(":1" if first else ":2"),
                             revision=h["revision"],path=name,sha256_lf=sha))
    names = {r["revision"]+":"+r["path"] for r in rows}
    hashes = git_files(sorted(names))
    # details 在 dcad93c 执行时，目录中还含一份未提交的离线汇总脚本；原摘要随下一版入库。
    alt, = {r["revision"] for r in rows if r["revision"].startswith("fc6e1b9")}
    for r in rows:
        key = r["revision"]+":"+r["path"]
        found = hashes[key]
        revision = r["revision"]
        if found is None:
            require(r["source"]=="spikes/SP-07/output-details.txt:2" and r["revision"].startswith("dcad93c")
                    and r["path"]=="results/T01/spikes/SP-07/consolidate.py","现场版本缺文件："+key)
            revision = alt
            found = hashes[alt+":"+r["path"]]
        require(found==r["sha256_lf"],"历史文件与现场摘要不符："+key)
        r.update(verified_at=revision,same_revision=revision==r["revision"])
    probe = json.loads((FT/"FT-T01-007/output/feeder-test.json").read_text(encoding="utf8"))
    frozen = probe["revision"]+":results/T01/ft/FT-T01-007/output/heat-plan.csv"
    original = git_files([frozen])[frozen]
    require(original == probe["plan_sha256_lf"] == digest(FT/"FT-T01-007/output/heat-plan.csv"),
            "分路预测与启动前提交不同")
    ground = json.loads((FT/"FT-T01-007/output/ground-test.json").read_text(encoding="utf8"))
    first = ground["revision"]+":results/T01/ft/FT-T01-007/output/ground-plan.csv"
    saved = git_files([first])[first]
    require(saved == ground["plan_sha256_lf"] == digest(FT/"FT-T01-007/output/ground-plan.csv"),
            "单相预测与启动前提交不同")
    result = dict(entries=len(rows),distinct_inputs=len(names),recorded_revision=sum(r["same_revision"] for r in rows),
                  later_revision=[r for r in rows if not r["same_revision"]],
                  n01_anchor_only=len({r["source"] for r in rows if r["source"].endswith(":1")}),
                  source_lists=len({r["source"] for r in rows if r["source"].endswith(":2")}),
                  frozen_plan=frozen,plan_sha256_lf=original,ground_plan=first,ground_sha256_lf=saved)
    confirm("source-history.csv",rows,"history-check.json",result)
    snapshots = git_files([INITIAL+name for name in SNAPSHOT])
    for name in SNAPSHOT:
        require(snapshots[INITIAL+name] == digest(ROOT/"history/sp01-04"/name),"历史版本与快照不同："+name)
    # 早期运行没有全量脚本摘要，以下只能核实当时版本库的内容。
    versions = {r["revision"] for r in rows}
    shared = [rev+":"+name for rev in sorted(versions|{BASE}) for name in T00]
    lookup = git_files(sorted(scripts)+shared)
    require(all(lookup[k] for k in scripts),"登记提交缺少实验入口或监督程序")
    for name in T00:
        target = digest(ROOT.parents[1]/name)
        require(all(lookup[rev+":"+name] == target for rev in versions|{BASE}),"沿用的 T00 文件不同："+name)
    print(dict(**result,initial_snapshot=len(snapshots),revisions=len(versions),t01_scripts=len(scripts),
               t00_modules=len(T00),started_pf=False))


def local():
    import lab
    lab.p._log = io.StringIO()
    require("powerfactory" not in sys.modules and lab.p.INTERFACE.joinpath("powerfactory.pyd").is_file(),
            "仅使用原环境的离线归档函数")
    jobs = json.loads((ROOT/"diagnostics.json").read_text(encoding="utf8"))
    workers = {int(r["pid"]):r for r in read_csv(FT/"workers.csv")}
    prior = read_csv(FT/"originals.csv")
    require(len(jobs)==len(workers)==len(prior)==WORKERS,"任务清单不全")
    counts = Counter()
    receipts = []
    reopened = 0
    for job,receipt in zip(jobs,prior,strict=True):
        sp,pid = job["spike"],job["worker"]
        folder = ROOT/"spikes"/sp
        db = workers[pid]["workspace"]
        require(db in ("t01-pf","t01-import") and folder.is_dir() and re.fullmatch(r"SP-(?:0[1-9]|1[01])",sp)
                and re.fullmatch(r"stderr-[a-z0-9-]+\.txt",job["stderr"])
                and re.fullmatch(r"calls-[a-z0-9-]+\.tsv",job["trace"]),
                "本机归档路径不符")
        source = ROOT/"workspace"/(sp+"-"+job["stderr"])
        original,retries = lab.archive_read(source)
        reopened += retries
        clean = re.sub(rb"\r+\n",b"\n",lab.s.clean_bytes(original))
        saved = folder/job["stderr"]
        require(signals(original)==signals(clean)==job["faulthandler_counts"] and clean==lf_bytes(saved)
                and digest(saved)==job["stderr_sha256_lf"],"原件去敏后与已交标准错误不同")
        trace = read_trace(folder,job)
        log = lab.s.logs(ROOT/"workspace"/db,pid,trace,datetime.fromisoformat(job["start"]))
        require(json.loads(json.dumps(log))==job["workspace_log"],"工作库日志与封存数据不同")
        counts.update(signals(original))
        # 重读次数是当次核查的过程数据；保留原值，另报本次重读次数。
        require(int(receipt["pid"])==pid and int(receipt["archive_retries"])>=0,"原件核查记录错位")
        receipts.append(dict(pid=pid,workspace=db,stderr_bytes=len(original),archive_retries=int(receipt["archive_retries"]),
                             signals_equal=True,clean_equal=True,public_sha256_lf=digest(saved),
                             log_headers=log["lines"],log_warnings_and_errors=log["warning_count"],log_equal=True))
    # 本地原件只读。归档和图像对照以现场摘要为准。
    pfd = read_csv(FT/"FT-T01-008/output/archives.csv")
    png = read_csv(FT/"FT-T01-009/output/exports.csv")
    require([r["code"] for r in pfd] == ["N02","N07"] and
            [(r["code"],r["export"],r["file"]) for r in png] ==
            [(code,n,code+".png") for code in ("N01","N08") for n in ("1","2")], "归档清单或文件名不符")
    for row in pfd:
        f = ROOT/"workspace/roundtrip"/("AIPF_T01_"+row["code"]+".pfd")
        require(f.name == row["file"] and f.stat().st_size == int(row["size"])
                and hashlib.sha256(f.read_bytes()).hexdigest()==row["sha256"],"PFD 摘要不同")
    for row in png:
        f = ROOT/"workspace/diagrams"/(row["code"]+"-"+row["export"]+".png")
        data = f.read_bytes()
        require(len(data)==int(row["bytes"]) and hashlib.sha256(data).hexdigest()==row["sha256"]
                and data==(FT/"FT-T01-009/output"/row["file"]).read_bytes(),"PNG 原件不同")
    require("powerfactory" not in sys.modules and len(pfd)==2 and len(png)==4,"本机复查输入不符")
    result = dict(archives=len(receipts),notices=counts,workspace_log_headers=sum(r["log_headers"] for r in receipts),
                  workspace_warnings_and_errors=sum(r["log_warnings_and_errors"] for r in receipts),
                  pfd=len(pfd),png=len(png),different=0,started_pf=False)
    confirm("originals.csv",receipts,"originals.json",result)
    print(dict(**result,current_read_retries=reopened))


if __name__=="__main__":
    require(sys.argv[1:] in (["--history"],["--local"]),"只接受 --history 或 --local")
    (history if sys.argv[1]=="--history" else local)()
