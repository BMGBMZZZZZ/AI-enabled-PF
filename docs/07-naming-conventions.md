# 07 命名规范

> 版本 1.0（2026-12-19）。适用于仓库内的全部文件、编号和代码。

## 1 文件和目录

| 对象 | 规则 | 例 |
|---|---|---|
| 目录 | 小写英文，连字符分隔 | `results/`、`tasks/templates/` |
| 规范文件 | 两位序号加连字符加英文短名，`.md` | `docs/03-design-spec.md` |
| 任务文件 | `T` 加两位序号加连字符加英文短名 | `tasks/T01-capability-spikes.md` |
| 验收记录 | 任务编号加 `-review-` 加轮次 | `reviews/T00-review-1.md` |
| 结果目录 | `results/` 加任务编号 | `results/T00/` |
| Python 模块和脚本 | 小写英文，下划线分隔 | `pf_core/short_circuit.py` |
| 数据文件 | 小写英文，连字符或下划线，带单位或含义 | `lf_bus.csv`、`pf2024-facts.csv` |

文件名一律用英文和数字，不用中文、空格和括号；文件内容用中文。文件名里不带版本号，版本写在文件开头并由 Git 记录历史。

## 2 编号

| 对象 | 格式 | 例 | 定义位置 |
|---|---|---|---|
| 需求 | `REQ-<域>-<两位序号>` | `REQ-SC-02` | `docs/05-requirements-traceability.md` |
| 决策 | `ADR-<三位序号>` | `ADR-004` | `docs/06-decisions.md` |
| 经验教训 | `LL-<两位序号>` | `LL-07` | `docs/04-lessons-and-prior-art.md` |
| 任务 | `T<两位序号>` | `T03` | `tasks/README.md` |
| 任务内的验收项 | 任务编号加 `-A` 加两位序号 | `T00-A05` | 各任务文件 |
| 实验（事实探查） | `E-<两位序号>` | `E-03` | `tasks/T00-*.md` |
| 能力验证 | `SP-<两位序号>` | `SP-04` | `tasks/T01-*.md` |
| 网络 | `N<两位序号>_<简称>` | `N06_CN35` | `cases/README.md` |
| 工况 | `N<序号>-C<两位序号>`；缺陷工况用 `X`；批量用 `B` | `N06-C01`、`N03-X01` | `cases/suites/*.csv` |
| 手算复核点 | `HC-<两位序号>` | `HC-08` | `cases/expected/hand_checks.csv` |
| 现场测试记录 | `FT-<任务编号>-<三位序号>` | `FT-T05-003` | 各任务的结果目录 |
| 错误码 | `E_` 加大写英文下划线 | `E_GATE_LF_NOT_CONVERGED` | `docs/03-design-spec.md` |

需求的域：`ENV` 环境、`CON` 连接与隔离、`PRJ` 工程与建网、`MDL` 模型读写、`LF` 潮流、`SC` 短路、`BAT` 批量、`CHK` 判据与等级、`ARC` 归档、`GATE` 流程关口、`UNIT` 单位、`OUT` 输出、`SKL` 技能、`EXP` 实验性功能。

## 3 代码中的名称

| 对象 | 规则 | 例 |
|---|---|---|
| MCP 工具 | `pf_` 加动词加名词，小写下划线 | `pf_run_loadflow` |
| 工具参数、结果文件的列 | 小写下划线；带物理量的以单位结尾 | `break_time_s`、`ikss_ka`、`u_pu` |
| 单位后缀 | `_kv`、`_pu`、`_mw`、`_mvar`、`_mva`、`_ka`、`_deg`、`_s`、`_pct`、`_km`、`_ohm`、`_c`（摄氏度）、`_hz` | — |
| 对象引用 | `类名:对象名`；重名时用工程内完整路径 | `ElmTerm:B11` |
| PF 中由本工具创建的对象 | 以 `AIPF_` 开头 | 工程 `AIPF_N01_RAD` |

## 4 Git

| 对象 | 规则 | 例 |
|---|---|---|
| 主干 | `main`，只由任务方写入 | — |
| 任务分支 | `task/<任务编号>-<英文短名>` | `task/T00-environment-and-facts` |
| 提交说明 | `<任务编号>: <做了什么>`，中文 | `T00: 完成实验 E-01 至 E-03` |
| 拉取请求标题 | `<任务编号> <任务名> 第 <轮次> 次提交` | `T00 环境与事实基线 第 1 次提交` |

## 5 路径和敏感信息的写法

提交到仓库的任何文件中，本机路径和账号用占位符代替：

| 实际内容 | 写成 |
|---|---|
| PF 安装目录 | `<PF_HOME>` |
| 工作目录 | `<WORKSPACE>` |
| Windows 用户目录、用户名 | `<USER_HOME>`、`<USER>` |
| PF 用户名、许可服务器地址、许可编号 | 不写入；必要时写 `<REDACTED>` |
