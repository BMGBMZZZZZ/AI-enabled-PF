"""E-09 在同一工作进程连续执行 100 次平衡潮流，分别计执行时间和监测总耗时。"""
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import network as net
import session as s
from session import check, emit


def series(app, pf):
    m = net.build(app)
    net.configure(m.lf, iopt_net=0, iopt_lim=0, iopt_at=0, iopt_asht=0, iopt_pq=0)
    net.inspect(m.lf, net.LF_KEYS, "lf_options")
    times, voltages = [], []
    before = s.p.memory()
    emit("series_begin", planned=100, working_set_bytes=before)
    start = time.perf_counter()
    for i in range(1, 101):
        try:
            elapsed = net.solve(m, pf, "lf", str(i))
            voltage = net.read_measurements(m.b, "m:u", {"m:u": "p.u."})["m:u"]
            check(abs(voltage - 0.99003) <= 0.001, "B 母线电压超出 E-05 容差")
        except Exception:
            emit("series_failed", index=i, completed=len(times), failed=1, unevaluated=100-i)
            raise
        times.append(elapsed)
        voltages.append(voltage)
    wall = time.perf_counter() - start
    after = s.p.memory()
    emit("series_end", completed=len(times), failed=0, unevaluated=0, monitored_total_s=wall,
         monitored_mean_s=wall/len(times), execute_total_s=math.fsum(times),
         execute_mean_s=math.fsum(times)/len(times), working_set_bytes=after,
         delta_bytes=after-before, min_u_pu=min(voltages), max_u_pu=max(voltages))
    net.delete(app, m.project)


if __name__ == "__main__":
    with s.run(__file__) as db:
        s.sample(db, "series", series)
