# E-08 单位对照

按 `../../FT-T00-006/input/commands.md` 在 `results/T00` 配置虚拟环境与 `PF_HOME`，关闭 PF 界面。各阶段使用新的隔离库和 E-05 网络。首行运行正常且确认已清理后执行第二行。

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-08/script.py inspect
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-08/script.py
```

只改负荷功率前缀，读写 `ElmLod.plini`，对照 `ElmLne.dline`。离线复核沿用 E-05 的 `archive.py` 命令。
