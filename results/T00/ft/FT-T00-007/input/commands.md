# E-06 输入与复跑

按 `../../FT-T00-006/input/commands.md` 配置解释器和 `PF_HOME`，PF 界面关闭。在 `results/T00` 每行独立执行并检查退出、回读、原生消息和清理。每项用新进程、新库。网络见任务 E-05，补充参数和手算表见 E-06。`complete` 包括所有短路选项和完整法，`pair` 包括先零值后补参。

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-06/script.py defaults
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-06/script.py pair
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-06/script.py modes
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-06/script.py currents
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-06/script.py complete
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-06/script.py string
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-06/script.py method
```

历史 `lf`、`options`、`invalid` 和独立补测 `repeat` 的版本及原命令见 `../output/summary.json` 和相应原始文件首行。本轮按负责人指示只重做 `method`；`string` 是日后单独复跑的入口，原始字符串证据来自 `45d9ab4` 的 `invalid`。历史 `recover.py`、`retire.py`、`close.py` 只适用于当时保留的库，不用于新样本。离线复核用与 E-05 相同的 `experiments/archive.py`。
