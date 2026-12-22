# E-05 输入

从 `results/T00` 用 PowerShell 执行。PF 界面关闭。每次先核对本次输出、退出码和清理结果，遇到停止条件立即停下。输入数值来自任务第 4 节 E-05，运行版本和输入摘要见 `../output/summary.json`。

```powershell
$env:PF_HOME = '<PF_HOME>'
py -3.12 -I -B -m venv experiments/.venv
& 'experiments/.venv/Scripts/python.exe' -I -B -m pip --disable-pip-version-check --no-input --retries 1 --timeout 25 install --no-cache-dir --only-binary=:all: 'pywin32==312'
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-05/script.py grid
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-05/script.py fields
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-05/script.py
```

首次中止使用 `02613ba` 的 `experiments/E-05/script.py inspect`。PR #2 后先完成 `grid`，再由 `1c28c67` 的 `experiments/E-05/retire.py` 清理首次隔离库，随后运行 `fields` 和无参数计算。两条历史命令同样使用上述解释器及 `-I -B`，正常重跑无需执行。既有输出不会被重跑覆盖。

离线复核在 `results/T00` 执行，要求 Git 可从当前会话找到。此命令只复核固定证据文件，重新生成 `log.txt` 和 `output/summary.json`。

```powershell
$env:Path = '<GIT_CMD>;' + $env:Path
& 'experiments/.venv/Scripts/python.exe' -B experiments/archive.py
```
