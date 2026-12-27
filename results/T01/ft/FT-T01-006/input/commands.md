# SP-06 输入与命令

沿用 [FT-T01-001 环境](../../FT-T01-001/input/commands.md)，工作目录 `results/T01`。输入 `cases/networks/N02_DUAL.json`、`cases/suites/core.csv` 的 N02-C01、C03、C05，顺序和场景名见 `spikes/SP-06/script.py:15–17`。现场两次调用见 [runs.csv](runs.csv)，为同一提交 `49dd4ec` 的历史记录。建网和保存干净场景均要求无同名对象，禁止在原库重复创建。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-06/script.py build
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-06/script.py run
```

离线复核：`py -3.12 -I -B -X utf8 spikes/SP-06/repeat.py`。只使用两次现场原文，不依赖实际场景仍然存在。
