# SP-07 输入与命令

工作目录 `results/T01`，沿用 [FT-T01-001 环境](../../FT-T01-001/input/commands.md)。输入为 `cases/MANIFEST.sha256` 登记的网络、`suites/core.csv` 和前序在 `t01-pf` 创建的工程。参考结果只用于离线比较。现场命令前缀 `spikes/.venv/Scripts/python.exe -I -B spikes/SP-07/script.py`。下表列每个独立进程的参数；[runs.csv](runs.csv) 给出完整提交号和时间顺序。原库已有这些对象与日志，不可按建库前状态重放。

| 提交 | 参数（逐项执行） |
|---|---|
| `6239296` | `build-radial`、`build-station`、`build-island`、`build-motor`、`build-big` |
| `006ae3d` | `run`、`radial`、`station`、`island`（拒收） |
| `081dce1` | `island checked`、`motor`、`big` |
| `14821d1` | `partition` |
| `dcad93c` | `details`（拒收） |
| `fc6e1b9` | `angles`、`rating` |
| `c35dc99` | `feeders`（五网三相端口补测，预测表已随本提交登记） |
| `d5c35c2` | `ground`（三网单相端口补测，原现场母线量已知，预测表已随本提交登记） |

`partition` 额外读取 `spikes/SP-04/output.txt`。分网诊断和端口补测沿用同一工况及选项，未移动告警时间窗。`feeders`、`ground` 实际启动时在 `-B` 后另加 `-X utf8`；`runs.csv` 内命令来自原始运行头。来源清单核对见 `../../source-history.csv`。

离线在原始文本副本内依次执行。`consolidate.py` 自动调用原版 `cases/tools/compare.py`，命令和返回摘要存于 `compare/execution.json`。`loadflow.py` 用中立输入独立求解后，读取主表、参考表及 `three_winding.py` 两套模型的预测值作对照。各步失败即停止。

```powershell
foreach ($name in 'consolidate','physics','three_winding','loadflow','sequence','currents','thermal','mapping','operating','feeder_check','infeed','ground','ground_check','differences') {
    py -3.12 -I -B -X utf8 "spikes/SP-07/$name.py"
    if ($LASTEXITCODE -ne 0) { throw $name }
}
```

`infeed.py` 在 `mapping.py`、`operating.py` 和 `feeder_check.py` 后执行。相量网络用 `sequence.py` 的支路和电源阻抗，按设备侧额定电压换算；端口投影另用 N03-C01/C03 的实测相量作条件对照。这部分在端口试验后提出，未计入事前预测。离线命令只读测量原文；重建时会写入当前副本的派生表。

`ground.py` 复算 40 个单相点、7 个纯变流器点，并重建单相端口预测；`ground_check.py` 先校验实测版号和事前预测的 LF 摘要，再核对 44 个端口。未检出的分相 Ik 和 Ith 记为空。没有补跑 N01 的 IEC 试验。两次补测各自的冻结文件由 `../../history-check.json` 核实。
