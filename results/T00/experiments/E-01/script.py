"""五个独立进程串行使用同一隔离工作库。"""
from pathlib import Path
import sys
from statistics import mean
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import probe as p


def start(db, trial):
    pf = p.load()
    app = p.connect(pf, db)
    p.emit("success", trial=trial)
    with p.timing("release"):
        del app
        p.gc.collect()


if __name__ == "__main__":
    with p.run(__file__) as workspace:
        for trial in range(1, 6):
            p.sample(start, workspace, trial)
        rows = [json.loads(line) for line in Path(p._log.name).read_text(encoding="utf-8").splitlines()]
        times = [r["seconds"] for r in rows if r["event"] == "end" and r["method"] == "GetApplicationExt"]
        p.check(len(times) == 5 and len({r["pid"] for r in rows if r["event"] == "success"}) == 5,
                "启动样本数或进程数不符")
        p.emit("summary", successes=len(times), mean_s=mean(times), initialized_mean_s=mean(times[1:]))
