"""C 组：普通子进程入口，管道只用来传递计时和诊断。"""
from multiprocessing.connection import PipeConnection
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import session as s


if __name__ == "__main__":
    with PipeConnection(int(sys.argv[1]), readable=False) as pipe:
        s.worker(pipe, None, s.p.ROOT / "workspace" / "E-11", (), Path(sys.argv[2]), True)
