# SP-03 输入

沿用 FT-T01-001 环境，工作目录 `results/T01`。输入 `cases/networks/N01_RAD.json`、`cases/suites/core.csv:2` 和 FT-T01-002 已核对的工程。计算设置取 `cases/README.md` 第 7 节。执行版本 `6e2c709`；其后 SP-04 将支路读取移至 `spikes/solve.py` 共用。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-03/script.py
```
