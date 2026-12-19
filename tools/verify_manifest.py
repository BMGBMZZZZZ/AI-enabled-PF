# -*- coding: utf-8 -*-
"""核对 cases/ 下的文件与 cases/MANIFEST.sha256 是否一致。

用法：python tools/verify_manifest.py          核对
      python tools/verify_manifest.py --write  重新生成清单（只有任务方可以这样做）
文件有增、删、改时返回码为 1。只依赖 Python 标准库。
"""
import hashlib
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cases")
MANIFEST = os.path.join(ROOT, "MANIFEST.sha256")


def scan():
    items = {}
    for d, _, files in os.walk(ROOT):
        for f in files:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
            if rel == "MANIFEST.sha256" or "__pycache__" in rel:
                continue
            with open(p, "rb") as fh:
                items[rel] = hashlib.sha256(fh.read()).hexdigest()
    return items


def main(write):
    now = scan()
    if write:
        with open(MANIFEST, "w", encoding="utf-8", newline="\n") as fh:
            for rel in sorted(now):
                fh.write(f"{now[rel]}  {rel}\n")
        print(f"已写入 {len(now)} 个文件的清单。")
        return 0
    want = {}
    with open(MANIFEST, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                h, rel = line.rstrip("\n").split("  ", 1)
                want[rel] = h
    added = sorted(set(now) - set(want))
    removed = sorted(set(want) - set(now))
    changed = sorted(r for r in now if r in want and now[r] != want[r])
    for label, lst in (("新增", added), ("缺少", removed), ("内容改变", changed)):
        for r in lst:
            print(f"{label}：cases/{r}")
    if added or removed or changed:
        print("案例包与清单不一致。执行方不得修改 cases/（AGENTS.md R06）。")
        return 1
    print(f"案例包与清单一致，共 {len(now)} 个文件。")
    return 0


if __name__ == "__main__":
    sys.exit(main("--write" in sys.argv[1:]))
