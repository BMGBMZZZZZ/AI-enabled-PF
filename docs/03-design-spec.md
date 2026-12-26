# 03 设计规范

> 版本 1.0-draft（2026-12-19）。这是**设计冻结前的草案**：标有【待 T00】或【待 T01】的内容要等对应任务拿到本机事实后才能定稿（见 `docs/02-process.md` 的 S2 阶段）。
> 执行方按本规范实现；发现本规范与 PF 2024 的实际情况不符时，不要自行改设计，写进任务结果目录的 `proposals.md`。

## 1 架构

```mermaid
flowchart TB
    A["执行代理<br/>OpenCode / Qoder CN / Codex"] -->|"读取"| K["Skill<br/>pf-operations · pf-engineering"]
    A <-->|"MCP（stdio）"| S["pf_mcp：MCP 外壳<br/>工具定义 · 参数校验 · 返回格式化"]
    S --> C["pf_core：核心库<br/>关口 · 任务 · 判定 · 归档 · 建网 · 计算"]
    C <-->|"本机进程间通信"| W["PF 工作进程（独立进程，单线程）"]
    W --> P["PowerFactory 2024"]
    C --> F["工作目录：任务状态 · 结果 · 日志 · 复现包"]
```

| 层 | 职责 | 约束 |
|---|---|---|
| Skill | 告诉代理按什么次序用工具、遇到什么情况怎么处置 | 纯文本和固定脚本；不含 PF 调用逻辑 |
| `pf_mcp` | 把核心库的功能暴露为 MCP 工具 | 只做定义、校验、格式化；不写业务逻辑；不直接调用 PF |
| `pf_core` | 全部业务逻辑 | 不依赖 MCP 开发包，可以被普通 Python 脚本直接调用 |
| PF 工作进程 | 唯一调用 `powerfactory` 模块的地方 | 独立进程；主线程串行执行；可以被强制结束并重建 |
| PF 适配层（在工作进程内） | 封装全部 PF API 调用 | PF 的类名、属性名、选项值只出现在这里和事实表生成的名称文件中 |

**为什么 PF 放在独立进程：** 据开源项目的实践，PF 在同一个进程内退出后无法再次启动；计算卡死时也只有结束进程才能恢复（LL-01、LL-02）。这两点由 T00 的实验 E-03、E-04 在本机证实。【待 T00】

**进程间通信方式**、**MCP 开发包的版本**、**是否使用 `powerfactory-tools` 作为依赖**：见 `docs/06-decisions.md` 中的待定决策 ADR-005、ADR-006、ADR-007。【待 T00、T01】

## 2 状态隔离

目标：**不改动使用者的任何已有工程；任务之间、工况之间互不影响。**

| 层级 | 做法 | 状态 |
|---|---|---|
| 工程 | 只操作本工具创建或导入的工程，名称以 `AIPF_` 开头。工具拒绝激活其他工程 | 确定 |
| 数据库 | 候选一：以内存副本方式连接（开源项目称 `/inMemory`，断开即丢弃，可与 PF 界面共存）。候选二：以常规方式连接，使用独立的 PF 用户。由 T00 的实验 E-02 比较后决定 | 【待 T00】ADR-004 |
| 工况 | 每个工况开始前恢复到基础状态。候选一：把工况的修改放进临时的网络变体（Variation）或运行方式（Operation Scenario），算完停用。候选二：记录修改前的值，算完逐项恢复并回读确认。由 T01 的 SP-06 比较后决定 | 【待 T01】ADR-008 |
| 计算命令的设置 | 计算前保存算例中计算命令的原设置，计算后恢复 | 确定 |

无论采用哪种做法，都必须满足：恢复之后做一次回读核对；回读不一致时，视为会话状态不可信，结束工作进程并重建，当前工况记为失败，不得继续算下一个工况（LL-13）。

## 3 流程关口

服务端按工程和工况记录所处的阶段，拒绝越序调用。

```mermaid
stateDiagram-v2
    [*] --> 未连接
    未连接 --> 已连接: pf_connect
    已连接 --> 已建网: pf_build_network / pf_import_project
    已建网 --> 已核对: pf_check_model 通过
    已核对 --> 潮流收敛: pf_run_loadflow 收敛（按工况）
    潮流收敛 --> 短路完成: pf_run_shortcircuit
    已核对 --> 已建网: 任何模型修改
    潮流收敛 --> 已建网: 任何模型修改
```

| 关口 | 拒绝条件 | 错误码 |
|---|---|---|
| 一切需要 PF 的工具 | 未连接 | `E_NOT_CONNECTED` |
| 模型核对 | 存在没有电源的带负荷电气岛；离网岛没有指定参考电源；回读与输入不一致 | `E_TOPOLOGY_INVALID` |
| 潮流、短路、批量 | 工程未通过核对 | `E_GATE_NOT_VERIFIED` |
| 短路 | 对应工况的潮流没有收敛 | `E_GATE_LF_NOT_CONVERGED` |
| 短路 | 故障岛内有变流器缺少短路参数（限流倍数等） | `E_GATE_MISSING_CONVERTER_DATA` |
| 写操作 | 没有有效的确认码 | `E_CONFIRM_REQUIRED` |
| 归档 | 存在未处理的问题；结果完整性校验不通过 | `E_GATE_OPEN_ISSUES`、`E_INTEGRITY` |

任何修改模型的操作（改属性、改开关、停运元件）之后，工程回到"已建网"，必须重新核对。批量任务内部对每个工况自动完成"修改 → 核对 → 潮流 → 短路"，核对不通过的工况记为被拒绝，不中断任务。

## 4 工具清单

共 21 个。实验性功能的 3 个工具（N−1、准动态、RMS）在版本 1.0 之后加入，这里不列。**不得增加本表以外的工具**（包括通用的脚本执行或命令执行工具）。

| 组 | 工具 | 作用 |
|---|---|---|
| 会话 | `pf_status` | 环境信息（PF 版本、Python 版本、连接方式）、当前工程和阶段、运行中的任务、未处理的问题 |
| | `pf_connect` | 启动工作进程并连接 PF |
| | `pf_disconnect` | 释放 PF |
| 工程 | `pf_build_network` | 由中立数据文件（`pf-neutral-network/1.0`）新建工程 `AIPF_<名称>` |
| | `pf_import_project` | 导入 PFD 文件为 `AIPF_<名称>` |
| | `pf_export_project` | 把当前工程导出为 PFD |
| | `pf_check_model` | 回读核对加拓扑检查，通过后进入"已核对" |
| 模型 | `pf_find_objects` | 按类和名称查找对象 |
| | `pf_get_attributes` | 读取对象的属性 |
| | `pf_set_attributes` | 修改属性、开关状态、投退状态；两步执行（预览、确认） |
| 计算 | `pf_run_loadflow` | 潮流 |
| | `pf_run_shortcircuit` | 短路 |
| | `pf_read_results` | 读取已有结果的摘要或片段 |
| 批量 | `pf_batch_submit` | 提交工况表，立即返回任务号 |
| | `pf_batch_status` | 查询进度（只读，不改变任务状态） |
| | `pf_batch_results` | 汇总和结果文件清单 |
| | `pf_batch_cancel` | 取消 |
| | `pf_batch_resume` | 续跑被中断的任务 |
| 判定归档 | `pf_check_criteria` | 按判据集判定，计算可信等级 |
| | `pf_export_archive` | 导出复现包 |
| 图形 | `pf_export_diagram` | 导出单线图（带结果） |

### 4.1 输入与输出

● 必填，○ 可选。全部工具另有第 5.2 节的统一返回字段。

| 工具 | 输入 | 特有输出 |
|---|---|---|
| `pf_status` | 无 | 见上表 |
| `pf_connect` | ○ `workspace`：工作目录 | 连接方式、启动耗时 |
| `pf_disconnect` | 无 | — |
| `pf_build_network` | ● `network_file`；○ `project_name` | 各类元件的数量；文件 `build_log.txt` |
| `pf_import_project` | ● `pfd_file`；○ `project_name` | 算例清单、各类元件数量 |
| `pf_export_project` | ● `out_file` | 文件路径 |
| `pf_check_model` | ○ `network_file`：有则做回读核对；○ `reference_source` | 电气岛数量及各岛的参考电源；回读差异数量；文件 `model_check.csv`；通过与否 |
| `pf_find_objects` | ● `class_name`；○ `name_filter`；○ `max_results`（默认 100） | 对象引用列表、总数、是否截断 |
| `pf_get_attributes` | ● `objects`（最多 50 个）；● `attributes` | 属性值表，带单位；超过 20 行写文件 |
| `pf_set_attributes` | ● `changes`：每项含对象、属性、新值；○ `confirm_token` | 无确认码：预览（原值、新值）和确认码。有确认码：执行并回读；写入 `change_log.csv` |
| `pf_run_loadflow` | ○ `case_id`（默认 `adhoc`）；○ `balanced`（是）；○ `consider_q_limits`（是）；○ `auto_tap`（是）；○ `auto_shunt`（否）；○ `load_voltage_dependency`（否）；○ `reference_source` | 是否收敛、迭代次数、电压最低和最高及所在母线、最大负载率及所在元件、网损；文件 `lf_bus.csv`、`lf_branch.csv`、`options.json` |
| `pf_run_shortcircuit` | ● `case_id`；● `method`：`iec60909` 或 `complete`；● `locations`：母线列表或 `all_buses`；● `fault_types`：`3ph`、`1ph_g`、`2ph`、`2ph_g`；`iec60909` 另需 ● `minmax`；○ `c_factor`；○ `break_time_s`（0.1）；○ `fault_duration_s`（1.0）；○ `fault_impedance_ohm`（0）；○ `conductor_temp_c` | 故障点数、I″k 的最大和最小及所在母线；文件 `sc_results.csv`、`sc_contributions.csv`、`options.json` |
| `pf_read_results` | ● `case_id` 或 `job_id`；● `kind`：`lf_bus`、`lf_branch`、`sc`、`summary`、`checks`；○ `filter`；○ `max_rows`（30） | 结果片段和完整文件路径 |
| `pf_batch_submit` | ● `cases_file`；○ `criteria_file`；○ `per_case_timeout_s`（300） | `job_id`、工况数；校验不通过时逐行列出原因，不提交 |
| `pf_batch_status` | ● `job_id` | 状态、完成数、成功数、被拒绝数、失败数、当前工况、已用时间 |
| `pf_batch_results` | ● `job_id` | 汇总；结果目录和文件清单 |
| `pf_batch_cancel` | ● `job_id` | 已完成数 |
| `pf_batch_resume` | ● `job_id` | 从第几个工况继续 |
| `pf_check_criteria` | ● `case_id` 或 `job_id`；● `criteria_file` | 通过数、不通过数、不通过清单（前 10 条）；文件 `checks.csv` |
| `pf_export_archive` | ● `case_id` 或 `job_id`；● `out_dir`；○ `include_project`（否） | 归档目录、文件清单和哈希 |
| `pf_export_diagram` | ● `out_file`；○ `show_results`：`none`、`lf`、`sc` | 文件路径 |

PF 一侧这些参数各自对应哪个属性、取什么值，由 T00 的事实表给出。【待 T00】

## 5 通用约定

### 5.1 单位、引用、路径

| 项目 | 约定 |
|---|---|
| 单位 | 电压 kV 和 p.u.；有功 MW；无功 Mvar；视在功率 MVA；电流 kA；相角 °；时间 s；负载率 %。与 PF 工程的显示单位设置无关：适配层负责统一（LL-06）【待 T00 的 E-08 确定做法】 |
| 标幺值基准 | 电压以母线标称电压为基准 |
| 对象引用 | `类名:对象名`，如 `ElmTerm:B11`。找不到或不唯一时报错，不做模糊匹配 |
| 路径 | 只能在工作目录内；工具返回相对于工作目录的路径 |
| 编码 | CSV 用 UTF-8 带 BOM；其余 UTF-8 |
| 返回长度 | 工具返回的文本不超过约 2000 字符；明细写文件，只返回摘要和文件路径（LL-09） |
| 选项记录 | 每次计算把实际生效的全部选项写入 `options.json`：请求值、来源、写入 PF 后回读的值（LL-12） |
| 写入后回读 | 凡是向 PF 写入选项或属性，都要回读确认；回读与写入不一致时报错。PF 对非法的枚举值可能不报错而按默认值计算（LL-05） |

### 5.2 统一返回

```json
{
  "ok": true,
  "stage": "潮流收敛",
  "summary": "工况 N01-C01 潮流收敛，母线 6 个，最低电压 0.935 p.u.（F2A），最大负载率 91.9%（L_F1a）",
  "files": ["runs/J0003/N01-C01/lf_bus.csv"],
  "warnings": ["break_time_s 使用了默认值 0.1 s"],
  "next": ["pf_run_shortcircuit", "pf_check_criteria"],
  "error": null
}
```

失败或被拒绝时 `ok` 为 `false`，`error` 为 `{"code": "...", "message": "...", "detail": ...}`。`next` 列出此时可以调用的工具。

## 6 错误码

| 错误码 | 含义 | 代理应做什么 |
|---|---|---|
| `E_NOT_CONNECTED` | 未连接 PF | 调用 `pf_connect` |
| `E_PF_UNAVAILABLE` | PF 无法启动（许可、被占用、未安装） | 停下，告知使用者 |
| `E_INPUT_INVALID` | 参数或输入文件不合法，附具体字段 | 修正后重试 |
| `E_OBJECT_NOT_FOUND` | 对象不存在或不唯一 | 用 `pf_find_objects` 核对 |
| `E_NOT_ALLOWED` | 操作的对象不属于 `AIPF_` 工程，或属性不允许修改 | 停下，告知使用者 |
| `E_TOPOLOGY_INVALID` | 模型核对不通过 | 按 `detail` 处理；不得绕过 |
| `E_GATE_NOT_VERIFIED` | 工程未通过核对 | 先调用 `pf_check_model` |
| `E_GATE_LF_NOT_CONVERGED` | 对应工况潮流未收敛 | 按工程层 Skill 的不收敛处置流程；不得绕过 |
| `E_GATE_MISSING_CONVERTER_DATA` | 变流器短路参数缺失 | 停下，请使用者补数据 |
| `E_GATE_OPEN_ISSUES` | 有未处理的问题，不能归档 | 列出问题 |
| `E_CONFIRM_REQUIRED` | 写操作缺少有效确认码 | 把预览交使用者确认 |
| `E_INTEGRITY` | 结果文件与计算完成时保存的摘要不一致 | 停下；结果不可用 |
| `E_PF_ERROR` | PF 命令返回错误，附 PF 输出窗口的相关内容 | 按提示处理或停下 |
| `E_TIMEOUT` | 超时，工作进程已重建 | 可重试一次 |
| `E_JOB_BUSY` | 任务正由另一个进程执行 | 等待，不得接管 |
| `E_JOB_NOT_FOUND` | 任务号不存在 | 核对任务号 |

## 7 可信等级

逐条结果（每个工况的每类计算）由服务端判定，取满足条件的**最低**等级。代理不能修改等级。

| 等级 | 条件（满足任一即落入） |
|---|---|
| X 无效 | 潮流未收敛；计算失败；被关口拒绝；完整性校验不通过 |
| C 待复核 | 故障点或工况所在电气岛内既没有外部电网也没有同步电源（纯变流器供电）；实验性功能的结果；完整法的初始状态与对应潮流不一致 |
| B 含假设 | 输入数据中有标为假设值的项；第 9 节中标"提示"的参数使用了默认值 |
| A 已验证 | 不属于以上情况 |

## 8 文件格式

### 8.1 网络文件

`pf-neutral-network/1.0`，见 `cases/README.md` 第 9 节和 `cases/networks/` 中的实例。建网时不认识的字段要报错，不得忽略。

### 8.2 工况表（CSV）

字段见 `cases/README.md` 第 4 节。`expect`、`expect_grade`、`covers`、`note` 是验证用的列，工具原样保留、不参与计算。

### 8.3 判据集（YAML）

```yaml
voltage:                 # p.u.
  - {level_kv: all, state: normal, min: 0.95, max: 1.05}
loading:                 # %
  - {class: line, state: normal, max: 100}
  - {class: transformer, state: normal, max: 100}
shortcircuit:
  breaking: {attribute: rated_breaking_ka, margin: 1.0}
```

上面的数值只是格式示例。判据由项目给出，工具不内置任何默认限值。

### 8.4 结果文件

| 文件 | 列 |
|---|---|
| `lf_bus.csv` | `case_id`, `bus`, `un_kv`, `u_pu`, `u_kv`, `angle_deg`, `island` |
| `lf_branch.csv` | `case_id`, `element`, `class`, `from_bus`, `to_bus`, `p_from_mw`, `q_from_mvar`, `p_to_mw`, `q_to_mvar`, `i_ka`, `loading_pct`, `loss_mw`；三绕组变压器另有 `third_bus`, `p_third_mw`, `q_third_mvar` |
| `sc_results.csv` | `case_id`, `location`, `fault_type`, `method`, `minmax`, `ikss_ka`, `ip_ka`, `ib_ka`, `ik_ka`, `ith_ka`, `skss_mva`, `purpose`, `confidence`, `note` |
| `sc_contributions.csv` | `case_id`, `location`, `fault_type`, `method`, `minmax`, `element`, `ikss_ka`, `angle_deg` |
| `checks.csv` | `case_id`, `item`, `object`, `value`, `limit`, `unit`, `pass`, `confidence`, `note` |
| `summary.csv` | `case_id`, `status`, `lf_converged`, `u_min_pu`, `u_max_pu`, `loading_max_pct`, `sc_done`, `violations`, `confidence`, `error_code` |

约定：

- `class` 用中立名称：`line`、`transformer`、`transformer3w`。
- 失电的母线和支路不出现在结果中。
- PF 不产生的量留空，并在 `note` 中写原因；不填 0，不用别的量代替。
- `status` 取 `ok`、`rejected`、`failed` 之一。任务"执行完毕"不等于每个工况都成功。
- `purpose`：`iec60909` 最大为"设备选型"，最小为"保护灵敏度"，`complete` 为"运行点短路"。

### 8.5 选项记录 `options.json`

```json
{
  "loadflow": {
    "balanced": {"requested": true, "source": "default", "pf_attribute": "<由事实表给出>", "written": 0, "readback": 0}
  },
  "shortcircuit": {
    "method": {"requested": "iec60909", "source": "explicit", "pf_attribute": "<由事实表给出>", "written": 1, "readback": 1}
  }
}
```

`source` 取 `explicit`（调用时传入）、`project`（项目配置）、`default`（本规范的默认值）。潮流和短路各自一节，互不覆盖。

### 8.6 任务目录

```
runs/<job_id>/
  job.json              任务状态
  cases.csv             工况表快照
  <case_id>/            每个工况一个目录：结果文件、options.json、log.txt
  lf_bus.csv  lf_branch.csv  sc_results.csv  sc_contributions.csv   全部工况合并
  summary.csv
  digests.json          各原始结果文件在计算完成时的 SHA-256
```

`job.json` 至少包含：`job_id`、`status`（`queued`、`running`、`interrupted`、`cancelled`、`finished`）、`created`（ISO 8601 带时区）、`total`、`done`、`ok`、`rejected`、`failed`、`current_case`、`cases_sha256`、`pf_version`、`code_commit`。

## 9 默认值

原则：默认值取偏保守的一侧；应由项目决定的量，默认值只是占位，使用时在 `warnings` 中提示，并把结果等级限制在 B。标准取值由任务方凭已有了解列出，未逐条核对标准原文；PF 自身的默认值以 T00 事实表为准。【待 T00】

| 参数 | 默认值 | 是否提示 | 说明 |
|---|---|---|---|
| cmax（1 kV 以上） | 1.10 | 否 | IEC 60909-0:2016 表 1 |
| cmax（1 kV 及以下） | 1.10 | 是 | 标准规定电压容差 +6% 取 1.05、+10% 取 1.10；容差不明时取 1.10 偏保守 |
| cmin（1 kV 以上） | 1.00 | 否 | 同上表 |
| cmin（1 kV 及以下） | 0.90 | 是 | 必须与 cmax 用同一个低压容差：+6% 为 1.05 / 0.95，+10% 为 1.10 / 0.90，不得混用。容差不明时取 +10%，最大和最小短路都偏保守。2026-12-26 更正，原为 0.95；依据为 T01 SP-04 实测和 PF 厂家说明，未核对标准原文 |
| `break_time_s` | 0.1 | 是 | 时间越短开断电流越大；应按实际最小分闸时间取 |
| `fault_duration_s` | 1.0 | 是 | 应取后备保护动作时间加断路器开断时间 |
| `fault_impedance_ohm` | 0 | 否 | — |
| `conductor_temp_c`（最小短路） | 取元件类型中的短路末温度；没有则必填 | — | 不设统一默认值 |
| `balanced` | 是 | 否 | 版本 1.0 只支持平衡潮流 |
| `consider_q_limits` | 是 | 否 | — |
| `auto_tap` | 是 | 是 | 只对已设为自动调压的变压器生效；与固定档位的结果对比时应关闭 |
| `auto_shunt` | 否 | 否 | — |
| `load_voltage_dependency` | 否 | 否 | 关闭时负荷按恒功率，对电压和负载率校核偏保守 |
| `per_case_timeout_s` | 300 | 否 | — |

## 10 Skill

两层，都放在仓库的 `skills/` 下，各有一个 `SKILL.md`。

| Skill | 内容 | 篇幅 |
|---|---|---|
| `pf-operations` | 标准操作次序：连接 → 建网或导入 → 核对 → 潮流 → 短路 → 判定 → 归档 → 最后才导出单线图。避坑清单（来自 T00、T01 的实测）。结果只引用文件，不凭记忆复述数值。遇到错误码时的对应动作 | 正文不超过约 150 行 |
| `pf-engineering` | 处置流程，由数值触发：潮流不收敛、电压越限、设备过负荷、短路电流超过设备额定、离网工况的结果如何解读 | 每个流程一个参考文件 |

操作层的结尾是一张触发表，把观察到的现象（如某母线电压低于判据、收到 `E_GATE_LF_NOT_CONVERGED`）对应到工程层的某个流程。

Skill 只能指示代理调用第 4 节的工具，不得指示代理自己编写 PF 脚本。

## 11 代码结构

```
src/
  pf_core/
    worker/            工作进程：启动、通信、超时、重建
    adapter/           PF 适配层（只在工作进程内导入 powerfactory）
      names.py         由事实表生成的名称和枚举，唯一来源
    model/             建网、导入、核对、读写
    study/             潮流、短路
    jobs/              批量任务、锁、断点
    checks/            判据、可信等级
    archive/           完整性摘要、复现包
    gates.py           流程关口
    errors.py          错误码
    schemas/           网络文件、工况表、判据集的校验
  pf_mcp/
    server.py          MCP 入口
    tools.py           21 个工具的定义
skills/
  pf-operations/SKILL.md
  pf-engineering/SKILL.md
tests/
  unit/                不需要 PF；用模拟对象
  live/                需要 PF；按验证案例
```

## 12 待定事项汇总

| 事项 | 由谁给出 | 影响 |
|---|---|---|
| 连接方式（内存副本或独立用户）；与 PF 界面能否共存 | T00 的 E-02 | 第 2 节；ADR-004 |
| 使用的 Python 版本和 MCP 开发包版本 | T00 的 E-00 | ADR-006 |
| 各工具参数对应的 PF 属性、枚举和默认值 | T00 的事实表 | 第 4.1、9 节；`names.py` |
| 单位统一的做法 | T00 的 E-08 | 第 5.1 节 |
| 是否依赖 `powerfactory-tools` | T01 的 SP-01 | ADR-007 |
| 工况的隔离和恢复做法 | T01 的 SP-06 | 第 2 节；ADR-008 |
| 各类元件在 PF 中的建模对应关系 | T01 的建模对应表 | `pf_build_network` |
| IEC 60909 最小短路是否施加变压器修正系数；分接头不在主分接时的处理 | T01 与 HC-01、HC-08 的对比 | `cases` 的差异归类 |
| 完整法在纯变流器孤岛的表现 | T01 的 SP-05 | 第 7 节的 C 级规则 |
| 单线图能否由脚本自动布局和导出、耗时 | T01 的 SP-09 | `pf_export_diagram` 是否保留在版本 1.0 |
