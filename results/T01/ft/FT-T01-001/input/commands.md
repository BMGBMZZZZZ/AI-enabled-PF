# SP-01 现场输入

从 `results/T01` 的普通权限 PowerShell 执行。`PF_HOME` 为已核实的安装，Git 仅加入当前进程的路径。用独立虚拟环境，先核对下载包的许可证，再从本机安装。不要在已初始化的工作库重新运行 `fields`。

```powershell
$env:PF_HOME = '<PF_HOME>'
$env:Path = '<GIT_CMD>;' + $env:Path
py -3.12 -I -B -m venv spikes/.venv
& 'spikes/.venv/Scripts/python.exe' -I -B -m pip --disable-pip-version-check --no-input --timeout 35 --retries 1 download --dest workspace/wheels --only-binary=:all: 'ieeh-powerfactory-tools==3.4.1' 'pywin32==312' --progress-bar off
& 'spikes/.venv/Scripts/python.exe' -I -B -m pip --disable-pip-version-check --no-input install --no-index --find-links workspace/wheels --only-binary=:all: 'ieeh-powerfactory-tools==3.4.1' 'pywin32==312' --no-compile --progress-bar off
& 'spikes/.venv/Scripts/python.exe' -I -B -m pip --disable-pip-version-check check
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-01/script.py fields
```

本次盘点用 `0816b40`。`audit_fields.py` 是针对此次中止的本机离线复核，需要当时的库日志及未公开的原件；正常运行无需此步。脚本不启动 PF。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-01/audit_fields.py
```
