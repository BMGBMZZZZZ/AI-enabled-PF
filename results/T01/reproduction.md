# T01 离线复现说明

**在完整的本期仓库文件树中，使用 Windows 版 CPython 3.12.10 x64，从 `results/T01/` 执行下面两条检查。** 第一条重建交付表，第二条核验正常和拒绝路径。两者只需标准库，不加载 PowerFactory，不连接数据库，不访问网络，也不更新交付件。保留原目录层级，包括 `cases/`、`tools/verify_manifest.py` 和 `results/T00/facts/pf2024-facts.csv`。

```powershell
py -3.12 -I -B -X utf8 spikes/replay.py
if ($LASTEXITCODE -ne 0) { throw 'T01 逐文件复现失败' }
py -3.12 -I -B -X utf8 spikes/replay_check.py
if ($LASTEXITCODE -ne 0) { throw 'T01 离线回归失败' }
```

`py -3.12` 选择本机该系列解释器，补丁版本可用 `py -3.12 -I -B -X utf8 -c "import platform,sys; print(platform.python_version(),sys.maxsize>2**32)"` 核实。也可用同版本的独立解释器路径替换 `py -3.12`。需要能新建和清理系统临时目录、启动同一解释器的子进程。运行期间保持交付目录内容不变。不要在此目录里重定向保存日志。

## 1 结果怎么看

1. [replay.py](spikes/replay.py) 先查 [manifest.csv](replay/manifest.csv) 及 [summary.json](replay/summary.json)，再在新临时目录中逐步重建。正常时逐步打印序号、程序及新增文件数，最后输出 JSON。预期 `started_pf=false`、`preexisting_outputs=0`、`rebuilt=198`、`different=0`，退出码 0。每步新建的文件数及程序见 `summary.json` 的 `steps`。已交的派生表只作对照，复算开始前不在临时目录里。
2. [replay_check.py](spikes/replay_check.py) 在独立副本内先做归档和语义检查，故意改变调用次序、工程和故障点、返回码、单位、选相、连线、状态恢复、判据、差异、预测或来源，核对是否在预期位置拒绝。每一项都必须得到预期的退出状态和诊断，输出须与 [回归日志](ft/replay-tests.txt) 相同：373 项，正常 4，预期拒绝 369，失败 0，跳过 0。第 3、270、272、374 行分别是核对既有诊断、LF 副本首次登记、原字节不变复算、CRLF 副本重建四项正常路径。程序在全部检查结束后一次输出日志。
3. 确认复现后，从 [结果索引](index.md) 查业务含义。复现成功说明存档和计算路径可重现；历史中止、超差、越限、无效解及未评估项仍按 [报告](report.md) 保留。

**如何读“按预期拒绝”。** 这表示离线检查识别了副本中的故意改动。例如日志第 247 行的试验同时改写 N03-C02 T1 的 `c:loading`、结果事件和主表，让三者都等于高压端负载率。按独立来源的铭牌和两端实测电流复算，低压端仍较高，程序据此拒绝。第 284 行则只改动登记后的负载率取端，靠已交清单识别文件变化。两项分别验证计算关系和文件完整性，均未改动实际工程。

### 清单字段和计算范围

`path` 从仓库根目录起算，`role` 见下表；`step` 只对重建项填写，表示首次生成的步骤。`bytes`、`sha256` 按文本中 CRLF 归一为 LF 后的字节计算，保留 UTF-8 BOM，PNG 用原字节。`cases/MANIFEST.sha256` 另按案例文件的**原始字节**核对，`cases/suites/core.csv` 原生为 CRLF。不要统一转换案例行尾。

| `role` | 数量 | 复现时如何处理 |
|---|---:|---|
| `case` | 26 | 复制案例清单和其中 25 个文件。首先运行原版清单校验器，比较时使用未修改的 `cases/tools/compare.py` |
| `baseline`、`verifier` | 各 1 | 复制 T00 事实基线和案例校验程序；与案例清单一起另核对固定摘要 |
| `raw` | 153 | 复制 51 组 `output*.txt`、`calls-*.tsv`、`stderr-*.txt`，包括中止批次 |
| `retained` | 15 | 复制历史补证、原件核查记录、首轮人工表和 PNG，见下文 |
| `offline` | 36 | 复制离线入口和共用模块。按脚本中固定的 `ORDER` 执行 |
| `rebuilt` | 198 | 不复制；在空目录起步的 32 步中生成，逐个核对文件名、长度和摘要 |
| `document`、`script` | 46、29 | 核对说明、测试记录、复现程序及现场脚本摘要，不把这些文件当作派生表生成输入 |

清单合计 505 项，含 477 个 T01 文件及 28 个仓库内依赖文件；复制至重建目录的输入为 232 个。清单不递归登记 `replay/` 本身，也不含 [分支统计附件](branch-stat.txt)、本机 `workspace/`、`spikes/.venv/` 和 Python 缓存。登记文件自身由提交版本、清单摘要和重建后的元数据共同复核。须从可信提交取得文件；同包发布的摘要本身无法确认发布者身份。

**15 份保留件**见 [replay.py 的 RECEIPTS](spikes/replay.py)：SP-01 首次归档说明和补查、FT-T01-001 的三份历史诊断、FT-T01-004 的警告分类和旧热效应估算、两张 PNG、首轮建模表和事实表、版本核对及本机原件核对的两组 CSV/JSON。公开复现仅核实这些文件和相互关联的证据。首次归档补查在 FT 目录的副本可由 SP 原件重建。首轮 [报告](history/sp01-04/report.md) 保留当时内容，链接基准见 [快照说明](history/sp01-04/README.md)。

### 32 步分别做什么

| 步骤 | 内容 |
|---|---|
| 1–5 | 校验案例；由出口事件汇编诊断、核对历史补证；复建首轮证据、电机专项、首轮原版比较 |
| 6–9 | SP-04 低压和末温；第 7 步核对完整法、实测端电流相量和节点平衡，第 8 步由中立数据独立求解电路；SP-06 两种恢复 |
| 10–18 | 重建固定来源主表并执行原版比较；手算与一致性、三绕组、交流潮流、电压界、序网、峰值和热效应、建模对应、运行约束 |
| 19–23 | 三相端口预测核验、相量复算、单相等值；第 22 步核对单相预测、同点三相比值及两种零序分流算法；全表比较与归因 |
| 24–28 | 跨库重算记录、单线图；第 26 步核对批量耗时及每次命令的两种计时；批量潮流、调节和求解观察 |
| 29 | 从原文和建模记录核对并生成增补事实、直接证据及覆盖统计 |
| 30 | 复核进程、时序和告警，逐次列出写入、回读、保存与恢复，为命令的各字段标明来源 |
| 31 | 逐次核对求解计划、测量区间和用途，反查命令来源，对照跨进程复测；汇总测量通道，核对支路功率、拓扑、开路端及各端负载率 |
| 32 | 串联工况、原版比较、补比较、差异、测量及原始记录，复核舍入区间、极值和运行限制 |

原始事件以每行一条 JSON 读取，记录位置含文件名和行号。`log.txt` 由各次现场输出按 `input/runs.csv` 所示顺序拼接，可独立回到每个工作进程。`replay.py` 在每步检查新增、缺失和删除，最后再查所有输入及产物，并复核工作树中的原件。直接运行单个分析脚本可能在当前副本重写派生文件；排查时只在另取的副本中操作。

### 与前次本地登记的对应关系

提交 `dacccb1` 保留前次清单、派生表和回归日志。本版增加 [node_balance.py](spikes/SP-05/node_balance.py) 和五张派生表：第 7 步的 [terminal-phasors.csv](ft/FT-T01-005/output/terminal-phasors.csv)、[node-balance.csv](ft/FT-T01-005/output/node-balance.csv)、[node-sources.csv](ft/FT-T01-005/output/node-sources.csv)，第 22 步的 [ground-transfer.csv](ft/FT-T01-007/output/ground-transfer.csv)、[ground-zero.csv](ft/FT-T01-007/output/ground-zero.csv)。原测量、两份测前预测和主表沿用原件。各版在各自的空目录首次登记；复现时须使用同一提交内的脚本、清单、数据和日志。

## 2 另两种只读核验

**有完整的本任务 Git 历史时**，在同一工作目录执行：

```powershell
py -3.12 -I -B -X utf8 spikes/originals.py --history
if ($LASTEXITCODE -ne 0) { throw '现场版本复核失败' }
```

[originals.py](spikes/originals.py) 用 `git cat-file --batch` 查本地文件对象，核对 [逐项来源](ft/source-history.csv)、[历史汇总](ft/history-check.json)、首轮快照、T00 共用文件和两次预先提交的端口预测。早期 8 次仅有 N01 输入摘要，另 43 次有来源清单。1,122 条来源中 1,121 条直接对应当时提交；`output-details.txt:2` 列出的一份离线 `consolidate.py` 在 `dcad93c` 尚未入库，后来在 `fc6e1b9` 核实摘要相同。该批已中止。没有把补证写成当时的提交证据。完整 Git 对象缺失时这一项无法重建，普通离线复现仍可核对已交记录。

**仅原现场环境可查本机原件。** 需要原专用库日志、未去敏的标准错误、两份 PFD、四份 PNG、独立虚拟环境、T00 共用脚本和已配置的 `PF_HOME`。在该环境用 `& 'spikes/.venv/Scripts/python.exe' -I -B -X utf8 spikes/originals.py --local`。该入口调用原归档逻辑并确认没有导入 `powerfactory`。它按进程核对去敏前后的通知计数和摘要、库日志及导出文件，并与 [逐批核查](ft/originals.csv)、[汇总](ft/originals.json) 对照。`current_read_retries` 是本次重读计数，不能覆盖历史记录。公开树不含现场库、PFD、原始库日志和未去敏文件。

## 3 复现失败如何定位

- **启动前拒绝**：先查 `cases/` 原始字节、T00 基线、清单文件数、路径、角色及提示的第一个不一致文件。恢复同一提交的一整套文件；不要将其他轮次的结果拼入。`--record` 仅用于交付前第一次登记，在已有清单时拒绝覆盖，不能用于处理复核失败。
- **中途失败**：看最后一个成功步骤、异常中的程序名、事件行或首个不同的文件与行号。两份计划在现场补测前已登记：三相 `c35dc99`、单相 `d5c35c2`，对应摘要在 `ft/history-check.json:17–20`。计划、输入、现场输出和派生表不能互相替代。
- **其他 Python 版本**：默认复核可尝试运行，但仍逐文件精确核对；登记和回归只允许指定环境。下表列出本版在 Windows x64 的首次差异。没有改变输出精度或放宽限差。复现脚本以同一解释器启动各步，不能混用安装。

| 解释器 | 首次不同的文件和位置 | 实得 SHA-256（LF） | 登记版 SHA-256（LF） |
|---|---|---|---|
| CPython 3.10.11 | 第 13 步，`ft/FT-T01-007/output/lf-summary.csv:7`，N02-C02 `all_branches_mw` 最后一位不同 | `5ae41064c23fe6feed413b5efea6d32d2b6dd787ba280589f689bf6140864636` | `8e4fafd5d1e3399f47da239706affc7d7f9ef0ce0c8baaf08199e10d4d5d5633` |
| CPython 3.14.3 | 第 7 步，`ft/FT-T01-005/output/node-balance.csv:5`，LD1 故障时 M11 的 `conditional_net_imag_ka` 不同 | `3f16e8832550983128a548c2ff7bfa2f79efde0828945f1c06ff19774f1d01f2` | `f7622caf6b72fa715917aab2ba89fc5d893fa8d45e7b662402fa9f9f7b751fc0` |

兼容性试验在登记前运行 `python -I -B -X utf8 -c "import sys; sys.path.insert(0,'spikes'); import replay; replay.rebuild()"`，均返回非零状态。3.10 本机全局安装在 UTF-8 模式加载 `site` 时另遇解码错误，以上 3.10 结果取自无第三方包的临时虚拟环境，未修改系统安装。

在 3.14.3 的另一空目录单独检查前七步，第 7 步仅[节点表](ft/FT-T01-005/output/node-balance.csv)不同。差异位于第 5、14 行，均为条件复算所用邻点的电流平衡余量。例如第 5 行虚部在登记环境为 `2.7755575615628914e-17 kA`，3.14.3 为 `0.0 kA`。前次提交 `dacccb1` 尚无此表，当时 3.14.3 的首次差异在第 13 步 `ft/FT-T01-007/output/lf-iterations.csv:6`。两版均按各自清单的 LF 归一化字节判定。

## 4 与重做现场试验的区别

离线复现从已归档的本机测量出发，重新枚举工况、复算电路、检验来源、判据和结果。不会重新求解 PF、导出 PFD 或布局图纸。独立电路复算与依赖实测条件的模型分开，详见 [SP-07](spikes/SP-07/notes.md) 和 [SP-05](spikes/SP-05/notes.md)。

[参考实现核查](spikes/SP-07/reference.md)第 1、4 节另列 pandapower 3.5.6 的 Git 对象及两个 PyPI 发行包的文件摘要。检查上游原件需要自行持有对应文件；本仓库重建只用标准库和已登记的案例、记录及脚本。它不调用 pandapower，也不重做上游环境的参考值发布流程。

各 FT 的 `input/commands.md` 保存当时的现场命令、执行次序和前置状态。已有工作库中保留了工程、图纸、运行方式和导入副本。不得在原库重放首次创建、首次导入或 SP-09 布局；新的现场验证需要单独的空库、输出位置、环境与许可预检，并按当时版本和工况逐步执行。不要把新测量、进程号或时间戳写回这套原件。
