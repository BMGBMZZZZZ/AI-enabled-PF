# E-00 输入

在仓库的 `results/T00` 目录用 PowerShell 执行。`PF_HOME` 只在当前会话中指定。其余实验复用这个虚拟环境。执行时需有可用的本机 OpenCode CLI 进程。

```powershell
$env:PF_HOME = '<PF_HOME>'
py -3.12 -I -B -m venv experiments/E-00/.venv
& 'experiments/E-00/.venv/Scripts/python.exe' -I -B -m pip --disable-pip-version-check --no-input --retries 1 --timeout 25 install --no-cache-dir --only-binary=:all: 'mcp==2.4.0'
& 'experiments/E-00/.venv/Scripts/python.exe' -I -B experiments/E-00/script.py
```

虚拟环境完整版本清单见 `../../../env.json` 的 `sdk.environment_packages`。在已有证据的检出目录重跑时请保留原件；新日志写入实验子目录的 `workspace/`，新环境记录写入 `results/T00/workspace/`。
