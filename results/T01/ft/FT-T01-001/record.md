# FT-T01-001 N01 建网与依赖评估

## 首次盘点

PF 24.0.2.0、CPython 3.12.10 x64，普通权限。`0816b40`，步骤见 `input/commands.md`。本段 `log.txt` 第 1–69 行对应 `../../spikes/SP-01/output-fields.txt`。本机虚拟环境和库位于忽略提交的目录下。

- 第 1–17 行：新建 `t01-pf`，启动耗时 25.692485 s，实测安装路径及库一致，初始无活动工程。`ieeh-powerfactory-tools`（BSD-3-Clause）用于实测加载和连接，`pywin32`（PSF）用于进程诊断，依赖清单见第 6 行。为避免访问默认库，只调用前者的 `load_powerfactory_module_from_path` 和 `connect_to_app`，在调用 PF 接口前核对原参数并传入专用库。包的 `versions/pf2024/interface.py:104–130,196–224` 是对连接参数和单位更改的判断依据。
- 第 18–58 行：新建并盘点 `AIPF_T01_FIELDS`。变压器、电动机、线路、负荷、母线、外部电网及计算命令逐类核实。尚未接线或计算。
- 第 59–69 行：无原生窗口警错，删除临时工程，恢复访问模式，工作进程退出 0。删除后按规则保留回收站；父进程读诊断原件失败，退出 1，见 `../../questions.md`。
- `output/audit-fields.json` 为事后离线补查，未覆盖原始退出记录。`../../spikes/SP-01/` 下保留逐调用时序、脱敏标准错误和父进程回溯。包导入提示缺少可选的 pandas、polars，两者的 I/O 功能未调用。

## 独立类型回读：暂停

`546affb`，环境同上。`log.txt` 第 70 行起追加 `../../spikes/SP-01/output-enums.txt` 原文。第 111 行（原文第 42 行）为触发停止的 `TypAsmo.cosn` 读数。第 112–118 行记录恢复、退出及归档。`output/enums-stop.json` 提取该值、相对差及退出后进程检查。`../../diagnostics.json` 保留两次现场进程的记录。

未接线，未求解，未达到停止点 1。暂停后未重新连接检查临时工程；库和诊断原件保留。详见 `../../questions.md`。

## 电动机专项：M1 完成，M2 因工作库错误暂停

环境与首次盘点相同。`af7f1e4`，步骤见 `input/commands.md`，执行日志 `log.txt:119–173` 原样追加 `../../spikes/SP-01/output-motor.txt:1–55`。下列行号指专项原文。

- 第 1–28 行：普通权限、专用库身份、安装核实；确认原试验工程 `AIPF_T01_ENUMS` 与其电网后删除并核实不在工程列表。新建 `AIPF_T01_MOTOR`，未在旧工程续做。
- 第 29–45 行：M1 在写前和每次写后记录完整类型参数，保留默认极对数，现场解析计算见第 40、45 行；窗口检查无警错。
- 第 46–55 行：第二个新类型仅完成初始参数记录，首次请求写入 `i_mode=0` 后触发工作库 `ERROR`。未完成写后回读、模式恢复回读和本轮临时工程删除。未进入模式 2 或短路计算。
- 离线复核：在同一环境下运行 `python -I -B spikes/SP-01/audit_motor.py`，不启动 PF。`output/motor-stop.json` 为进程退出复查、原生错误分类、调用时序及 M1 二分法复算。第 44–55 行独立复算与现场解析结果吻合。`calls-motor-1.tsv`、`stderr-motor-1.txt` 在 `../../spikes/SP-01/`。本次另做的 Python 导入与方程数值自检不计入现场次数。
