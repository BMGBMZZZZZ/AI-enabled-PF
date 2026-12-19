"""E-05：最小网络的本机属性核对和实算。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import session as s
import network as net


def calculate(app, pf):
    model = net.build(app)
    actual = net.loadflow(model, pf)
    actual.update(net.short_circuit(model, pf))
    # 任务仅给出角度和负载率的参考数值，不另设容差。
    refs = {"u_b_pu": (0.99003, 0.001), "angle_b_deg": (-0.1444, None),
            "p_a_mw": (3.02766, 0.005), "q_a_mvar": (1.01771, 0.005),
            "i_a_ka": (0.16765, 0.01), "loss_mw": (0.02766, 0.005), "loading_pct": (52.39, None),
            "ikss_a_ka": (26.2432, 0.01), "ikss_b_ka": (11.7887, 0.01)}
    for key, (ref, tolerance) in refs.items():
        delta = actual[key] - ref
        relative = key.endswith("_ka")
        error = abs(delta / ref) if relative else abs(delta)
        s.emit("comparison", quantity=key, pf=actual[key], reference=ref, difference=delta,
               relative=relative, error=error, tolerance=tolerance,
               within=None if tolerance is None else error <= tolerance)
    net.delete(app, model.project)


if __name__ == "__main__":
    stages = {"grid": net.grid_only, "fields": net.inventory, "inspect": net.inventory}
    if not sys.argv[1:]:
        with s.run(__file__) as db:
            s.sample(db, "calculate", calculate)
    elif len(sys.argv) == 2 and sys.argv[1] in stages:
        stage = sys.argv[1]
        with s.run(__file__, stage) as db:
            s.sample(db, stage, stages[stage])
    else:
        sys.exit("无参数执行计算；可指定 grid 或 fields 分步盘点")
