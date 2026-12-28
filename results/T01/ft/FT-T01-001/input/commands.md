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

## 归档处理获确认后：独立类型回读

提交 `546affb`，同一隔离库、同一环境；输入 `cases/networks/N01_RAD.json` 的 `line_types`、`motors`，候选来自本机属性说明和随安装提供的 `Dgs/V7.X/Example1.dgs`。以下为此次已执行的命令，因写入回读不符暂停，未重跑。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-01/script.py enums
```

## 电动机专项

继续使用上次的专用库。`03dd421` 首次调用在 `script.py:76` 导入同目录模块时发生 `ModuleNotFoundError: No module named 'motor'`，父进程退出 1，尚未进入 `lab.run`，无工作进程或 PF 调用。显式加入本脚本目录后再执行。执行入口只启动一轮，任务级启动崩溃重试规则仍有效。`motor.py` 读取 `cases/networks/N01_RAD.json` 的 `motors`、`ext_grids`、`f_hz`。M1 的电路参数来自新建对象现场读取，M2 的额定功率来自 `p_mech_mw × 1000`。M3 单母线额定电压来自电机 `un_kv`。专项条件见 `../../../questions.md`。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-01/script.py motor
```

文件依据：

- `TechRef_InductionMachine.pdf` §1.1.2.1–3：特性方式的额定点输入包括机械功率、功率因数、效率、转速；电气参数方式直接给等值电路；测量曲线方式要有曲线数据。随安装的 `Dgs/V7.X/Example1.dgs` 中电机类型用 `i_mode=0` 和额定点数据。没有查到手册中 `i_mode`、`i_optpn` 各数值的明文对照表。属性说明仅给出两者分别与输入方式、额定功率有关，见 `output-fields.txt:34`。
- 同一技术参考 §3.1.1.3 式 52–53：短路阻抗使用额定容量、电压、堵转倍数与 R/X；核对 `i_trans`，避免以潮流参数推导的堵转值代替给定值。`UserManual_en.pdf` §25.4.5 为异步机参与选项依据。`TechRef_CommonResultVariables_ShortCircuit.pdf` PDF 第 15–17 页给出支路贡献量，具体端口后缀和单位以现场结果为准。

## M2 续跑与 M3

`18ffc37`，同环境。`motor2.previous()` 离线核查旧错误（本机原件未提交）；本轮从 `AIPF_T01_MOTOR2` 开始，不重跑 M1。按 v0.2 的方案 A 顺序和 v0.1 的 M3 阈值运行，完整边界在 `../../../questions.md`。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-01/script.py motor2
```

## 正式建网

`0313efe`，输入 `cases/networks/N01_RAD.json`，库同上。只在确认无同名工程时运行。保留工程供同一工作库内的复核使用。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-01/script.py build
```

## 全网复盘后补测默认值

`589b038`，环境同上。按 `script.py` 的 `fields()` 原清单重新创建未接线样本。仅使用已登记的 `t01-pf`，创建并删除另一个全新的 `AIPF_T01_CHECK_FIELDS`，不执行 `fields` 的建库流程。日志、计时文件和标准错误必须不存在；现场命令只执行过一次。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B -X utf8 spikes/SP-01/script.py verify-fields
```

本次连同其余批次的实际提交、命令及原文位置见 [runs.csv](runs.csv)。全部现场工作结束后，离线执行 `py -3.12 -I -B -X utf8 spikes/facts.py`，逐项比较两次盘点。
