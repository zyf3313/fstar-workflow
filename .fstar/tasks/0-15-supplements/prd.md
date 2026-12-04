# fstar 0.15 补充事项

> 本任务在 0.15 验收完成后开始，不修改 `fstar-1-0-refactor` 任务的代码与文档。
> 依据：2026-12-04 对 DCC standard-dev 的对比、对 erp-contract `spec/` 的调研、对 fstar 0.15 设计的复核，以及关于执行者选择的讨论。

## 目标

在不破坏 0.15「脚本推进阶段、规则保持轻量」的前提下，补上三类能力：

1. 产物质量与验证新鲜度：full 模式的设计稿有内容清单和独立评审；`verify` 能证明「之后没有改过代码」。
2. 初始化覆盖体系：`fstar init` 按「通用核心 + 技术栈包」初始化出接近成熟项目规范覆盖面的项目知识，且不把 Java 规则塞给前端项目。
3. 知识保鲜与执行者选择：历史规则有对账和体检；长串行任务可按耗时派给子 agent，主 agent 保持可对话。

## 范围

**做**：R1–R8。

**不做**：

- 不改 0.15 的阶段、模式、确认、注入、hook 的核心机制。
- 不恢复 DCC 的 13 节点、每节点 `check.mjs`、`contract.mjs`、skipPolicy、`criteria.md`、`walkthrough.md`、`reads.md`、fast-forward 自动放行。
- 不把通用语言规范（TS/React/Rust/Java 风格）复制进知识库；这些留在现有 skill，知识库只写项目 delta。
- 不在本任务里实现全部技术栈规则；只实现覆盖矩阵、栈检测、包骨架和每包的最小探针集。

## 需求

### R1 设计质量（full 模式）

- R1.1 `fstar-plan` 的「完整版」design 模板在现有五个大项（背景、目标与非目标、方案含取舍、关键决策、风险）下补五个维度，简版不要求：
  1. 变更范围：逐个文件，标明新增/修改；契约写到类名、字段、方法签名、路径常量，不用目录或通配。
  2. 接口与数据契约：调用方、提供方、契约、联调顺序。
  3. 失败与兼容：异常路径、边界条件、兼容方式、迁移与回滚。
  4. 验证方式：每个任务项怎么验，以及 A-xxx → 用例/命令的映射。
  5. 明确不做的范围。
- R1.2 完整版技能正文仍不超过 3KB；超出的细节放操作手册。
- R1.3 full 模式且写了 `design.md` 时，离开 plan 前必须有设计评审结论。评审复用 `fstar-check` 角色（pre-tool 已允许在 plan 阶段派发），只读，检查缺角度、契约缺失、失败路径、回滚；结论行 `FSTAR-DESIGN: pass|issues`，由 worker-result 写入 task.json 的 `review`（或新增 `design_review` 字段）。
- R1.4 设计评审不通过时，`fstar next` 拒绝离开 plan；issues 由主 agent 修 design 后重评。简版或没有 design.md 的任务不受影响。

### R2 验证新鲜度

- R2.1 `fstar verify` 在记录每条结果的同时，记录当前工作区指纹：`git status --porcelain` 的输出加工作区文件内容哈希（或 `git diff` 哈希），写入 task.json / mode.json 的 `verify`。
- R2.2 work 出口比较当前指纹与 `verify` 时的指纹；不一致则拒绝离开 work，并列出变化的文件。
- R2.3 验收命令文本或识别出的测试文件内容变化时，确认失效（沿用 6.10，补测试）。
- R2.4 项目级 `exit_checks` 支持调用项目脚本；在手册中推荐「通过后记指纹、`--check` 只核对、`--check --require-clean` 要求无未提交改动」的约定（参考 erp-contract `spec/backend/script/verify.py`），但不强制内核实现。

### R3 安全与提示

- R3.1 不可逆操作清单写入 `fstar-work` 技能或一条知识规则：`reset --hard`、`git clean -fd`、force push、删除用户数据、`npm publish`/生产部署。执行前必须单独确认，并说明目标、后果、恢复方式。
- R3.2 `fstar confirm` 的章节校验除「为空」外，拒绝占位内容：`待填`、`待补`、`TODO`、`TBD`。
- R3.3 accept 输出按 A-xxx 逐条列出：通过 / 未通过 / 由你判断；数据来自 `verify.results` 与 `verify.manual`。

### R4 初始化覆盖体系（通用）

- R4.1 新增一份 `init-coverage.md` reference（不参与注入预算，只在 init 时读取），定义五个核心域：
  1. 项目与环境
  2. 生命周期
  3. 契约与安全
  4. 实现约定
  5. 验证与债务
- R4.2 每个域由「探针 + 输出类型」组成。每格结果只能是四种之一：规则 / 提问 / 不适用（写原因）/ 现状（不是规则）。
- R4.3 技术栈包：后端（Java/Spring、Node/Nest、Go、Rust）、前端（React/Next、Vue）。每包提供路径 glob、探针和规则模板；只有检测到该栈才启用。
- R4.4 栈检测：按清单文件与目录判断（`pom.xml`、`build.gradle`、`package.json`、`Cargo.toml`、`go.mod`、`tsconfig.json`、`vite.config.*`、`next.config.*` 等）；monorepo 记录多个栈；结果写入 index。
- R4.5 证据优先顺序：配置与构建 → 代码模式（频率加例外）→ CI 与分支保护 → git 历史（revert/hotfix/Feedback）→ 已有文档 → 用户访谈。只问代码说不出的：为什么、不要做什么、流程归属、回滚、数据敏感、存量容忍。
- R4.6 每条规则必须有 `source`（文件:行、命令、提交、文档或用户原话）；没有来源的进 `open-questions.md`，不写占位符。
- R4.7 初始化完成定义：
  - 五个核心域每域至少一条规则，或一条写明原因的「不适用」；
  - 每个从 git 历史归纳的任务类都能路由到至少一条规则；
  - 每条 P0 规则要么有 `exit_checks` 命令，要么写明人工检查点；
  - 没有占位符；
  - 抽查 10 条规则能对上来源。
- R4.8 覆盖率看板：`fstar state` 或 `doctor` 显示「五域 x/5、任务类 y/z、当前栈包」，供使用中补全。
- R4.9 增量：init 一次做到 70% 即可视为完成；归档时发现规则被违反、出现新约定或新坑，产生候选；不追求一次写全。

### R5 知识库结构（核心 + 前后端包）

- R5.1 核心条目（语言无关）：`project-facts`、`workflow`、`checks`、`testing`、`security-baseline`、`commit-and-release`、`no-go-legacy`、`open-questions`。
- R5.2 后端包条目：`api-contract`、`auth-and-data-permission`、`data-access`、`transactions`、`async-and-jobs`、`idempotency`、`config-and-secrets`、`logging-and-observability`、`external-calls`。
- R5.3 前端包条目：`routing`、`rendering-boundary`、`state-management`、`data-fetching`、`forms-and-validation`、`auth-token`、`error-and-loading-ux`、`xss-and-csp`、`accessibility`、`build-and-lint`、`e2e`。
- R5.4 通用语言规范不复制：条目正文只写项目 delta，并链接适用的 skill（`coding-conventions`、`typescript-rules`、`react-rules`、`rust-rules` 等）。
- R5.5 `trigger` 使用规则：
  - `always` 只放 1–2 条不可违反的硬规则，合计受注入预算约束；
  - 代码细节用 `path`，按 `**/*.java`、`**/*.ts`、`**/*.tsx`、`**/*.vue`、`**/*.go`、`**/*.rs`、`**/*Mapper.xml` 等触发；
  - 单条不超过 2KB；同一文件命中过多时，把最宽的条目降为 `auto`。
- R5.6 现状、存量例外、禁止写法单独成 `no-go-legacy`，不与规则混写；`open-questions` 用 `trigger: manual`，确认后删除或转为条目。

### R6 迁移与文档

- R6.1 已初始化的 0.15 项目可重跑覆盖检查：只补缺失条目，不覆盖用户修改过的条目（按指纹与 source 判断）。
- R6.2 操作手册新增「初始化覆盖」一节；命令说明由 CLI 自动生成并测试校验。
- R6.3 更新 README 与迁移说明，写明本任务是 0.15 的补充，不改变 0.15 的核心流程。

### R7 知识保鲜与滞后检查

- R7.1 条目支持可选元数据：`status`（active / needs-review / deprecated）、`verified_at`、`verified_against`（提交）、`review_after`、`anchors`（路径/命令/类/配置键）、`owner`、`supersedes`。质量门校验取值合法。
- R7.2 注入前检查锚点：路径不存在、命令不可执行、类/配置键搜不到时，不把该条作为权威规则注入，标 `needs-review`，在 doctor 中列出。
- R7.3 任务触达时复核：本次改动涉及 `paths` 的规则，由 fstar-check 核对锚点与结论；发现违反时区分「新代码 bug / 存量例外 / 规则过期」，规则过期只产生候选，不直接改写。
- R7.4 归档对账：归档出口在「候选已处理」之外，要求「本次改动涉及的规则已对账」，逐条 keep / update / deprecate；用户一次确认。
- R7.5 定期体检：`fstar doctor` 增加知识一节，列出锚点失效、规则冲突、超过 `review_after`、长期未使用、always 预算；只报告，不自动删除。
- R7.6 事件触发：CI/检查失败、事故、依赖或框架升级、文件改名移动、用户质疑规则时，把相关条目标为 `needs-review`。
- R7.7 冲突处理：同一 paths/phases 下结论相反的规则，doctor 列出；不按新旧自动裁决，由用户选择，`supersedes` 记录演进关系。
- R7.8 自动化优先：能写成命令的 P0 规则进 `exit_checks`；写不成命令的才进入人工复核。
- R7.9 不做：不按时间自动删除规则；不因存量代码违反就判规则过期；不让 AI 静默改写规则。

### R8 执行者选择（按耗时来源）

- R8.1 判断表写入 `fstar-work` 技能与 ADR-013：

| 耗时来源 / 场景 | 执行者 |
|---|---|
| 小任务：少文件、预计几分钟 | 主 agent |
| 长等待：一条 build/test/部署命令 | 主 agent + 后台命令（宿主支持时） |
| 长连续编辑/推理：多文件、多步、预计超过 10–15 分钟 | 派 `fstar-implement` |
| 可并行的独立步骤 | 派多个，按文件范围隔离 |
| 需求不稳定、中途要频繁确认 | 主 agent，或拆成小段派 |

- R8.2 长串行任务按 plan 步骤或检查点分派，不把整个任务一次派完；每段收结果、快速验证、与用户确认后再派下一段。
- R8.3 分派契约必含：目标、允许改的文件范围、完成标准、验证命令、阻塞时怎么办、回报格式、baseline。
- R8.4 进度协议：worker 每个检查点写 `doc/progress-<step>.md`，或调用 `fstar task step <id> doing`；状态行显示进行中的派发与已用时长。
- R8.5 阻塞协议：worker 遇到需要用户决定的事，写清 blocker 后结束，不猜；主 agent 问用户，带答案和新 baseline 重派。
- R8.6 单写者：worker 运行期间，主 agent 不改同一范围的文件；要改先停或等。用户临时插入的小任务放到不重叠的范围，或等当前段完成。
- R8.7 失效重派：派发时记录 baseline；用户改需求或文件变动，旧结果作废，带新 baseline 重派；旧报告不得覆盖更新的决定。
- R8.8 验收不变：worker 返回改动文件与验证结果；主 agent 派 `fstar-check` 独立检查；用户验收。worker 完成不等于任务完成。
- R8.9 不新增角色和顶层命令；`fstar task step` 可视需要增加 worker 可调的 `doing` 状态。
- R8.10 不做：不派小任务；需求不稳定时不派；不让主 agent 与 worker 同范围并写；不把 worker 完成当验收。

## 验收标准

命令均在仓库根目录执行。

- A-001 完整版 design 模板包含 R1.1 的五个维度，技能正文不超过 3KB → `node --test tests/test_bundled_resources.cjs`
- A-002 full 模式有 design.md 时，缺设计评审结论，`fstar next` 拒绝离开 plan；有 `FSTAR-DESIGN: pass` 时通过 → `PYTHONPATH=src python3 -m unittest tests.test_design_review`
- A-003 `fstar verify` 后改代码，`fstar next` 拒绝离开 work 并列出变化文件 → `PYTHONPATH=src python3 -m unittest tests.test_verify_freshness`
- A-004 验收命令或识别出的测试文件变化后，原确认失效 → `PYTHONPATH=src python3 -m unittest tests.test_confirm_invalidation`
- A-005 `fstar-work` 技能或知识规则包含 R3.1 的不可逆操作清单 → 由你判断
- A-006 `fstar confirm` 拒绝含 `待填`/`TODO`/`TBD` 的章节 → `PYTHONPATH=src python3 -m unittest tests.test_confirm_placeholder`
- A-007 accept 输出按 A-xxx 列出通过/未通过/由你判断 → `PYTHONPATH=src python3 -m unittest tests.test_accept_report`
- A-008 `init-coverage.md` 存在、定义五域与四种输出类型，且不在注入内容中 → `PYTHONPATH=src python3 -m unittest tests.test_init_coverage_reference`
- A-009 栈检测识别 Java、Node、Go、Rust、React、Vue 与 monorepo，结果写入 index → `PYTHONPATH=src python3 -m unittest tests.test_stack_detection`
- A-010 覆盖率报告按域显示已覆盖/不适用，并有任务类路由 → `PYTHONPATH=src python3 -m unittest tests.test_coverage_report`
- A-011 init 产物无占位符，每条规则有 source → `PYTHONPATH=src python3 -m unittest tests.test_init_entries_source`
- A-012 纯前端项目不因缺少后端域而被判未完成 → `PYTHONPATH=src python3 -m unittest tests.test_coverage_by_stack`
- A-013 重跑 init 只补缺失条目，不覆盖用户修改过的条目 → `PYTHONPATH=src python3 -m unittest tests.test_init_rerun`
- A-014 知识条目引用现有 skill，未复制通用语言规范正文 → 由你判断
- A-015 README、操作手册、迁移说明已更新 → 由你判断
- A-016 条目元数据字段可写入并被质量门校验；非法 status 被拒绝 → `PYTHONPATH=src python3 -m unittest tests.test_knowledge_metadata`
- A-017 锚点缺失的条目不被作为权威规则注入，doctor 中列出 → `PYTHONPATH=src python3 -m unittest tests.test_knowledge_anchor_check`
- A-018 归档出口要求对账本次涉及的规则，未对账时拒绝归档 → `PYTHONPATH=src python3 -m unittest tests.test_archive_reconcile`
- A-019 doctor 列出锚点失效、冲突、过期、未使用与预算 → `PYTHONPATH=src python3 -m unittest tests.test_doctor_knowledge`
- A-020 冲突规则由用户裁决，裁决结果写入 supersedes 并可审计 → `PYTHONPATH=src python3 -m unittest tests.test_knowledge_conflict`
- A-021 `fstar-work` 技能与 ADR-013 包含 R8.1 的判断表，并写明「按耗时来源」而非「按任务大小」→ 由你判断
- A-022 长串行步骤派发时记录 baseline 与允许路径，worker-result 写入结果摘要 → `PYTHONPATH=src python3 -m unittest tests.test_dispatch_contract`
- A-023 worker 每个检查点更新进度，状态行显示进行中派发与已用时长 → `PYTHONPATH=src python3 -m unittest tests.test_dispatch_progress`
- A-024 worker 遇阻可写 blocker 后结束，主 agent 带答案重派，不静默猜测 → `PYTHONPATH=src python3 -m unittest tests.test_dispatch_blocked`
- A-025 worker 运行期间，主 agent 写同一文件范围被拒绝或明确告警 → `PYTHONPATH=src python3 -m unittest tests.test_single_writer`
- A-026 baseline 变化后，旧 worker 结果被拒绝，不覆盖新决定 → `PYTHONPATH=src python3 -m unittest tests.test_stale_worker_result`
- A-027 worker 完成不推进验收，必须有独立 check 与用户确认 → `PYTHONPATH=src python3 -m unittest tests.test_dispatch_acceptance`

## 待定

**阻塞：** 无。

**非阻塞：**

- 技术栈包的首批范围与优先级：建议先 Java/Spring、Node、React/Next，Go/Rust/Vue 随后。
- 覆盖率阈值：R4.7 的「每域至少一条」是否足够，还是按任务类要求更多。
- 设计评审是阻塞（R1.4）还是只报告；建议 full 模式阻塞，其他模式不启用。
- `init-coverage.md` 放在操作手册还是 `references/`；建议两者都不注入，由手册引用。
- 前端 API 契约是否从 OpenAPI 生成，还是从请求封装代码推导。
- 是否在本任务内支持移动端/小程序包。
- 知识复核周期：P0 每季度、P1/P2 每半年还是一年；`owner` 是否必填。
- 锚点检查是每次注入都做还是按缓存；`needs-review` 的条目是否还允许 `path` 触发提示。
- 派发阈值：固定 10–15 分钟，还是按项目配置；建议先固定，实测后调。
- `fstar task step doing` 是否允许 worker 调用，还是只允许写进度文件。
- fix 模式的长回归测试是否派发，还是主 agent + 后台命令。
- 宿主不支持停止子 agent 时，如何降级（等待完成 / 只读检查 / 重派）。

## 执行记录

（执行中追加，不参与确认。）
