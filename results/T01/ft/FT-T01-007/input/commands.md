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

**整套离线复核**请从 `results/T01` 执行 `py -3.12 -I -B -X utf8 spikes/replay.py`。它在空临时目录中重建，现场库和既有交付件保持不变。以下为复现程序中 SP-07 的分步顺序，供在已具备前序产物的独立副本里定位问题。直接调用分步入口会写入该副本的派生表。

`consolidate.py` 自动调用原版 `cases/tools/compare.py`，命令和返回摘要存于 `compare/execution.json`。`loadflow.py` 用中立输入独立求解后，读取主表、参考表及 `three_winding.py` 两套模型的预测值作对照。它另用分数运算核对 N01-X01 恒功率模型的电压上下界，结果在 `voltage-bound.json`，没有补做现场求解。各步失败即停止。

```powershell
foreach ($name in 'consolidate','physics','three_winding','loadflow','sequence','currents','thermal','mapping','operating','feeder_check','infeed','ground','ground_check','differences') {
    py -3.12 -I -B -X utf8 "spikes/SP-07/$name.py"
    if ($LASTEXITCODE -ne 0) { throw $name }
}
```

`infeed.py` 在 `mapping.py`、`operating.py` 和 `feeder_check.py` 后执行。相量网络用 `sequence.py` 的支路和电源阻抗，按设备侧额定电压换算；端口投影另用 N03-C01/C03 的实测相量作条件对照。这部分在端口试验后提出，未计入事前预测。离线命令只读测量原文；重建时会写入当前副本的派生表。

`ground.py` 复算 40 个单相点、7 个纯变流器点，并重建单相端口预测；`ground_check.py` 先校验实测版号和事前预测的 LF 摘要，再核对 44 个端口。未检出的分相 Ik 和 Ith 记为空。没有补跑 N01 的 IEC 试验。两次补测各自的冻结文件由 `../../history-check.json` 核实。

`ground_check.py` 还从固定批次重读单相、三相主表对应的测量和 `mapping.py` 指定的重开记录。用 `provenance.csv`、`heat-points.csv`、`field-checks.csv` 核查配对、来路、零序参数和单位，生成 `ground-transfer.csv`、`ground-zero.csv` 及 `ground-test.json` 的 `transfer` 段。该部分只做事后诊断，见[同点复算](../../../spikes/SP-07/ground.md)第 5 节。

在其他 SP 的复算完成后，按顺序运行以下四步：

```powershell
foreach ($name in 'facts','processes','SP-07/repeats','SP-07/overview') {
    py -3.12 -I -B -X utf8 "spikes/$name.py"
    if ($LASTEXITCODE -ne 0) { throw $name }
}
```

`facts.py` 核对并生成增补事实。`processes.py` 从原始事件和逐调用时序核对写入、命令和恢复，关联 `model-writes.csv`，在 `ft/` 生成 `write-ledger.csv`、`command-sources.csv`、`restorations.csv` 及进程核查结果。

`repeats.py` 再读 `ft/workers.csv`、`ft/audit.json`、写入和命令来源、增补事实、原始事件、时序和 `pf-results/options.json`，重建 `ft/solve-ledger.csv`、`ft/measurement-channels.csv` 与 `ft/repeats.json`。同一步调用 `branch_check.py`，按原始端口及开关状态核对 `pf-results/lf_branch.csv`、`field-checks.csv` 和 `screen-check.csv`，重建 `ft/open-ports.csv` 和 `ft/branch-loading.csv`。

`overview.py` 末步核对主表、比较记录、`ft/windows.csv`、各 FT 的 `input/runs.csv` 和 `log.txt`，输出 `compare/by-case.csv`、`by-field.csv`、`extrema.csv`、`ikss-check.csv`、`issue-trace.csv`、`overview.json`。计数、舍入区间、未执行工况、跨批复测和支路取端的说明见 [SP-07 第 7–10 节](../../../spikes/SP-07/notes.md)。
