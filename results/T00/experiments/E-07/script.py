"""只在仓库外生成本机查询索引，公开记录只含位置、计数和生成信息。"""
import csv
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from datetime import datetime
import pypdf


def main():
    home = Path(os.environ["PF_HOME"]).resolve(strict=True)
    folder = Path(__file__).resolve().parent
    repo = folder.parents[3]
    target = repo.parent / "_ref"
    if target.resolve() != target or target.is_junction() or target.is_symlink() or target.is_relative_to(repo):
        raise ValueError("索引目录必须在仓库之外")
    target.mkdir(exist_ok=True)
    dst = target / "pf2024"
    if dst.exists():
        dst = target / datetime.now().strftime("pf2024-%Y%m%d-%H%M%S")
    dst.mkdir(exist_ok=False)
    db, pdf = home/"datascheme.db", home/"Help/PythonReference_en.pdf"
    with sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1", uri=True) as con:
        counts = con.execute("""SELECT s.Build,s.Name,count(distinct c.Id),count(a.Id)
          FROM Scheme s JOIN Class c ON s.Build=c.Build
          LEFT JOIN Attribute a ON a.Build=c.Build AND a.ClassId=c.Id
          GROUP BY s.Build,s.Name ORDER BY s.Build""").fetchall()
        attrs = con.execute("""SELECT c.Build,c.Name,a.Name,a.Type,a.Size
          FROM Class c JOIN Attribute a ON c.Id=a.ClassId AND c.Build=a.Build
          ORDER BY c.Build,c.Name,a.Name""").fetchall()
        assert len(attrs) == con.execute("SELECT count(*) FROM Attribute").fetchone()[0] == sum(r[3] for r in counts)
        assert sum(r[2] for r in counts) == con.execute("SELECT count(*) FROM Class").fetchone()[0]
    with (dst/"attributes.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["build", "class", "attribute", "type", "size"])
        writer.writerows(attrs)
    reader = pypdf.PdfReader(pdf)
    textfile = dst/"python-reference.txt"
    with textfile.open("x", encoding="utf-8", newline="\n") as f:
        for n, page in enumerate(reader.pages, 1):
            print(f"\n[PDF {n}]\n{page.extract_text()}", file=f)
    text = textfile.read_text(encoding="utf-8")
    assert all(x in text for x in ("GetApplicationExt", "GetFaultType", "GetAttributeUnit"))
    with (dst/"attributes.csv").open(encoding="utf-8-sig", newline="") as f:
        assert sum(1 for _ in csv.DictReader(f)) == len(attrs)
    out = folder/"output.txt"
    if out.exists():
        out = dst/"output.txt"
    with out.open("x", encoding="utf-8", newline="\n") as f:
        for row in [dict(event="index", directory="<WORKSPACE>/_ref/"+dst.name,
                         python=sys.version.split()[0], pypdf=pypdf.__version__, outside_repo=True),
                    dict(event="catalog", source="<PF_HOME>/datascheme.db", builds=counts, rows=len(attrs),
                         distinct_classes=len({r[1] for r in attrs}), distinct_pairs=len({r[1:3] for r in attrs}),
                         sha256=hashlib.sha256(db.read_bytes()).hexdigest()),
                    dict(event="manual", source="<PF_HOME>/Help/PythonReference_en.pdf", pages=len(reader.pages),
                         searchable=True, sha256=hashlib.sha256(pdf.read_bytes()).hexdigest())]:
            data = json.dumps(row, ensure_ascii=False)
            print(data, file=f)
            print(data)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("需要启用断言")
    main()
