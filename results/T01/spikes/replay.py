"""T01 离线复现：复制指定输入到空目录，逐项重建并核对。默认对工作树只读。"""
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory, gettempdir

TASK = Path(__file__).resolve().parents[1]
REPO = TASK.parents[1]
PREFIX = "results/T01/"
PROOF = TASK/"replay"
RECORDED = dict(implementation="CPython", python="3.12.10", system="Windows", bits=64)
TABLE = ("path","role","step","bytes","sha256")
DIRECTORIES = ("compare","facts","ft","history","pf-results")
VERIFY = "tools/verify_manifest.py"
COMPARE = "cases/tools/compare.py"
T00 = "results/T00/facts/pf2024-facts.csv"
EARLY = PREFIX+"history/sp01-04/"
ANCHORS = {
    "cases/MANIFEST.sha256": "99197568109cb7606ce4e7eb2e628c18800b56f2a76864b0d5b9d0c26f993350",
    VERIFY: "0c34e2ee779dfb90fadabf873e283a1701584b7a4314b0c8cdc040ece9893940",
    T00: "a994d8bb94ab4fbf1238bea1770f3e311eff7f8b7f1d31c62893d823e94a985b",
}
# 只运行离线入口。现场脚本、虚拟环境、数据库和 PF 模块均不复制。
ORDER = (
    "archive_check", "evidence", "SP-01/motor_check", COMPARE, "SP-04/crosscheck",
    "SP-05/crosscheck", "SP-05/island", "SP-06/repeat",
    *(f"SP-07/{s}" for s in ("consolidate", "physics", "three_winding", "loadflow", "sequence", "currents",
                            "thermal", "mapping", "operating", "feeder_check", "infeed", "ground", "ground_check",
                            "differences")),
    "SP-08/roundtrip", "SP-09/diagrams", "SP-10/timings", "SP-10/batch_check", "SP-11/observe",
    "facts", "processes", "SP-07/repeats", "SP-07/overview",
)
PROGRAMS = (VERIFY, *(s if s == COMPARE else PREFIX+"spikes/"+s+".py" for s in ORDER))
MODULES = {"neutral.py", "records.py", "SP-05/node_balance.py", "SP-07/heat_plan.py",
           "SP-07/ground_plan.py", "SP-07/branch_check.py"}
SUPPORT = {PREFIX+"spikes/"+s for s in MODULES}
# 这些文件的生成需要当时的环境、未公开原件、完整 Git 或初版人工判断。
RECEIPTS = {
    "spikes/SP-01/audit-fields.json", "spikes/SP-01/packaging.txt",
    "ft/FT-T01-001/output/enums-stop.json", "ft/FT-T01-001/output/motor-stop.json",
    "ft/FT-T01-001/output/m2-0.json", "ft/FT-T01-004/output/warnings.json",
    "ft/FT-T01-004/output/thermal.csv", "ft/FT-T01-009/output/N01.png", "ft/FT-T01-009/output/N08.png",
    "history/sp01-04/modelling-map.csv", "history/sp01-04/facts/pf2024-facts-additions.csv",
    "ft/source-history.csv", "ft/history-check.json", "ft/originals.csv", "ft/originals.json",
}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def normalized(path):
    raw = path.read_bytes()
    return raw if path.suffix == ".png" else raw.replace(b"\r\n",b"\n")


def sha(block):
    return hashlib.sha256(block).hexdigest()


def environment():
    return dict(implementation=platform.python_implementation(), python=platform.python_version(),
                system=platform.system(), bits=64 if sys.maxsize>2**32 else 32)


def encoded(summary):
    return (json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2)+"\n").encode("utf8")


def files(base):
    return {p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts}


def layout():
    """只排除指定的本地库、环境、缓存、统计附件和复现记录本身。"""
    directories = {*DIRECTORIES, "spikes", "replay", "workspace", "__pycache__"}
    spikes = {f"SP-{n:02}" for n in range(1,12)} | {".venv","__pycache__"}
    for base, allowed in ((TASK,directories),(TASK/"spikes",spikes)):
        for p in base.iterdir():
            if p.is_dir():
                check(p.name in allowed and p.resolve() == p, "未登记目录或跳转："+p.relative_to(TASK).as_posix())
            else:
                check(p.is_file() and p.resolve() == p and (base == TASK or p.suffix == ".py"),
                      "未登记文件或跳转："+p.relative_to(TASK).as_posix())
    if PROOF.exists():
        check(PROOF.is_dir() and all(p.is_file() and p.resolve() == p and p.name in ("manifest.csv","summary.json")
                                     for p in PROOF.iterdir()), "复现记录目录中有未登记项")


def catalogue():
    """从固定目录和案例清单列出所有交付数据。生成项绝不作为初始输入。"""
    layout()
    for name, expected in ANCHORS.items():
        check(sha(normalized(REPO/name)) == expected, "历史基准文件不同："+name)
    cases = {"MANIFEST.sha256"}
    for row in (REPO/"cases/MANIFEST.sha256").read_text(encoding="utf8").splitlines():
        expected, name = row.split("  ",1)
        check(name not in cases and sha((REPO/"cases"/name).read_bytes()) == expected, "案例字节不符："+name)
        cases.add(name)
    check(len(cases) == 26 and files(REPO/"cases") == cases, "案例文件集合发生变化")
    roles = {"cases/"+name:"case" for name in cases}
    roles.update({T00:"baseline", VERIFY:"verifier"})
    task = {p.name for p in TASK.iterdir() if p.is_file() and p.name != "branch-stat.txt"}
    task.update("spikes/"+p.name for p in (TASK/"spikes").glob("*.py"))
    for n in range(1,12):
        rel = f"spikes/SP-{n:02}/"
        items = files(TASK/rel)
        check({"notes.md","script.py","output.txt"} <= items, "缺 SP 交付件："+rel)
        task.update(rel+s for s in items)
        ft = f"ft/FT-T01-{n:03}/"
        check(all((TASK/ft/s).is_file() for s in ("record.md","input/commands.md","input/runs.csv","log.txt")),
              "缺现场记录："+ft)
    for folder in DIRECTORIES:
        task.update(folder+"/"+s for s in files(TASK/folder))
    check(RECEIPTS <= task, "缺少原始补证："+str(sorted(RECEIPTS-task)))
    for name in task:
        path, file = PREFIX+name, Path(name)
        check((REPO/path).resolve() == REPO/path, "交付路径不可经符号链接跳转："+path)
        if name in RECEIPTS:
            role = "retained"
        elif path in PROGRAMS or path in SUPPORT:
            role = "offline"
        elif file.suffix == ".md" or name == "ft/replay-tests.txt":
            role = "document"
        elif name.startswith("spikes/"):
            if file.suffix == ".py":
                role = "script"
            elif file.match("output*.txt") or file.match("stderr-*.txt") or file.match("calls-*.tsv"):
                role = "raw"
            else:
                raise ValueError("未登记文件："+name)
        else:
            check(file.suffix in (".json",".csv") or file.name == "log.txt", "未登记文件："+name)
            role = "rebuilt"
        roles[path] = role
    check((set(PROGRAMS) | SUPPORT) <= roles.keys(), "复现脚本不全")
    check(sum(v == "raw" for v in roles.values()) == 153, "原文、时序或标准错误数量不同")
    return roles


def index(roles):
    data = {}
    for name, role in sorted(roles.items()):
        block = normalized(REPO/name)
        data[name] = dict(path=name, role=role, step="", bytes=len(block), sha256=sha(block))
    return data


def report(listing, roles, stages, machine):
    totals = dict(sorted(Counter(roles.values()).items()))
    return dict(**machine, started_pf=False, manifest_sha256_lf=sha(listing), files=len(roles),
                task_files=sum(k.startswith(PREFIX) for k in roles), roles=totals,
                copied=sum(v not in ("rebuilt","document","script") for v in roles.values()),
                preexisting_outputs=0, rebuilt=totals["rebuilt"], different=0, steps=stages)


def precheck(listing, receipt):
    """先核验已交清单，再执行脚本。清单随 Git 版本发布，不能单凭清单证明其自身来源。"""
    raw = normalized(receipt)
    saved = json.loads(raw)
    content = normalized(listing)
    check(sha(content) == saved["manifest_sha256_lf"], "已交清单摘要不符")
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")), strict=True)
    check(tuple(reader.fieldnames) == TABLE, "已交清单列名不同")
    rows = list(reader)
    roles = catalogue()
    data = index(roles)
    check(len(rows) == saved["files"] == len(data), "已交清单文件数不符")
    check([r["path"] for r in rows] == list(data), "已交清单文件集合或顺序不符")
    counts = Counter()
    for r in rows:
        name = r["path"]
        check(len(r) == len(TABLE) and all(r[k] == str(v) for k,v in data[name].items() if k != "step"),
              "已交清单内容不符："+name)
        if r["role"] == "rebuilt":
            check(r["step"] in {str(i) for i in range(2,len(PROGRAMS)+1)}, "生成步骤不符："+name)
            counts[int(r["step"])] += 1
        else:
            check(r["step"] == "", "非生成项带有步骤："+name)
    stages = [dict(step=i, program=p, exit_code=0, new_files=counts[i]) for i,p in enumerate(PROGRAMS,1)]
    check(raw == encoded(report(content, roles, stages, RECORDED)), "已交复现记录与清单或登记环境不同")
    return raw


def compare(temp, expected, name):
    actual = normalized(temp/name)
    if sha(actual) == expected["sha256"] and len(actual) == expected["bytes"]:
        return
    original = normalized(REPO/name)
    position = next((i for i,(x,y) in enumerate(zip(original,actual)) if x != y), min(len(original),len(actual)))
    where = ("字节 "+str(position+1) if name.endswith(".png") else "行 "+str(actual[:position].count(b"\n")+1))
    raise ValueError(f"重建内容不同：{name}，首次差异在{where}；实得 SHA-256={sha(actual)}，"
                     f"应为 {expected['sha256']}；登记环境 {RECORDED}，本次 {environment()}")


def run(temp, program):
    args = [sys.executable, "-I", "-B", "-X", "utf8", program]
    if program == COMPARE:
        args.extend(["cases/expected", EARLY+"pf-results", EARLY+"compare"])
    result = subprocess.run(args, cwd=temp, capture_output=True, encoding="utf8", timeout=180)
    if result.returncode or result.stderr:
        raise RuntimeError(f"{program} 退出码 {result.returncode}\n{result.stderr}\n{result.stdout[-1000:]}")
    return result


def temporary():
    preferred = Path(gettempdir())/"opencode"
    return TemporaryDirectory(prefix="t01-", dir=preferred if preferred.is_dir() else None)


def rebuild():
    check(__debug__ and sys.version_info >= (3,10), "需要启用断言；逐字节复现环境为 Windows CPython 3.12.10 x64")
    roles = catalogue()
    data = index(roles)
    generated = {k for k,v in roles.items() if v == "rebuilt"}
    seeds = {k for k,v in roles.items() if v not in ("rebuilt","document","script")}
    stages = []
    with temporary() as folder:
        temp = Path(folder)
        for name in sorted(seeds):
            dest = temp/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as stream:
                stream.write((REPO/name).read_bytes())
            compare(temp, data[name], name)
        check(files(temp) == seeds and not generated & seeds, "初始目录中混入待重建项")
        prior = seeds
        for i, program in enumerate(PROGRAMS,1):
            result = run(temp, program)
            now = files(temp)
            new = now-prior
            check(prior <= now and new <= generated, "文件被删除或新增未登记输出："+str(sorted((prior-now)|(new-generated))))
            check(new or program == VERIFY, "步骤没有产生新文件："+program)
            for name in sorted(new):
                data[name]["step"] = i
                compare(temp, data[name], name)
            stages.append(dict(step=i, program=program, exit_code=result.returncode, new_files=len(new)))
            prior = now
            print(f"{i:02}  {program}  +{len(new)}", flush=True)
        check(now == seeds|generated, "缺少重建项："+str(sorted(generated-now)))
        # 包括有两个生成步骤的进程表。重新核对所有输入，保证未被复算代码修改。
        for name in sorted(now):
            compare(temp, data[name], name)
    check(catalogue() == roles and all(sha(normalized(REPO/k)) == v["sha256"] for k,v in data.items()),
          "复算期间原始文件发生改变")
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=TABLE, lineterminator="\n")
    writer.writeheader()
    writer.writerows(data.values())
    listing = stream.getvalue().encode("utf-8-sig")
    summary = report(listing, roles, stages, environment())
    check(summary["copied"] == len(seeds) and summary["rebuilt"] == len(generated), "文件分类与实际复制不符")
    return listing, summary


def main():
    check(sys.argv[1:] in ([],["--record"]), "无参数复核；仅首次登记可用 --record")
    layout()
    listing = PROOF/"manifest.csv"
    receipt = PROOF/"summary.json"
    if len(sys.argv) > 1:
        check(not listing.exists() and not receipt.exists(), "不能覆盖已登记的复现记录")
        check(environment() == RECORDED, "首次登记需要现场同版环境："+str(RECORDED))
    else:
        check(listing.is_file() and receipt.is_file(), "缺交付清单或复现记录")
        saved = precheck(listing, receipt)
    content, result = rebuild()
    if len(sys.argv) > 1:
        PROOF.mkdir(exist_ok=True)
        with listing.open("xb") as stream:
            stream.write(content)
        with receipt.open("xb") as stream:
            stream.write(encoded(result))
        precheck(listing, receipt)
    else:
        check(normalized(listing) == content, "已交清单与逐文件核对结果不同")
        # 原件的登记环境由 precheck 独立核对；本次环境在标准输出中如实报告。
        check(saved == normalized(receipt) == encoded({**result, **RECORDED}), "复现记录与本次核查不一致")
    print(json.dumps({k:v for k,v in result.items() if k != "steps"},ensure_ascii=False))


if __name__ == "__main__":
    main()
