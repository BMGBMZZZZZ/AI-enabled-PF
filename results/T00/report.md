# T00 环境与事实基线报告（第 1 次提交）

| 项目 | 内容 |
|---|---|
| 执行代理 | OpenCode CLI 2.6.4，见 `env.json` 的 `agent` |
| 日期 | 2026-12-19，见各 `output.txt` 的 `at` |
| 分支与提交号 | `task/T00-environment-and-facts`，基线 `3e37143`，现场证据汇总 `e8e5c6e`；各次脚本提交号见 `ft/*/record.md` |
| PF 版本 / Python 版本 | PF 2024 x64，文件版本 24.0.2.0；CPython 3.12.10 x64，见 `env.json` 第 8–34 行 |
| 本次范围 | 停止点 1：E-00 至 E-04。等待 `reviews/T00-review-1.md` |

## 1 结论

1. 选用本机与 PF 接口共同支持的最高版本 CPython 3.12.10 x64，新建虚拟环境中 MCP 2.4.0 可导入，要求 Python ≥3.11（E-00，`env.json` 第 8–40 行）。
2. 外部启动有间歇性异常：五次成功四次，成功样本 `GetApplicationExt` 平均 11.866260 s，第五次异常退出；另一次恢复成功单列（E-01，`ft/FT-T00-002/output/summary.json` 第 2–4、62–92 行）。
3. 建议默认关闭界面、独占隔离库并常规连接；同一用户在同库打开界面时，常规连接两次均被拒绝，内存副本只成功一次，无法承诺稳定共存（E-02，`ft/FT-T00-003/record.md`、`output/summary.json` 的 `samples`）。
4. 释放应用后，同一进程三次均报 7000，新进程三次均成功（E-03，`ft/FT-T00-004/output/summary.json`）。
5. 在启动调用中终止工作进程，两次父进程均收到 `BrokenPipeError`，新进程均能重连原库，输出窗口未报告锁定或修复（E-04，`ft/FT-T00-005/output/summary.json` 第 50–105 行）。
6. 非法枚举、单位隔离以及最小网络的潮流和短路对比均未验证，分别对应停止点后的 E-06、E-08、E-05。

## 2 验收项逐条结果

以下仅为执行方自查。相对路径以 `results/T00` 为起点，未到执行阶段的项目列为不适用。

| 验收项 | 结果 | 证据文件和位置 | 说明 |
|---|---|---|---|
| T00-A01 | 满足 | `env.json`，`experiments/E-00/output.txt` 第 3、14、22 行 | 文件版本已读；服务包标识和许可类型标为读不到 |
| T00-A02 | 未满足 | `experiments/E-00` 至 `E-04` 的 `script.py`、`output.txt`、`notes.md` | 本批齐全；全任务要求的其余目录待下一停止点 |
| T00-A03 | 满足 | `ft/FT-T00-003/output/summary.json` 各样本 `lines`、`recheck_line`；`experiments/E-02/notes.md` | 四种组合各两次，含失败，见第 3 节 |
| T00-A04 | 满足 | `experiments/E-03/output.txt` 第 23、41、67、85、111、129 行；`experiments/E-04/output.txt` 第 31–34、54、65–68、88 行 | 中断观测边界经项目负责人确认，见 `questions.md` |
| T00-A05 | 不适用 | `tasks/T00-environment-and-facts.md` 第 4 节 E-05（仓库根目录起） | 未建网或计算 |
| T00-A06 | 不适用 | 同上 E-06 | 未测枚举 |
| T00-A07 | 不适用 | 同上 E-07、E-08 | 未建索引或验证单位 |
| T00-A08 | 不适用 | 任务文件第 5 节 | 未生成事实表 |
| T00-A09 | 不适用 | 任务文件第 5 节 | 未抽查事实表 |
| T00-A10 | 未满足 | 本报告第 1、6 节 | 只回答了本阶段有实验依据的问题 |
| T00-A11 | 满足 | 第 10 节文件清单；`experiments/probe.py` 的 `error` 和 `connect` | 只记录脱敏结果、方法出处和脚本启动状态，未附手册或数据库 |
| T00-A12 | 满足 | 第 9、10 节 | 仅实验和证据，无产品代码 |

## 3 现场验证

| 记录 | 内容 | 结论 |
|---|---|---|
| [FT-T00-001](ft/FT-T00-001/record.md) | 环境与隔离 | 空库启动，安装与库路径回读匹配 |
| [FT-T00-002](ft/FT-T00-002/record.md) | 独立进程启动 | 末次异常，保留原始样本 |
| [FT-T00-003](ft/FT-T00-003/record.md) | 连接对比 | 内存副本在成功连接时未保留工程，工作集更大 |
| [FT-T00-004](ft/FT-T00-004/record.md) | 进程重启 | 本机需要新进程 |
| [FT-T00-005](ft/FT-T00-005/record.md) | 中断及重连 | 父进程能观测中断，原库可重连 |

E-02 指标摘自 `ft/FT-T00-003/output/summary.json` 第 4–162 行。每格按尝试顺序排列，耗时单位 s；工作集为承载 PF 的 Python 进程，单位字节，依次为连接后和激活后。首个常规样本含新库初始化；未做大模型性能推断。

| 界面 / 方式 | 调用耗时或错误 | 工作集（连接 → 激活） | 常规重连可见工程 |
|---|---|---|---|
| 关 / 常规 | 10.0331；7.7869 | 258744320 → 266616832；259055616 → 267456512 | 是；是 |
| 关 / 内存副本 | 17.4864；12.7345 | 992264192 → 1000173568；992317440 → 1000263680 | 否；否 |
| 开 / 常规 | 7.3737、7.4128，均报 4002 | 均未连接 | 未创建 |
| 开 / 内存副本 | 异常退出，无返回耗时；11.5487 | 首次不可测；991928320 → 999788544 | 未创建；否 |

每次连接均显式指定实验工作库，成功后回读安装目录和工作目录。原始日志的 `launch`、`location`、`connected` 记录入参、路径匹配和模块；E-00 初版未记录模块。界面期间的人工观察见 [问题记录](questions.md) 和 FT-T00-003。启动方式依据本机安装手册的工作目录、内存副本及实例参数章节；接口依据本机 Python 参考手册 `GetApplicationExt`、`Application`、`DataObject`、`IntPrj` 以及错误码手册 4002、7000 条。没有复制既有项目代码。

## 4 单元测试

本任务无。离线复核命令为 `py -3.12 -I -B experiments/collect.py`，在 `results/T00` 执行。它从原始记录核对样本、进程、回读、清理及时间，生成各 `ft/*/output/summary.json` 和对应 `log.txt`。复核只适用于本次记录。

## 5 与规范或预期不符的地方

- LL-03 的常规连接冲突在本机出现；内存副本与界面共存出现一次成功和一次异常。E-01 在没有界面的常规连接下也出现相同退出码，不能据此将异常归因于内存副本或界面。
- LL-01 与 E-03 结果一致。LL-02 关于卡死的判断尚无实测依据；E-04 只观察了主动中断。

## 6 没做或没验证的内容

- 到停止点后未做 E-05 至 E-10、接口事实表、产品开发和验证案例。未对真实使用者工程或默认工作库做测试。
- 未读到单独的服务包名称或许可类型。代理能力依据 `env.json` 的 `agent.basis`，没有执行 MCP 协议互通或目录 Skill 加载测试。
- E-04 仅验证启动调用中断。首次目标确认到管道异常日志约 14 ms，未采集单独退出耗时；第二次从终止请求到观测通信中断约 12 ms（FT-T00-005 摘要第 92–104 行）。无法观测被终止进程内部的异常；没有发生 120 s 超时，未验证真实卡死、计算中断、数据库完整性和许可服务器侧席位状态。

## 7 遇到的问题

- 启动异常均为 `0xC0000409`，Windows 事件指向 `ucrtbase.dll`。见 `experiments/E-01/recovery.txt` 第 2–3 行和 `experiments/E-02/diagnostic.txt`。未确定根因。两次均停下，经确认后才继续。
- 界面手动启动、退出前预检和日志占用见 `questions.md`。E-04 首次中断触发 Windows 管道错误 109，外层记录后停止；补充管道观察处理后从重连继续，保留首次记录。
- MCP 包用于核对导入，随包安装的 pywin32 用于 Windows 版本、进程模块和工作集记录。依赖版本与许可见 `env.json` 的 `sdk.environment_packages`。本次只在临时虚拟环境安装。

## 8 需要任务方或项目负责人决定的事项

处理边界及项目负责人答复见 `questions.md`。连接方式与版本建议供任务方评审，尚未冻结。等待首轮验收记录。

## 9 PF 中创建的对象的清理情况

仅 E-02 创建 `AIPF_T00_` 工程。常规组 `closed_normal_1`、`closed_normal_2` 已删除并回读；内存副本组 `closed_memory_1`、`closed_memory_2`、`open_memory_2` 在重连后均不存在。全名和行号见 FT-T00-003 摘要。其他尝试未创建工程。

各实验库均已清理：见 E-00、E-04 的 `output.txt` 末行，E-01 的 `recovery.txt` 末两行，E-02、E-03 的 `cleanup.json`。后两次曾遇 WinError 32，确认无会话、可独占读取后完成清理。临时虚拟环境和空工作目录已删除。

## 10 自查表

| # | 自查项 | 是 / 否 |
|---|---|---|
| 1 | 仅做本任务本阶段内容 | 是 |
| 2 | 受保护路径无改动 | 是 |
| 3 | 验收项逐条列出结果和依据 | 是 |
| 4 | 数字可追溯至已提交文件或标注的原始统计 | 是 |
| 5 | 区分现场和单元测试 | 是 |
| 6 | 已列出未做或未验证内容 | 是 |
| 7 | 未放宽判据、改期望、跳过或删除测试 | 是 |
| 8 | 未提交手册文本、属性目录、许可敏感信息、本机路径或账号 | 是 |
| 9 | 已清理临时工程 | 是 |
| 10 | 命名已核对 | 是 |

`git diff --stat main...HEAD`：

```text
 results/T00/env.json                          | 180 ++++++++++++
 results/T00/experiments/E-00/notes.md         |   4 +
 results/T00/experiments/E-00/output.txt       |  27 ++
 results/T00/experiments/E-00/script.py        |  87 ++++++
 results/T00/experiments/E-01/notes.md         |   4 +
 results/T00/experiments/E-01/output.txt       |  89 ++++++
 results/T00/experiments/E-01/recovery.py      |  45 +++
 results/T00/experiments/E-01/recovery.txt     |  25 ++
 results/T00/experiments/E-01/script.py        |  28 ++
 results/T00/experiments/E-02/cleanup.json     |   8 +
 results/T00/experiments/E-02/diagnostic.txt   |  16 +
 results/T00/experiments/E-02/notes.md         |   4 +
 results/T00/experiments/E-02/output.txt       | 401 ++++++++++++++++++++++++++
 results/T00/experiments/E-02/script.py        | 160 ++++++++++
 results/T00/experiments/E-03/cleanup.json     |   7 +
 results/T00/experiments/E-03/notes.md         |   3 +
 results/T00/experiments/E-03/output.txt       | 133 +++++++++
 results/T00/experiments/E-03/script.py        |  36 +++
 results/T00/experiments/E-04/notes.md         |   4 +
 results/T00/experiments/E-04/output.txt       |  93 ++++++
 results/T00/experiments/E-04/script.py        | 115 ++++++++
 results/T00/experiments/collect.py            | 147 ++++++++++
 results/T00/experiments/probe.py              | 239 +++++++++++++++
 results/T00/ft/FT-T00-001/input/commands.md   |  12 +
 results/T00/ft/FT-T00-001/log.txt             |  27 ++
 results/T00/ft/FT-T00-001/output/summary.json | 180 ++++++++++++
 results/T00/ft/FT-T00-001/record.md           |   7 +
 results/T00/ft/FT-T00-002/input/commands.md   |   9 +
 results/T00/ft/FT-T00-002/log.txt             |  89 ++++++
 results/T00/ft/FT-T00-002/output/summary.json |  93 ++++++
 results/T00/ft/FT-T00-002/record.md           |   7 +
 results/T00/ft/FT-T00-003/input/commands.md   |  23 ++
 results/T00/ft/FT-T00-003/log.txt             | 401 ++++++++++++++++++++++++++
 results/T00/ft/FT-T00-003/output/summary.json | 193 +++++++++++++
 results/T00/ft/FT-T00-003/record.md           |  14 +
 results/T00/ft/FT-T00-004/input/commands.md   |   7 +
 results/T00/ft/FT-T00-004/log.txt             | 133 +++++++++
 results/T00/ft/FT-T00-004/output/summary.json |  60 ++++
 results/T00/ft/FT-T00-004/record.md           |   7 +
 results/T00/ft/FT-T00-005/input/commands.md   |   9 +
 results/T00/ft/FT-T00-005/log.txt             |  93 ++++++
 results/T00/ft/FT-T00-005/output/summary.json | 106 +++++++
 results/T00/ft/FT-T00-005/record.md           |   7 +
 results/T00/questions.md                      |  42 +++
 results/T00/report.md                         | 155 ++++++++++
 45 files changed, 3529 insertions(+)
```
