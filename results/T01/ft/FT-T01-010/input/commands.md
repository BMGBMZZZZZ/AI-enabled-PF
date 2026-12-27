# SP-10 输入与命令

沿用 [FT-T01-001 环境](../../FT-T01-001/input/commands.md)，工作目录 `results/T01`。`cases/networks/N08_BIG.json`、`cases/suites/batch-n08.csv` 和 `cases/suites/core.csv` 的 N08-C01。核查 `AIPF_N08_BIG`；批量和全扫描在同一进程分段计时。原调用见 [runs.csv](runs.csv)。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-10/script.py run
```

离线重算：`py -3.12 -I -B -X utf8 spikes/SP-10/timings.py`。使用原始调用时序、SP-07 的 N08 记录与 `cases/expected/summary-batch-n08.csv`，不重新计时。
