# -*- coding: utf-8 -*-
"""检查拉取请求是否改动了受保护的路径（见 AGENTS.md R06）。

用法：python tools/check_protected_paths.py <基准引用>
例：  python tools/check_protected_paths.py origin/main
有受保护路径被改动时返回码为 1。只依赖 Python 标准库和 git。
"""
import subprocess
import sys

PROTECTED_FILES = {"AGENTS.md", "README.md", ".gitattributes"}
PROTECTED_DIRS = ("docs/", "tasks/", "cases/", "reviews/", "tools/", ".github/")


def main(base):
    out = subprocess.run(["git", "-c", "core.quotepath=false", "diff", "--name-only", f"{base}...HEAD"],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    changed = [p for p in out.splitlines() if p.strip()]
    bad = [p for p in changed if p in PROTECTED_FILES or p.startswith(PROTECTED_DIRS)]
    print(f"本次改动 {len(changed)} 个文件。")
    if bad:
        print("以下受保护的路径被改动，执行方不得修改（AGENTS.md R06）：")
        for p in bad:
            print("  " + p)
        return 1
    print("没有改动受保护的路径。")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
