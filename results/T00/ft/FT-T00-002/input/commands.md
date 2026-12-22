# E-01 输入

环境和启动前提见 `../../FT-T00-001/input/commands.md`。同一空白库，每次创建一个独立工作进程，依次运行。除 E-02 指定阶段外，运行前先正常关闭界面。

```powershell
& 'experiments/E-00/.venv/Scripts/python.exe' -I -B experiments/E-01/script.py
```

本次异常经项目负责人确认后另执行 `experiments/E-01/recovery.py`，参数同上。该文件校验本次事件的时间和进程号，只用于此次现场；常规重跑不执行该文件。
