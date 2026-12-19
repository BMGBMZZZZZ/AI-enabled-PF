"""E-05：最小网络的本机属性核对和实算。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import session as s
import network as net


if __name__ == "__main__":
    if sys.argv[1:] == ["inspect"]:
        with s.run(__file__, "inspect") as db:
            s.sample(db, "inspect", net.inventory)
