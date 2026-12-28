# SP-11 输入与命令

沿用 [FT-T01-001 环境](../../FT-T01-001/input/commands.md)，工作目录 `results/T01`。原工程 `AIPF_N06_CN35`，输入 `cases/networks/N06_CN35.json` 和 `cases/suites/core.csv` 的 N06-C01。每个条件组从固定档、恒功率基线开始，选择项及回读见 [观察说明](../../../spikes/SP-11/notes.md)；历史命令和各次版本见 [runs.csv](runs.csv)。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-11/script.py fields
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-11/script.py run
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-11/script.py limit
```

`limit` 发生预定的求解失败并拒收，未在该进程继续。核实原文和恢复后，另起进程：

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-11/script.py tight
```

离线命令 `py -3.12 -I -B -X utf8 spikes/SP-11/observe.py`。只用中止原文核对限次前的基线、拒收及恢复，不将失败调用当作有效解。
