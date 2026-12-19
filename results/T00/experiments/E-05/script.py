"""E-05：最小网络的本机属性核对和实算。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import session as s
import network as net


if __name__ == "__main__":
    stages = {"grid": net.grid_only, "fields": net.inventory, "inspect": net.inventory}
    if len(sys.argv) != 2 or sys.argv[1] not in stages:
        sys.exit("指定 grid 或 fields")
    stage = sys.argv[1]
    with s.run(__file__, stage) as db:
        s.sample(db, stage, stages[stage])
