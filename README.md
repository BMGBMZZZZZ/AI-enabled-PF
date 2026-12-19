# AI-enabled-PF

让 AI 编码代理按固定、可核查的流程驱动 DIgSILENT PowerFactory 2024 做潮流、短路和批量计算，并交出可复现、带可信等级的结果。

> DIgSILENT 和 PowerFactory 是 DIgSILENT GmbH 的商标。本项目是独立项目，与 DIgSILENT GmbH 无关。使用本项目需要自己的 PowerFactory 许可。本仓库不包含 PowerFactory 的任何文档和数据。

## 当前状态

| 项目 | 内容 |
|---|---|
| 阶段 | S0 事实基线 |
| 可执行的任务 | **T00 环境与事实基线**（`tasks/T00-environment-and-facts.md`），停止点 1 已通过（附条件），继续执行到停止点 2 |
| 下一步由谁做 | 执行方（Windows 上的编码代理） |
| 产品代码 | 尚未开始。按 `docs/02-process.md`，先取得事实、验证能力、冻结设计，然后才写产品代码 |

任务状态以 `tasks/README.md` 为准。

## 三方分工

| 角色 | 是谁 | 做什么 |
|---|---|---|
| 项目负责人 | 仓库所有者 | 决策；合入拉取请求；完成必须由人做的检查 |
| 任务方 | Claude（云端，没有 PowerFactory） | 写规范、任务、验证案例和参考值；依据仓库中的文件验收 |
| 执行方 | Windows 上的编码代理 | 在 PowerFactory 上实验和验证；写代码；提交结果和证据 |

仓库是三方之间唯一的文件通道。

## 目录

| 路径 | 内容 | 谁可以写 |
|---|---|---|
| `AGENTS.md` | 执行代理必须遵守的规则 | 任务方 |
| `docs/01-charter.md` | 项目章程：目标、范围、角色、原则 | 任务方 |
| `docs/02-process.md` | 开发方法：阶段、任务流转、证据标准 | 任务方 |
| `docs/03-design-spec.md` | 设计规范：架构、工具、关口、数据格式、默认值 | 任务方 |
| `docs/04-lessons-and-prior-art.md` | 经验教训与开源借鉴 | 任务方 |
| `docs/05-requirements-traceability.md` | 需求清单与追溯矩阵 | 任务方 |
| `docs/06-decisions.md` | 决策记录 | 任务方 |
| `docs/07-naming-conventions.md` | 命名规范 | 任务方 |
| `tasks/` | 任务看板和任务文件 | 任务方 |
| `cases/` | 验证案例包：11 个虚构网络、39 个工况、独立参考结果 | 任务方 |
| `reviews/` | 验收记录 | 任务方 |
| `tools/`、`.github/` | 仓库的检查脚本和自动检查 | 任务方 |
| `results/` | 各任务的结果和证据 | 执行方（只写当前任务的子目录） |
| `src/`、`skills/`、`tests/` | 代码、技能、测试 | 执行方 |

拉取请求会自动检查两件事：`cases/` 没有被改动；受保护的路径没有被改动。

## 怎么开始

### 执行方

1. 克隆仓库，完整阅读 `AGENTS.md`。
2. 阅读 `tasks/README.md`，找到状态为 `OPEN` 的任务，阅读任务文件和它列出的依据。
3. 向使用者复述要做什么，确认后开始。

### 项目负责人

把下面这段话交给执行代理即可：

> 这是仓库 `BMGBMZZZZZ/AI-enabled-PF`。请先完整阅读 `AGENTS.md`，再阅读 `tasks/README.md` 和其中状态为 OPEN 的任务文件及其依据。读完后，用三五句话向我复述你要做哪个任务、做到哪个停止点、交付什么，等我确认后再开始。严格遵守 `AGENTS.md`，遇到其中列出的情况立即停下来问我。

每个任务结束后，执行方会推送分支并开拉取请求。任务方把验收记录写进 `reviews/`。

**只合入 `reviews/` 中验收结论为"通过"的拉取请求。** 自动检查只能发现违规，不能阻止合入；它通过也不代表任务通过。合入前要满足的三个条件见 `docs/02-process.md` 第 2.4 节。

## 验证案例

`cases/` 中的全部数据是虚构的。参考结果由独立于 PowerFactory 的工具（pandapower）计算，并有 15 个短路值按 IEC 60909 的公式手算复核。详见 `cases/README.md`。
