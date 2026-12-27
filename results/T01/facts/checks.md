# PF 2024 增补事实的使用边界

**F-141 至 F-763 每一条都有完成批次的直接记录。** [增补表](pf2024-facts-additions.csv) 延续 T00 的十列格式，保留首批 F-141 至 F-344 的编号。`values` 只举实测样本，不能当作完整的可写枚举；已知失败值保留上下文。`pf_default` 空白表示没有确认新建默认值；`null` 表示实测空引用，`""` 表示空字符串，`[]` 表示空列表。数值和单位按本机内部访问模式记录。

## 证据与默认值

- [覆盖统计](coverage.json) 第 2–32 行：623 条、34 类。完成批次涉及 208 种写入、72 种常规测量、51 种三相分路测量、58 种单相补测量、52 种命令选项和 39 种运行状态属性；建模表显式列出 139 种属性，正式建网实际写入 153 种（含辅助设置）。各集合有交叉。`spikes/facts.py` 以类和属性组成唯一键，核对覆盖、证据行范围、新建默认值及单位。
- [逐条索引](evidence.csv) 与增补表行序一致。`first_direct_complete` 给出按引用路径排序的一条直接证据；`default_ref` 单独定位新建状态。348 条有完成批次的默认值读数，275 条留空。464 条仅引用完成批次或其派生表，159 条还引用中止批次；历史诊断只说明当时读到了什么。限次失败、异常联动等观察须连同 `note` 和现场记录阅读。
- F-674 至 F-711 追加分路补测新出现的 38 种可读量，原有 F-141 至 F-673 的类、属性、编号不变；F-456、F-526、F-527 增列样本。`m:RtoX` 在母线上可用，47 处端口后缀均未检出，见 [分路说明](../spikes/SP-07/heat.md)。
- F-712 至 F-763 追加单相补测的 52 种可读量，原有 F-141 至 F-711 各列不变。44 处端口的 `m:Ik:<端口>:A`、`m:Ith:<端口>:A` 均未检出，见 [分相说明](../spikes/SP-07/ground.md)。未把缺测当成零值或可用属性。
- `02b9ce6` 的 `facts/coverage.json:17–55` 曾列出 20 条只有首次盘点的事实，104 条默认值尚无完整归档批次支撑。其后用独立临时工程重读。两批原文通过 [defaults-repeat.csv](../ft/FT-T01-001/output/defaults-repeat.csv) 对齐，比较类、键、可见性、值、单位和描述，134 项均一致。`TypTr2.urtr` 两次都未检出，未录入为可用事实。补齐的 20 条仍只证明新建读数，未验证物理作用，见 `coverage.json:31–63`。
- 首批值样本保留在 [历史快照](../history/sp01-04/facts/pf2024-facts-additions.csv)。实际逐次写入、命令和结果以各 SP 原文为准，正式建网另见 [逐条写入](../ft/FT-T01-007/output/model-writes.csv)。补测没有改变 [写入例外](../ft/write-exceptions.csv) 的任何一行。

## 复核举例

| 事实 | 核查内容 | 原文或交叉证据（相对 `results/T01/`） |
|---|---|---|
| F-219、F-274 | 线路类型末温、最小方式和随温度变化的电阻 | `spikes/SP-01/output-verify-fields.txt:40,58`；`ft/FT-T01-004/output/temperature.csv:2–3` |
| F-279 | 低压容差新建值 6%，本次对比 10%，恢复后回读 | `ft/write-sample.csv:13`；`spikes/SP-04/output.txt:390–397` |
| F-345 | `b:ipat` 按本次带电岛成员核查，补 F-117 | `spikes/SP-07/output-island-checked.txt:401–424,496–508` |
| F-346 至 F-348 | 三绕组第三端、流入有功和无功，补 F-129 至 F-131 | `ft/FT-T01-007/output/ports.csv:105–107`；`spikes/SP-07/output-station.txt:879–880` |
| F-359 | 限次 1 失败，恢复为 25 | `spikes/SP-11/output-limit.txt:295–307`；`ft/FT-T01-011/output/observations.json:21–32` |
| F-434、F-436、F-547 | 附加注入量、压降与故障前相量分开取数 | `spikes/SP-05/output-injection.txt:260–272,288–300`；`ft/FT-T01-005/output/prefault.csv` |
| F-482、F-549 | 电容器无功方向、计算后的分接档位 | `spikes/SP-11/output.txt:300–301,346–347` |
| F-500、F-634 | 同母线联合控制、饱和次暂态电抗 | `spikes/SP-05/output-joint.txt:198–205`；`spikes/SP-05/output-enums-sat.txt:39–41` |
| F-512 | `c:Pmax` 要与实发功率对照 | `spikes/SP-07/output-rating.txt:382–384` |
| F-600 | 退出运行方式时丢弃临时状态，核对恢复后的完整快照 | `spikes/SP-06/output.txt:965–967,1088–1090,1211–1213,1333–1335`；`ft/FT-T01-006/output/trials.csv:6–9` |
| F-674、F-675 | 电动机 Ik、Ith 在共同等值与分路馈入下的读数 | `spikes/SP-07/output-feeders.txt:501,631`；`ft/FT-T01-007/output/feeder-test.csv:9,15` |
| F-719、F-722、F-725、F-726 | N02-C03 两次接地故障的母联端口、A 相 I″k 和 ip | `spikes/SP-07/output-ground.txt:625–630,643–650`；`ft/FT-T01-007/output/ground-test.csv:14–18` |

G1 的所有属性编号、G2 的四项对应关系在 `coverage.json` 的同名字段中。未探查回收站恢复接口，T00 的 F-077 保持原结论。
