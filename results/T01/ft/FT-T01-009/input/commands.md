# SP-09 输入与命令

沿用 [FT-T01-001 环境](../../FT-T01-001/input/commands.md)，工作目录 `results/T01`，输入为 N01、N08 的中立数据、C01 工况及本次独立工作库中原先无图的两个工程。版本和原文对应见 [runs.csv](runs.csv)。以下为首次现场调用；原库现有图不得重复布局。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-09/script.py fields
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-09/script.py run
```

先完成 SP-07 主表重建，再离线执行 `py -3.12 -I -B -X utf8 spikes/SP-09/diagrams.py`。默认从本记录的 `output/` 读取 PNG；本机另可加 `--local` 读取 `workspace/diagrams/` 的四份原件。
