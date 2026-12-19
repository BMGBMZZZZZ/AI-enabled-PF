"""同进程释放后重新获取与新进程重新获取，各三次。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import probe as p


def restart(db, trial, same_process):
    pf = p.load()
    app = p.connect(pf, db)
    p.emit("acquired", trial=trial, stage="initial" if same_process else "new_process")
    with p.timing("release"):
        del app
        p.gc.collect()
    if not same_process:
        return
    try:
        app = p.connect(pf, db)
    except pf.ExitError as exc:
        # 本机 Error Code Reference 第 7000 项。其他错误交由父进程停止实验。
        if exc.code != 7000:
            raise
        p.emit("same_process_rejected", trial=trial, **p.error(exc))
        return
    p.emit("acquired", trial=trial, stage="same_process")
    with p.timing("release"):
        del app
        p.gc.collect()


if __name__ == "__main__":
    with p.run(__file__) as workspace:
        for trial in range(1, 4):
            p.sample(restart, workspace, trial, True)
            p.sample(restart, workspace, trial, False)
