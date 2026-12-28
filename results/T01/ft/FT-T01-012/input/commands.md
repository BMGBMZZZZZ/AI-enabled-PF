# 路径三专项：输入和执行入口

所有命令从 `results/T01/` 执行。对照提交为 `867b074d9bf9b53280636d428dbb3242f675f8e6`，固定案例取该提交的 [`cases/MANIFEST.sha256`](../../../../../cases/MANIFEST.sha256)。现场输入为 `N02_DUAL.json`、`N01_RAD.json`、`N04_ISL_SG.json` 及 `suites/core.csv`；HC-03/04 的四位小数取 `expected/hand_checks.csv`。每批 `log.txt` 起始 `sources` 保存输入及实跑脚本的 LF 摘要。以 `runs.csv` 定位实际工作进程和原始记录。

现场使用已配置的 PF 2024 `24.0.2.0`、CPython `3.12.10` x64 和原 T01 虚拟环境中的 `pywin32 312`。将 `PF_HOME` 指向已核实的 PF 安装目录，把 Git 加入本进程的 `PATH`，以普通权限运行。引擎按批次串行启动，单次调用及释放的超时为 120 s。工作库由脚本在 `workspace/path-three/<本轮编号>/` 创建。仅 `*-reopen` 阶段重开上一步已成功退出的本轮指定库。失败样本库和原 T01 工作库不参与重开。

```powershell
$python = 'spikes/.venv/Scripts/python.exe'
$id = '<全新运行编号>'
$run = "workspace/path-three/$id"

py -3.12 -I -B -X utf8 spikes/check_guarded.py
& $python -I -B -X utf8 spikes/rework.py $id p03-stop
py -3.12 -I -B -X utf8 spikes/rework_audit.py stop $run "$run/check-stop"

& $python -I -B -X utf8 spikes/rework.py $id p04-rebuild
& $python -I -B -X utf8 spikes/rework.py $id p04-reopen
py -3.12 -I -B -X utf8 spikes/rework_audit.py rebuild $run "$run/check-rebuild"

py -3.12 -I -B -X utf8 spikes/rework_audit.py properties $run "$run/check-properties"

& $python -I -B -X utf8 spikes/rework.py $id p01-default
& $python -I -B -X utf8 spikes/rework.py $id p01-motor
& $python -I -B -X utf8 spikes/rework.py $id p01-reopen
& $python -I -B -X utf8 spikes/rework.py $id p02-ordinary
py -3.12 -I -B -X utf8 spikes/rework_audit.py machines $run "$run/check-machines"

& $python -I -B -X utf8 spikes/rework.py $id n04-rebuild
& $python -I -B -X utf8 spikes/rework.py $id n04-reopen
py -3.12 -I -B -X utf8 spikes/rework_audit.py n04 $run "$run/check-n04"
```

逐步执行并检查退出码。只在 `p03-stop`、`p01-default`、`p02-ordinary` 三个定向负向实验预期退出 1；必须核对分别为本轮命令恢复读失败注入、`TypAsmo.cosn` 不符、`TypSym.xdss` 的原生错误。意外的许可、启动、退出、对象、告警或恢复错误都停在当步。重新执行用新编号和空库。离线入口不能把失败批标成完成；其 `properties` 只分类证据来源。

本轮首批 N04 在 `rework-20261228-a` 中启动，因库告警无唯一调用归属被父进程拒收，未重开该库。该批另存为 `n04-unassigned/`。对它运行 `rework_audit.py n04-warning ft/FT-T01-012/n04-unassigned <新输出目录>` 可检查原毫秒区间和排除计数。N04 重试另用空库，运行编号和实际结果见 `runs.csv`。

**只读复核已交日志：** 将命令中的 `$run` 换成 `ft/FT-T01-012`，将 `rework_audit.py` 每次最后一个参数设为 `workspace/` 下不同的新目录。不要执行 `rework.py`。正式送审版本的 `replay.py`、`replay_check.py` 仍从 `867b074` 的 Git 归档运行；旧清单只覆盖旧交付。
