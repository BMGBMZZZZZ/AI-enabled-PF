# SP-05 输入与命令

从 `results/T01` 执行。沿用 [FT-T01-001 环境](../../FT-T01-001/input/commands.md)，输入 `cases/networks/N04_ISL_SG.json`、`N05_ISL_GFM.json` 和 `cases/suites/core.csv` 中两网的正常工况。`runs.csv:2–12` 是现场命令原序及各次 Git 提交，`python` 指 `spikes/.venv/Scripts/python.exe`。按当时版本，统一前缀 `python -I -B spikes/SP-05/script.py`，参数如下：

| 提交 | 分次参数（每次一进程） |
|---|---|
| `f644d68`、`647e392`、`06f4402` | `fields`、`enums`（中止）、`enums sat` |
| `1086ba8`、`4a4504e`、`d93887c` | `build`、`audit`（中止）、`station` |
| `5c4368d` | `joint`、`audit joint` |
| `c634bcf` | `run`、`full` |
| `006ae3d` | `injection`（在 SP-07 建网后补测） |

仅作历史调用记录。已存在同名工程和原文，不可在原库重放建网或故障探针。完整法独立地重复 N04-C01、N04-C02、N05-C01 的三相点。下列两步不连接 PF，会在当前副本写入派生表。整套只读复现请用[复现说明](../../../reproduction.md)中的入口。

```powershell
py -3.12 -I -B -X utf8 spikes/SP-05/crosscheck.py
if ($LASTEXITCODE -ne 0) { throw '完整法原量和相量核查失败' }
py -3.12 -I -B -X utf8 spikes/SP-05/island.py
if ($LASTEXITCODE -ne 0) { throw '孤岛电路复算失败' }
```

`crosscheck.py` 另调用 `node_balance.py`，用现场相量核对端电流和节点平衡，保留实测零值。`island.py` 先由中立输入独立求解，再读现场结果作对照。两者的数据依赖、公式和限制见 [SP-05](../../../spikes/SP-05/notes.md)。
