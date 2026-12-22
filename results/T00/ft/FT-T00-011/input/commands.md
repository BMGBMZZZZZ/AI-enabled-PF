# E-10 工程隔离

按 `../../FT-T00-006/input/commands.md` 配置环境，在 `results/T00` 串行执行。首次盘点 `c401f78` 仅查询用户下直接的回收条目。补查 `23bd88f` 在另一个空库按文件夹逐层查询，仅在回收条目唯一且匹配本次工程时才调用全用户清空接口。先确认第一份记录和清理，第二次遇到即时核对异常就停下，保留库。

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-10/script.py
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-10/script.py folders
```

以下只适用于当时中止的样本。经负责人确认，在 `a6181f6` 用新进程盘点，确认结果后用 `2135e11` 离线核对并移除专用库。两个脚本限定原始进程号和记录，不能直接用于其他库。

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-10/verify.py
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-10/close.py
```

逐阶段脚本摘要和原始日志行号见 `../output/summary.json`。离线复核沿用 E-05 的 `archive.py` 命令。
