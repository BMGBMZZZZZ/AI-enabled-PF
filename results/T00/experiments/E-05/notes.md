建网前由 `CreateProject` 建工程，网络数据目录 `CreateObject` 返回唯一自建 `ElmNet`；`GetSummaryGrid` 返回算例内汇总网，仅有 `IntRef.obj_id` 指向自建网，见 `output.txt:14–19,62–64`。此前停下的原因和诊断见 `output-inspect.txt`、`output-retire.txt`。
`CreateObject` 建 `ElmTerm`、`ElmXnet`、`ElmLne`、`ElmLod`，在母线下建 `StaCubic` 并写入端口，双向回读；设备目录新建 `TypLne`，由线路 `typ_id` 引用。单位为 Hz、kV、p.u.、deg、MVA、MW、Mvar、km、Ohm/km、uF/km、kA（第 20–60 行）。
平衡潮流和 IEC 60909:2016 三相最大短路执行返回 0、有效标志 1，输出窗口均无警错；工作库有两条普通 WARN，均落在 `calls-calculate-1.tsv` 调用 803，见第 75、91、108 行。未确定这两条告警的具体原因。
第 94–102 行列出九项 PF 值、参考值和差值，七项有规定容差的结果均在范围内；相角和负载率仅列差值。`m:U` 是相对地 kV；支路 `c:Ploss` 与两端有功之和一致。没有调整参数拟合参考值。
三次修订后进程均正常退出，分别记录两次 `0x80000004` 通知。实验库清理见各次输出末行；旧库由 `retire.py` 复核后整体移除。重跑和独立复核见 `../../ft/FT-T00-006/input/commands.md`。
