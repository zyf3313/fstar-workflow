# fstar 0.15 技术方案

> 依据 `prd.md`（需求 R1–R10、验收标准 A-001–A-042）。本文写“要做成什么样、为什么这样做”；实施顺序见 `plan.md`。括号中的 C-xxx 指 `clarify.md` 中的结论。

## 1. 背景与目的

### 1.1 0.14 的问题

| 问题 | 事实 | 来源 |
|---|---|---|
| 规则读不到 | 会话开始注入 42.2KB；宿主每段上限 10,000 字符，超出只给前 2,000 字符预览 | 本会话 SessionStart 输出；Claude Code hooks 文档 |
| 看不到 fstar 在工作 | 状态行写在 stderr；hook 退出码为 0 时宿主不显示 stderr | `src/fstar/agents/__main__.py:73-80`；hooks 文档 |
| 流程靠 AI 自觉 | 澄清收敛、计划先于执行等写在 21KB 的 routing.md 里；内核只检查 start 的确认、进入验收需新鲜最终检查、accept 只能用户做 | `routing.md`；`src/fstar/core/tasks.py:879-911` |
| 讨论和计划被跳过 | planning-review 扩展包默认关闭；没有任务时只要求一句话说明工作类型 | `capabilities.md`；`prompt-states.md` |
| 沉淀质量低 | 后台 learn 自动识别意图并写入；本仓库 18 篇规范中 13 篇是未填写的模板 | `.fstar/specs/` |
| 子 agent 打满内存 | 用户本机发生；宿主默认允许子 agent 再派 3 层、同时至少 20 个 | 用户反馈；Claude Code subagents 文档 |
| AI 翻源码了解能力 | 30 个顶层命令没有面向 AI 的说明 | `fstar --help` |

### 1.2 改完是什么样

阶段由脚本推进和检查，AI 只写内容、和用户对话。规则、文件、角色、命令都只留必要的部分。用户只在对话里看要点、做确认，状态行随时显示 fstar 在哪个阶段、还差什么。

## 2. 目标、非目标、反目标

### 2.1 目标

- G1 阶段推进与出口检查由内核执行，AI 不按顺序走时被拒绝。（C-003、C-039）
- G2 注入按状态拼装，任何情况下都不超过宿主上限；用户能看到加载了什么、用了什么。（C-042、C-106、C-144）
- G3 任务文件只剩 task.json、prd.md，按需 design.md、plan.md。（C-028、C-137）
- G4 验收由命令的退出码判断。（C-020）
- G5 hook、agent、skill、插件都是附属能力，用户能用同样的方式扩展。（C-062、C-162）
- G6 知识库只写用户确认过的内容。（C-093、C-100）
- G7 0.14 的项目数据和用户安装能迁移，也能退回。（C-140、C-141、C-156）

### 2.2 非目标（这次不做）

- 外层编排脚本逐阶段调用 AI；新增宿主；更换技术栈；图形界面。（C-004）
- 本地会话对应远程项目。（C-080）
- 1.0.0 版本号。（C-159）
- 五张插件卡的具体内容，核心完成后逐个对齐。（C-167）

### 2.3 反目标（绝不能变成这样）

- 小改动变重：quick 模式不建任务、不写文件。（C-012）
- 替用户做决定：确认只能来自用户在对话里的原话。（C-048）
- 动用户的东西：不改受管块之外的内容；不读写宿主记忆；不删用户改过的文件。（C-073、C-141、C-169）
- 干扰没用 fstar 的项目：未初始化的项目一律放行。（C-146）
- 注入再次超出宿主上限。
- 引入第三方运行时依赖。

## 3. 约束

| 约束 | 内容 |
|---|---|
| 运行时 | 内核只用 Python 3.9+ 标准库；Node 18+ 启动器（`bin/fstar.cjs`、`bin/fstar-hook.cjs`） |
| 配置解析 | 现有解析器只支持“键: 标量”与一层嵌套；列表写成逗号分隔的字符串 |
| 宿主上限 | hook 的 additionalContext、systemMessage、stdout 每个字符串 10,000 字符，不可调 |
| hook 超时 | 现有注册：session-context 30 秒、prompt-context 15 秒；hook 必须在超时内返回 |
| 宿主 | Claude Code 提供全部能力；Codex 按实测 T-006 降级 |
| 存放模式 | project-shared、project-local、user-directory 三种保持不变（C-075） |
| 旧数据 | schema 1 的已归档任务只读，不修改（C-140） |
| 打包 | `package.json` 的 files 列表决定发布内容；`resources/package-assets.json` 记录每个交付文件的 sha256，由 `scripts/build-package.cjs` 生成，测试校验 |
| 平台 | macOS 与 Linux；Windows 维持现状，不新增保证 |

## 4. 总体架构

### 4.1 组成

```
┌──────────────────── 宿主（Claude Code / Codex） ───────────────────┐
│ 会话开始     每条消息     工具调用前     子 agent 结束     一轮结束 │
└────┬────────────┬────────────┬──────────────┬───────────────┬───────┘
     ▼            ▼            ▼              ▼               ▼
session-context prompt-context pre-tool   worker-result    turn-end    ← fstar hook <名称>
     └────────────┴────────────┴──────┬───────┴───────────────┘
                                      │ 读状态、拼注入、判断放行
AI ── fstar <命令> ──► cli ───────────┤
                                      ▼
┌──────────────────────────────── core ────────────────────────────────┐
│ phases  modes  confirm  tasks  plan_table  repos  verify               │
│ knowledge  inbox  vault  bug  project  store  models  config           │
└───────────────┬───────────────────────────────────┬───────────────────┘
                ▼                                   ▼
   项目数据根 <数据根>/                    用户级 ~/.fstar/
   tasks/  knowledge/  plugins/           knowledge/ inbox/ plugins/ manual/ index.md
   config.yaml                           runtime/（本机运行状态，不属于用户库）

plugins（PLUGIN.md 加载与检测）  install（安装、更新、迁移）  integrations（宿主适配）
```

依赖与写入规则：

- core 不依赖 agents、install、plugins、integrations。
- 所有状态写入都经过 core，并持有项目锁（沿用 store 现有的锁）。
- hook 只在三处写入：worker-result 写 task.json 的 agents、任务项进度与 review；pre-tool 写运行时目录的使用统计与派发记录；session-context 与 prompt-context 写运行时目录的注入记录。其余一律只读。
- 阶段只能由 `fstar next`、`fstar return`、`fstar accept`、`fstar archive`、`fstar drop` 改变，hook 不改阶段。

### 4.2 一次 full 任务的完整流程

```
用户提出需求
 │ session-context：未选模式 → 注入“先选模式”
 ▼
AI：fstar mode full → fstar task create（检查当前分支是否已有顶层任务）
 │ phase = clarify；pre-tool 拒绝改产品代码、拒绝派发实施
 ▼
澄清讨论（fstar agenda 维护议程）→ 写 prd.md
 │ AI 在对话中列出需求与验收标准 → 用户确认
 │ fstar confirm prd.需求 / prd.验收标准（记原话与章节指纹）
 ▼
fstar next：确认有效、指纹一致、待定中无阻塞 → phase = plan
 ▼
写 design.md、plan.md → 用户确认 → fstar confirm design / plan
 ▼
fstar next：覆盖、编号、依赖检查；按 plan.md 建子任务 → phase = work
 ▼
实施：主 agent 直接写；可并行的步骤派 fstar-implement
 │ pre-tool：派发前查内存、登记文件范围；worker-result 记录结果
 │ fstar verify：跑验收命令；turn-end 显示“验收 x/y”
 ▼
fstar-check 独立审查 → 再次 fstar verify
 │ AI 列出提交计划 → 用户确认 → 提交
 ▼
fstar next：验收全过、审查结论、git status、提交计划确认 → phase = accept
 ▼
用户验收；发现缺陷 → fstar task create --fix（修复子任务）
 │ 用户确认 → fstar accept（检查子任务、重跑验收与回归测试）
 ▼
phase = archive：fstar-archive 提炼候选 → 用户一次确认 → fstar note apply
 ▼
fstar archive：移入归档目录，任务只读
```

quick 模式只走 clarify → work → accept，状态写在 mode.json，不建目录、不写文件；fix 模式没有 plan 阶段。

## 5. 组件设计

每个组件写职责、对外接口和关键规则。文件级的改动清单见 `plan.md` 的“架构变更”。

### 5.1 models：任务数据

- 职责：task.json v2 的定义、读写与校验；schema 1 旧任务的只读视图。
- 接口：`load_task(path)`、`save_task(path, task)`、`legacy_view(path)`（只返回 name、title、branch、createdAt、archivedAt）。
- 规则：出现未知字段或类型错误时报错，不静默补默认值。

### 5.2 store：存放与路径

- 职责：三种存放模式下的数据根解析、worktree 共享、项目锁、会话指针、运行时路径。
- 新增接口：`runtime_dir(project)`、`mode_state_path(project)`、`repo_registry_path()`、`usage_path(project)`、`plugin_cache_path()`、`hook_log_path(project)`、`section_fingerprint(path, heading)`。
- 保留：`find_project_root`、`rebind`、worktree 共享数据根。

### 5.3 config

- 只保留三项：`language`、`verify_timeout`（秒）、`exit_checks`（每个阶段一条命令）。
- 读取顺序：项目 `config.yaml` → 用户 `~/.fstar/config.yaml` → 内置默认。

### 5.4 phases：阶段引擎

- 契约是一张常量表，每个阶段写明：允许写入的范围、需要的确认项、出口检查函数列表。
- `next(target)`：依次执行该阶段的出口检查与项目级出口检查，收集全部未通过项一次返回；全部通过才改阶段并记事件。
- `return_to(target, phase, reason, quote)`：目标阶段必须更早；从目标阶段起的确认全部标为过期。
- 模式决定经过哪些阶段：next 跳到模式中的下一个阶段。
- 阶段序列：full 为 clarify → plan → work → accept → archive；fix 顶层任务为 clarify → work → accept → archive；修复子任务为 clarify → work → accept，accept 通过即完成，随父任务一起归档；能单独验收的子任务与 full 相同但没有 archive，随父任务归档。（C-012、C-132、C-138）
- 各阶段出口检查（在 prd.md R1 的基础上明确）：
  - clarify：full 需 `prd.需求` 与 `prd.验收标准` 有效；fix 需 `prd.诊断` 与 `prd.验收标准` 有效；待定中无阻塞；任务目录外没有改动。
  - plan：`plan` 有效，写了 design.md 时 `design` 也须有效；规划检查通过；任务目录外没有改动。
  - work：verify 全部通过且其后没有新改动；full 需有审查结论；fix 需有失败基线；`commit-plan` 有效（提交计划列出全部未提交改动，不属于本任务的由用户标为保留），确认后除标为保留的文件外工作区已无未提交改动。
  - accept：用户 `accept` 确认；子任务全部完成或丢弃；重跑本任务与全部修复子任务的验收命令，全部通过。
  - archive：候选已处理或明确跳过。

### 5.5 modes：模式

- 模式表：每种模式的阶段序列、是否建任务、验证方式。
- 不建任务的模式把状态写在 mode.json。quick 的验收条件写在 mode.json 的 criteria 中，`fstar confirm goal` 时计算指纹。quick 的 accept 通过、discuss 结束或执行 `fstar mode --clear` 时删除 mode.json，回到未选模式，pre-tool 恢复“未选模式拒绝写入”。
- `upgrade(to, quote)`：只允许 discuss → quick → fix → full 方向；建任务后不能降级。升级到建任务的模式时，把 mode.json 里的议程和确认转入新任务。

### 5.6 confirm：确认

- `confirm(target, item, quote)`：记录 item、原话、时间、指纹。item 对应文件章节时计算章节指纹；对应验收标准时，指纹包含命令文本与能识别出的测试文件。
- `is_valid(target, item)`：比较当前指纹，不一致即失效。
- 确认项：`prd.需求`（full）、`prd.诊断`（fix，指纹覆盖问题、复现、根因、修复思路四节）、`prd.验收标准`、`design`、`plan`、`goal`（quick 的目标与验收条件）、`commit-plan`、`accept`、`return`、`mode-upgrade`、`knowledge-batch`、`plugin-script`。

### 5.7 tasks：任务

- 建任务：检查当前分支。已有进行中的顶层任务时返回“建议作为其子任务”，AI 问过用户后带 `--parent` 或 `--top` 重新执行；main、master 上不归并。（C-124）
- 子任务：只有 `subtasks/<名字>/` 一层。能单独验收的子任务由 `next`（plan → work）按 plan.md 建；修复子任务只在 accept 阶段用 `task create --fix` 建。（C-139）
- drop 与 revive；archive 时子任务一起移动。
- 汇总：子任务进度、修复进度、任务项进度，供状态行使用。
- 会话占用：记录哪个会话正在使用该任务；第二个会话进入时返回提示，不阻止。（C-153）

### 5.8 plan_table：规划解析

- 解析 plan.md 中每一步的固定格式注释（格式见 6.5）。
- 检查：每条验收标准至少被一步覆盖；引用的编号都在 prd.md 中；依赖无环；子任务名称合法。
- 任务项进度存在 task.json 的 `plan.items`。主 agent 做的步骤用 `fstar task step` 标记，并行步骤由 worker-result 标记。

### 5.9 repos：多仓库

- 读取 task.json 的 `repos`。
- 用户级登记表 `~/.fstar/runtime/repos.json`：仓库绝对路径 → 项目编号与任务编号。任务建立或 repos 变化时更新，任务归档时移除。
- `repo_for_path(cwd)`：在子仓库开会话时反查主任务。

### 5.10 verify：验收执行器

- 有任务时解析 prd.md 的“验收标准”一节，quick 时读 mode.json 的 criteria；逐条用 `/bin/sh -c` 在对应仓库根目录执行，按顺序，不并行。
- 超时按失败；记录退出码、耗时、输出末尾 2,000 字符。
- “由你判断”的条目不执行，列入 manual。
- 先红后绿：fix 任务进入 work 时先执行一次回归测试，必须失败，结果记为基线；之后的 verify 必须通过。（ADR-019）

### 5.11 knowledge：知识库

- 解析条目开头配置：trigger、description、paths、phases、agents、source。
- `load(phase, agent, touched_paths)`：always 返回全文；auto 返回描述与路径；path 按匹配返回全文；manual 不返回。同名条目项目级覆盖用户级，结果中标明来源级别。
- 质量门：字段合法、有来源、不重复、always 合计不超过注入预算；auto 条目超过宿主 Read 工具单次默认读取量（2,000 行）时提示拆分。
- 生成 index.md（名字 → 路径），供 `[[双链]]` 解析。
- 写入：只能经过 `fstar note apply`，先过质量门，再原子写入。保留现有知识写入的锁与中断恢复机制，其余代码重写。

### 5.12 inbox：候选

- `fstar note add` 追加一行到 `~/.fstar/inbox/<项目>.md`；带 `--all` 时写入 `_all.md`。
- `list`、`remove`；归档时由 fstar-archive 读取。

### 5.13 vault：用户库迁移

- export：用标准库 zipfile 打包 knowledge/、inbox/、plugins/、index.md，不含 runtime/。
- import：先解到临时目录，逐个文件比对，冲突逐条列出，用户决定后才写入。
- sync：用户库是 git 仓库时执行 pull 与 push。首次同步列出将同步的文件并要求确认；默认 `.gitignore` 排除 inbox/。能用 gh 时检查仓库是否私有，不是私有就拒绝；不能检查时提示风险。

### 5.14 bug：问题报告

- 收集：fstar 版本、doctor 结果、当前模式与阶段、最近 20 条 hook 日志。
- 脱敏：home 路径与用户名替换为 `~`；主机名、IP、邮箱、疑似密钥（`token=`、`key=` 之后的值，以及 20 位以上的十六进制或 base64 串）替换为占位符。
- 提交：gh 可用时先展示全文，用户确认后 `gh issue create`；否则写入 `~/.fstar/inbox/bugs/` 并输出预填链接，链接过长时只预填标题。

### 5.15 project：初始化

- `fstar init` 只建骨架：数据根、config.yaml、空的 knowledge/、index.md 标题。不写任何知识内容，不覆盖已有文件。
- 宿主记忆选项：用户同意后才在 `.claude/settings.local.json` 写入 `autoMemoryEnabled: false`，其他键不动。
- 初始化后的知识提案由 AI 在同一对话中完成，步骤写在操作手册的“初始化”一节，提案经 `fstar note apply` 写入。（C-173）

### 5.16 hooks：宿主接入

- 统一入口 `fstar hook <名称>`：从 stdin 读宿主的 JSON，向 stdout 输出宿主要求的 JSON。
- 任何异常都以退出码 0 结束，在 systemMessage 中报告降级，并写入 hook 日志。宿主不会因为 fstar 出错而无法使用。
- 未初始化的项目：全部放行，不注入；在 git 仓库中最多提示一次是否初始化，提示记录在运行时目录。

各 hook 的职责：

| hook | 职责 |
|---|---|
| session-context | 拼装完整状态块；输出 Loaded；刷新插件检测缓存 |
| prompt-context | 每轮一行；阶段与上次注入不同时改为完整状态块 |
| pre-tool | 见 5.17 |
| worker-result | 记录子 agent 结果摘要；并行步骤完成时标记任务项；agent_type 为 fstar-check 时，按其最后一条消息中的结论行写入 review。主 agent 没有写 review 的命令，所以审查结论只能来自审查子 agent |
| turn-end | 状态有变化时输出状态行；本轮用到能力时输出 Used；不阻止回合结束 |

### 5.17 pre-tool：工具调用前

按工具名分派：

| 工具 | 处理 |
|---|---|
| Edit、Write、MultiEdit、NotebookEdit | 未选模式时拒绝；clarify 与 plan 阶段只允许写当前任务目录；work 阶段的并行子 agent 只允许写它所在步骤的文件范围 |
| Task、Agent | clarify 与 plan 阶段拒绝派发 fstar-implement；检查可用内存；登记派发记录；在派发说明前加上角色卡路径和该 agent 适用的规则 |
| Skill、Read | 只记录使用统计，不拦截 |
| 其他 | 放行 |

- 内存阈值：总内存的 15%，最低 2GB。macOS 用 `vm_stat` 与 `sysctl hw.memsize`，Linux 读 `/proc/meminfo`。（C-041）
- 改写派发说明参照 Trellis 的 inject-subagent-context（PreToolUse 改写派发 prompt）。能否识别“这次调用来自哪个子 agent”取决于 T-008。

### 5.18 注入拼装

- 段落按优先级装入：状态块（必需）→ always 条目全文 → 当前阶段的插件提示 → auto 条目描述 → 知识索引 → 手册指针。
- 单次注入的预算为 8,000 字符，比宿主上限 10,000 少 2,000，留作余量。装不下的段降级为“路径 + 描述”；仍装不下时只保留标题，并在状态行提示哪些被降级。
- “下一步”由当前阶段和未通过的出口检查算出，不由 AI 写。
- 测试用最坏情况样本（规则最多、子任务最多、插件最多）断言不超预算。

### 5.19 插件

- 解析 PLUGIN.md：开头配置加按阶段分节的正文。
- 检测：`cli` 以只读子进程运行，带 5 秒超时；`mcp`、`skill` 的检测方式由 T-009 决定。任意一种检测到即视为已安装。
- 检测结果缓存在 `~/.fstar/runtime/plugins.json`，会话开始时刷新，其他 hook 只读缓存。
- 插件脚本：独立进程运行；首次运行前列出脚本请用户确认，记录指纹；指纹变化后需重新确认；超时即降级。

### 5.20 技能与角色卡

| 技能 | 主要内容 |
|---|---|
| fstar-clarify | 澄清体验规则六条；prd.md 写法；验收标准“一句结果 + 一条命令”的写法；fix 模式的复现与根因写法 |
| fstar-plan | design.md 与 plan.md 的写法；规划注释格式；什么时候拆子任务 |
| fstar-work | 实施、并行派发、verify、最终审查、提交计划；fix 的先红后绿；卡住时怎么处理 |
| fstar-archive | 提炼候选、能力提议、提案格式、知识条目字段说明 |
| fstar-create | 引导制作规则、skill、agent、插件；字段说明；写准 description |
| fstar-bug | 问清三件事、调用 `fstar bug`、提交方式 |

- 每个技能不超过 3KB（A-017）；超出的细节放进操作手册，技能里只给路径。
- 角色卡三张：fstar-research（读工具与网页工具，只写任务目录）、fstar-check（读工具与执行验收命令，只修机械问题；最后一条消息必须以 `FSTAR-REVIEW: pass` 或 `FSTAR-REVIEW: issues` 结尾）、fstar-implement（读写工具，限定在文件范围内）。

### 5.21 操作手册

- 位置 `~/.fstar/manual/`：`index.md`（目录）、`commands.md`、`phases.md`、`modes.md`、`tasks.md`、`knowledge.md`、`plugins.md`、`init.md`。
- `commands.md` 由 argparse 定义自动生成；测试断言它与实际命令一致（A-020）。

### 5.22 install：安装与更新

- 注册 5 个 hook；写入受管块；生成操作手册；经用户确认写入子 agent 嵌套开关。
- 保留现有事务日志与所有权指纹：删除旧角色、旧技能时，用 0.14 安装清单中的 sha256 判断用户是否改过。
- 0.14 交给 Magpie 库的旧技能，只在从 0.14 升级时清理一次；Magpie 未安装就跳过。
- 删除 Magpie 接入代码与插件能力分类；`resource-*` 四个命令并入 install、update、doctor。

### 5.23 integrations：宿主适配

- 注册数据改为 5 个 hook。
- Codex 缺少的能力按 T-006 的结果逐项降级，降级情况由 doctor 报告。

## 6. 数据模型

### 6.1 task.json v2

| 字段 | 类型 | 必有 | 含义 |
|---|---|---|---|
| id | 字符串（uuid） | 是 | 任务编号 |
| name | 字符串 | 是 | 目录名，小写字母、数字、短横线 |
| title | 字符串 | 是 | 标题 |
| mode | fix 或 full | 是 | 模式（quick 与 discuss 不建任务） |
| phase | clarify、plan、work、accept、archive | 是 | 当前阶段 |
| category | 字符串或 null | 是 | 类别标签，用于统计同类任务（C-095） |
| createdAt、completedAt、archivedAt | ISO 时间或 null | 是 | 时间 |
| git | 对象 | 顶层任务必有 | branch、base、worktree、commit；子任务没有，继承父任务 |
| repos | 数组 | 多仓库时 | 每项 name、path、branch |
| origin | 对象 | 后续任务时 | task_id、archive_path、reason |
| confirmations | 数组 | 是 | 每项 item、quote、at、fingerprint、stale（布尔） |
| verify | 对象 | 跑过验收后 | at、results（每项 id、repo、command、exit、ms、tail）、manual（编号列表）、baseline（fix 的先红结果） |
| review | 对象 | full 审查后 | at、verdict（pass 或 issues）、summary |
| agents | 数组 | 是 | 每项 role、at、step、summary、status |
| events | 数组 | 是 | 每项 type、at，以及 from、to、item、reason 中适用的字段 |
| dropped | 对象或 null | 是 | at、reason |
| plan | 对象 | 有 plan.md 时 | items：步骤编号 → todo、doing、done |
| agenda | 对象 | 用议程时 | items（每项 id、title、status）、current |

- 共 20 个字段。prd.md 列出的 18 个之外，补了 plan（C-133 要求任务项进度记在 task.json）和 agenda（C-157）。
- events 的 type：created、mode、phase、confirm、return、accept、drop、revive、archive。验收命令结果只记在 verify 字段，不另记事件。
- 数据模式版本记在数据根的 `.schema-version`，不写进每个 task.json。

### 6.2 mode.json

```json
{"mode": "quick", "phase": "work", "goal": "…", "agenda": null,
 "criteria": [{"id": "Q-1", "result": "…", "command": "…"}],
 "confirmations": [{"item": "goal", "quote": "可以", "at": "…", "fingerprint": "…"}],
 "verify": null, "updatedAt": "…", "session": "…"}
```

存于 `~/.fstar/runtime/projects/<编号>/mode.json`，不绑定会话编号；session 只用于提示多会话同时使用。

### 6.3 config.yaml

```yaml
schema_version: 1
project:
  id: "…"
language: zh-CN
verify_timeout: 600
exit_checks:
  work: "mvn -q checkstyle:check"
```

每个阶段只有一条命令，需要多条时用 `&&` 连接。

### 6.4 prd.md

- full 任务与能单独验收的子任务：二级标题固定为目标、范围、需求、验收标准、待定、执行记录。
- fix 任务与修复子任务：二级标题固定为问题、复现、根因、修复思路、验收标准、待定、执行记录；验收标准一节写回归测试命令，格式与 full 相同。（C-132）
- 验收标准每条一行：`- A-001 结果 → `命令``；多仓库写 `→ api: `命令``；不能写成命令的写 `→ 由你判断`。
- “待定”一节的 `**阻塞：**` 后为“无”时，才算没有阻塞问题。
- 执行记录可随时追加，不参与确认。

### 6.5 plan.md 规划注释

每一步标题前一行：

```
<!-- fstar:step id=S04 kind=item parallel=yes covers=A-001,A-002 files=src/fstar/core/phases.py,tests/test_phase_gates.py depends=S03 -->
```

| 键 | 取值 |
|---|---|
| id | S 加两位数字，在 plan.md 内唯一 |
| kind | item（任务项）或 subtask（能单独验收的子任务） |
| parallel | yes 或 no |
| covers | 验收标准编号，逗号分隔；没有时写 `-` |
| files | 文件或通配，逗号分隔；没有时写 `-` |
| depends | 步骤编号，逗号分隔；没有时写 `-` |

值里不能有空格。注释之外的正文是给人和 AI 读的说明，脚本不解析。

### 6.6 知识条目

```markdown
---
trigger: path
description: 改 Java 文件时遵守的编码约束
paths: "**/*.java"
phases: work
agents: fstar-implement,fstar-check
source: "你的原话……"
---
正文
```

| 字段 | 必填 | 说明 |
|---|---|---|
| trigger | 是 | always、auto、path、manual |
| description | auto 必填 | 写清什么情况下用 |
| paths | path 必填 | 逗号分隔的通配 |
| phases、agents | 否 | 逗号分隔；不写表示不限 |
| source | 是 | 用户原话或任务记录 |

- 文件名即条目名；子目录只用于分类，不影响条目名。

### 6.7 PLUGIN.md

```markdown
---
name: codegraph
description: 代码知识图谱，查代码结构和改动影响
cli: codegraph --version
mcp: codegraph
phases: clarify,plan
install: https://…
---

## clarify
……

## plan
……
```

### 6.8 候选

`~/.fstar/inbox/<项目>.md` 每行一条：

```
- 2026-12-03 · 任务 refund · 原话："以后都先跑 lint" · 场景：讨论提交流程
```

### 6.9 运行时目录

```
~/.fstar/runtime/
├── repos.json            多仓库登记表
├── plugins.json          插件检测缓存
└── projects/<编号>/
    ├── mode.json         不建任务的模式状态
    ├── sessions/         会话指针（沿用）
    ├── usage.json        能力使用次数
    ├── dispatch.json     进行中的派发与文件范围
    ├── inject.json       上次注入的阶段，用于判断是否注入完整块
    ├── hook.log          hook 错误日志，保留最近 200 条
    └── knowledge/  operations/  staging/   （沿用：写入锁与中间状态）
```

### 6.10 章节指纹

- 取二级标题行到下一个二级标题之间的文本，去掉每行行尾空白后计算 sha256。
- 验收标准的指纹另外包含：每条命令文本；从命令中识别出的测试文件的内容。可识别的形式：`python3 -m unittest tests.x` 对应 `tests/x.py`；`node --test <路径>`。识别不了的测试文件改动，由 full 模式最后的审查兜底。

## 7. 接口契约

### 7.1 通用约定

- 默认输出简短文字，给 AI 读；`--json` 输出机器可读结果。
- 退出码：0 成功；2 参数错误；3 被规则拒绝；1 意外错误。
- 错误的 JSON 格式沿用现有：`{"error": {"code": "…", "message": "…", "details": {…}}}`；被规则拒绝时 details 列出全部未通过项。
- 改状态的命令要声明执行者（沿用 `--actor`）。需要用户确认的命令必须带 `--quote "<用户原话>"`。

### 7.2 命令

| 命令 | 主要参数 | 成功时 | 拒绝的情况 |
|---|---|---|---|
| `mode` | `<discuss|quick|fix|full> [--goal 文本] [--criterion "结果 => 命令"]… [--quote]`、`--clear` | 记录模式；quick 同时记录目标与验收条件；升级时转入已有议程与确认；`--clear` 回到未选模式 | 降级；升级时没有原话 |
| `confirm` | `<项> --quote` | 记录确认与指纹 | 项不存在；对应章节为空 |
| `next` | `[--task]` | 进入下一阶段 | 返回全部未通过项 |
| `return` | `<阶段> --reason --quote` | 退回并标记过期确认；处于 archive 阶段、尚未移入归档目录的任务也可用它重新打开 | 目标阶段不更早；缺原因或原话；任务已移入归档目录（只读，另建任务以 origin 关联） |
| `verify` | `[--only 编号] [--baseline]` | 输出各条结果；全部通过时退出码 0，否则 3 | 不在 work 或 accept 阶段 |
| `accept` | `--quote` | 进入 archive | 子任务未完成；验收或回归未全过 |
| `task` | `create [--parent 名|--top] [--fix]`、`list`、`show`、`locate`、`step <编号> <状态>`、`rebind-branch <分支>` | 各子命令结果 | 建任务时未处理分支归并建议；修复子任务不在 accept 阶段 |
| `state` | `[--json]` | 模式、阶段、摘要、下一步 | — |
| `drop` | `--reason --quote`、`--revive` | 冻结或恢复 | — |
| `archive` | — | 移入归档目录 | 候选未处理且未明确跳过 |
| `note` | `add "<原话>" [--all]`、`list`、`remove <行>`、`apply <提案文件> --quote` | 写候选；apply 经质量门写入知识库 | apply 时未通过质量门的条目逐条列出 |
| `export` | `<文件>` | 生成压缩包 | — |
| `import` | `<压缩包或仓库地址>` | 写入或列出冲突 | 有冲突未决定 |
| `sync` | `[--yes]` | 同步 | 仓库不是私有；首次未确认 |
| `agenda` | `set <议题…>`、`next`、`show` | 更新议程 | — |
| `bug` | `[--submit]` | 生成报告与链接；gh 可用且确认后提交 | — |
| `init` | `[路径] [--storage] [--host-memory off]` | 建骨架 | 已初始化时只补缺失项 |
| `install`、`update`、`uninstall` | `[--dry-run]` | 安装、更新、卸载 | 预览后未确认 |
| `doctor` | — | 健康报告（含降级情况） | — |
| `migrate` | `--to-schema 2 [--dry-run]`、`--rollback <编号>` | 迁移或回滚 | 有未完成的写入 |
| `rebind` | `<新路径>` | 重新绑定项目位置 | — |
| `hook` | `<名称>` | 供宿主调用 | — |

- 共 24 个顶层命令（C-147）。知识写入放在 `note apply` 下，没有新增顶层命令（见第 15 节）。

### 7.3 hook 输入与输出

| hook | 读取的输入字段 | 输出 |
|---|---|---|
| session-context | session_id、cwd、source | `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "<fstar-state …>…"}, "systemMessage": "⏺ fstar · …"}` |
| prompt-context | session_id、cwd | `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "…"}}` |
| pre-tool | session_id、cwd、tool_name、tool_input | 放行：不输出，或 Task/Agent 时 `permissionDecision: "allow"` 加改写后的输入；拒绝：`permissionDecision: "deny"` 与 `permissionDecisionReason` |
| worker-result | session_id、cwd、agent_type、last_assistant_message | 不输出 |
| turn-end | session_id、cwd、stop_hook_active | 有变化时 `{"systemMessage": "⏺ fstar · …"}`；从不返回 decision |

状态块格式：

```
<fstar-state mode="full" phase="work" task="refund">
status: 验收 4/5 通过
allowed: 改代码、派发实施、跑验证
exit: 全部验收命令通过 + 审查结论，之后列提交计划等你确认
next: 重跑 A-005 对应的测试
</fstar-state>
```

## 8. 关键决策

每条写背景、决定、考虑过的替代方案和取舍。

**ADR-001 阶段由脚本推进**
- 背景：0.14 的流程规则写在提示词里，注入被截断后 AI 读不到，就会跳步。
- 决定：阶段只能通过命令切换，命令先执行出口检查；hook 拦截越阶段的改动。
- 替代方案：继续写提示词（Trellis 的做法，它的契约文档承认漏写的必做步骤会被跳过）；外层脚本用 `claude -p` 逐阶段调用 AI（失去对话中途的交互）。
- 取舍：脚本判断不了内容质量，也分辨不了编造的原话，这两点靠用户确认和独立审查兜底。（C-003、C-004、C-048）

**ADR-002 五个阶段，计划单列，检查不是阶段**
- 背景：探讨和计划混在一起时，脚本分不清“还在讨论”和“该出计划了”。
- 决定：clarify、plan、work、accept、archive；检查放在 work 内部。
- 替代方案：四个阶段（探讨里含计划）；检查单列一个阶段（实施和检查来回多轮，频繁切换）。（C-007、C-009）

**ADR-003 四种模式，模式与权限分开**
- 背景：其他工具的“模式”多数是改文件的权限开关，在 fstar 里这由阶段决定。
- 决定：discuss、quick、fix、full，只决定走哪些阶段与产出；改文件的权限由阶段决定。
- 替代方案：深度、调研、调试各设模式（深度改为 full 按需写 design；调研是 research 角色；调试并入 fix）。（C-012）

**ADR-004 验收是命令加退出码**
- 背景：0.14 的证据登记、新鲜度、条目快照和每轮检查报告很重，验收依据又是 AI 自己写的。
- 决定：每条验收标准写一句结果加一条命令，由脚本执行；不能写成命令的由用户判断。
- 替代方案：保留证据体系；参照 Trellis 由 AI 判断勾选清单。
- 取舍：AI 可能写出永远通过的测试，所以命令在澄清结束时就由用户确认，改动即失效，最后的独立审查专门检查测试是否被削弱。（C-020、C-021）

**ADR-005 确认按章节记指纹**
- 背景：文件归 AI 写，用户只看对话；需要防止对话里给的和文件里写的不一致，或者事后被改。
- 决定：确认时记录章节指纹，章节改动即失效；执行记录一节不参与。
- 替代方案：整文件指纹（追加执行记录也会让确认失效）；不记指纹（无法发现事后改动）。（C-018、C-032）

**ADR-006 一个分支一个顶层任务，不新增“需求”实体**
- 决定：顶层任务就是需求；同一分支上的工作归到它下面；main、master 不归并。
- 替代方案：新增“需求”一层（多一层概念、文件和状态）。（C-122）

**ADR-007 计划项不建目录，子任务只有两种**
- 背景：spec-kit 与 Superpowers 都把任务写在计划文件里；Trellis 只在交付物能单独验收时才建子任务。
- 决定：计划项是 plan.md 中的一步；只有能单独验收的交付物和修复子任务建目录。
- 替代方案：每个计划项都建子任务（每项一份 task.json、要分别确认验收）。（C-133、C-134）

**ADR-008 父子关系只看目录**
- 背景：0.14 父任务的 children 字段要和 subtasks/ 目录保持一致，本次会话就因此手改过 task.json。
- 决定：删除 children，不加 parent，只认目录，只有一层。（C-127）

**ADR-009 一个任务管多个仓库**
- 背景：0.14 的跨项目是主任务加每个仓库一个子任务，修改和调试时出现断层。
- 决定：主项目一个任务，声明 repos；用户级登记表让子仓库会话反查主任务。
- 取舍：子仓库里没有自己的任务记录；子仓库由别人维护且需要自己的记录时不适用。（C-112、C-115）

**ADR-010 删除租约，并行靠文件范围**
- 决定：并行步骤各自声明文件范围，越界由 pre-tool 拒绝；同一任务被两个会话使用时只提示。
- 替代方案：保留租约（174 处代码引用，维护成本高）。
- 取舍：文件范围拦截依赖 T-008；不成立时并行改为串行。（C-110、C-153）

**ADR-011 五个 hook，Stop 只显示不拦截**
- 决定：session-context、prompt-context、pre-tool、worker-result、turn-end；删除 doc-change。
- 替代方案：Stop 按关键词拦截“说完成却没验收”（误判多）；保留 doc-change（每次写文件都运行）。
- 取舍：进入 accept 时由命令重跑验收，所以不需要 Stop 拦截。（C-035、C-043）

**ADR-012 注入按状态拼装**
- 背景：0.14 整段注入 routing.md 等静态文档。
- 决定：只装当前状态要用的内容，单次 8,000 字符预算，超出降级为“路径 + 描述”。
- 替代方案：静态文档压缩后整段注入（内容仍和当前阶段无关）。（C-042、C-144）

**ADR-013 三个角色、六个技能，按耗时决定是否放后台**
- 背景：0.14 的六个角色是为了让主对话不被打断，但写文档、建任务只要几秒。
- 决定：只有调研、并行实施、最终审查放后台；其余由主 agent 直接做。
- 取舍：要同步修改用户本机“主 agent 永不写产品代码”的规则。（C-054、C-055、C-056）

**ADR-014 一个知识库，trigger 区分规则**
- 决定：规则与知识合并，always 即规则；用户级与项目级分两处、格式相同，同名项目级覆盖；宿主记忆不管。
- 替代方案：规则、知识、记忆三类（用户难区分）；关闭宿主记忆（类似工作流都不关，关后随口的偏好无人记）。（C-170、C-171、C-172）

**ADR-015 两步沉淀**
- 背景：0.14 后台自动识别意图并写入，质量低、层级判断不稳。
- 决定：对话中只记候选，归档时统一提炼，用户一次确认；层级按固定规则判断。
- 替代方案：继续后台自动写入；每条候选当场确认（打断对话）。（C-093、C-094）

**ADR-016 插件是工具使用卡，不进内核**
- 决定：一个工具一张卡；形态只决定检测方式；所有插件（含 Magpie、codegraph）都不进内核；删除 fstar-phases。
- 替代方案：自带插件可作为内核 Python 包（与“工具由用户自行安装”相矛盾）；保留 fstar-phases（两套机制容易混）。（C-164、C-165、C-166）

**ADR-017 取消扩展包与授权**
- 背景：探讨和归档所需的能力放在默认关闭的扩展包里，核心阶段反而依赖附属能力。
- 决定：取消扩展包，能力按阶段生效。（C-109）

**ADR-018 子 agent 嵌套用宿主开关关闭**
- 决定：安装时经用户同意设置 `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`。
- 替代方案：hook 判断是否在子 agent 中再拦截（需要稳定的子 agent 标识，未确认可行）。（C-145）

**ADR-019 先红后绿先记失败，不撤回修复**
- 背景：C-023 原定由脚本撤掉修复再跑测试，这要改动工作区。
- 决定：fix 任务进入 work 时先跑一次回归测试，必须失败并记为基线；修复后 verify 必须通过。
- 取舍：要求进入 work 前不能先改代码，这一点由 clarify 阶段的写入拦截保证。（C-023）

**ADR-020 版本号 0.15.0**
- 决定：按破坏性变更处理，但版本号仍为 0.x；对外宣传前再定 1.0.0。（C-159）

## 9. 错误处理与降级

| 情况 | 处理 | 用户看到 |
|---|---|---|
| hook 内部异常 | 退出码 0，写 hook 日志，本次不注入、不拦截 | `⏺ fstar · 降级：hook 出错，仅命令行可用` |
| hook 没装或宿主不支持某个事件 | 只降级那一块；doctor 报告 | 首次出现时提示一次 |
| task.json 或 mode.json 损坏 | 报明确错误，不自动修复 | 提示运行 `fstar doctor` |
| 出口检查未通过 | 一次返回全部未通过项，不改阶段 | AI 在对话中说明还差什么 |
| 验收命令超时 | 按失败记录 | 状态行“验收 x/y” |
| 同一条验收标准连续两次没有进展 | 状态行提示 | 由用户决定是否退回 |
| 可用内存不足 | 拒绝派发 | 拒绝原因与当前可用内存 |
| 写入中断 | 沿用现有恢复机制，下次写入前先恢复 | doctor 报告未完成的写入 |
| 插件检测或脚本超时 | 视为未安装或降级，不阻塞 | 不注入该插件 |
| 多会话同时使用一个任务 | 记录后提示，不阻止 | 状态行提示另一会话在用 |
| 工作区有改动 | 离开 clarify、plan 时，任务目录外有改动则拒绝并列出文件；离开 work 时，未提交改动必须进入提交计划，不属于本任务的由用户标为保留 | AI 在对话中列出文件，由用户决定 |

## 10. 安全

- 确认来源：命令要求用户原话，记录时间与指纹以便事后核对；脚本分辨不了编造的原话，这一限制明确承认。（C-048）
- 插件脚本：不导入插件代码；首次运行前经用户确认并记录指纹，改动后重新确认；带超时。（C-067）
- 网页与插件输出一律当作数据，不当作指令执行。
- bug 报告：先脱敏，再给用户看全文，用户确认后才提交。（C-114、C-116）
- 用户库同步：默认私有仓库、默认排除 inbox/，首次同步前列出文件。（C-151）
- 资源：派发前检查内存；验收命令带超时；子 agent 不能再派子 agent。（C-036、C-041、C-145）
- 用户文件：受管块只改标记之间；只删 fstar 安装且未被修改的文件；宿主设置只在用户同意后写入单个键。
- 执行命令：verify 只执行 prd.md 中经用户确认、指纹一致的命令；项目级出口检查来自 config.yaml。fstar 不执行任何其他来源的命令。

## 11. 兼容、迁移与回滚

### 11.1 task.json 字段映射（schema 1 → 2）

| 0.14 | 0.15 |
|---|---|
| phase：planning、in_progress、awaiting_acceptance、completed | clarify、work、accept、archive |
| branch、base_branch、worktree_path、commit | git |
| origin | origin |
| events | 只保留阶段、确认、验收相关的事件，类型名换成新名 |
| evidence | 丢弃；迁移后需重新执行 `fstar verify` |
| acceptance | 转为一条 accept 事件 |
| children | 删除，以 subtasks/ 目录为准 |
| lease、capabilities、extensions、deliverables、priority、creator、assignee、pr_url、notes、status 系列、work_items、next_step、meta | 丢弃 |
| mode | 新增：一律记为 full（0.14 没有 fix 的区分） |

- clarify.md、criteria.md 等旧文件保留原样，新内核不读。
- 已归档任务不迁移，只提供只读视图。
- 迁移后的活跃任务没有确认记录，如何通过新的出口检查，待用户决定（C-181）。

### 11.2 从 0.14 更新

1. `fstar update --dry-run` 预览：要删除的旧角色与技能、要改的宿主设置、要替换的段落。
2. 用户确认后执行：
   - 删除 steward、editor、learn 角色卡与被合并的技能，只删未被修改的；改过的保留并报告；
   - 清理 0.14 交给 Magpie 库的旧技能，Magpie 未安装则跳过；
   - 注册 5 个 hook，移除旧的 doc-change 注册；
   - 写入受管块，替换 Magpie 共享指令中的旧 fstar 段落；
   - 生成操作手册；
   - 询问是否写入嵌套开关。
3. 用户规则逐条转换为知识条目，每条经用户确认（C-102）。
4. 旧 `~/.fstar/memory/` 转为 inbox 候选（C-141）。
5. 全局 CLAUDE.md 只给修改建议。

### 11.3 预发布与本地测试

- 分支上的版本号保持 `0.15.0-dev.1`。全部开发完成后，由用户确认后执行 `npm publish --tag next`；`latest` 标签保持不动，正式版发布时才移动。
- 用户在本机执行 `npm install -g fstar-workflow@0.15.0-dev.1`，在本地 fstar-workflow 项目中运行 `fstar doctor`、迁移数据、执行 `doc/manual-tests.md` 的清单。
- 本地测试的结论由用户用自然语言交给 AI，AI 核对后写入 `clarify.md` 与本文第 14 节；受影响的设计按退路调整后再发下一个预发布版本（`-dev.2`、`-dev.3`…，npm 同版本不可重复发布）。
- A-043 检查 npm 上存在该版本；本地安装与测试的结果由用户在 T-002 至 T-010 的清单中判断。

### 11.4 回退到 0.14


1. `npm install -g fstar-workflow@0.14.0`。
2. 对每个迁移过的项目执行 `fstar migrate --rollback <编号>`，从快照恢复 task.json。
3. 执行 0.14 的 `fstar update`，恢复 0.14 的 hook 与资源。

迁移说明中写明这三步（A-038）。

## 12. 测试策略

- 每条机器验收标准对应一个测试模块，模块名与 prd.md 中的命令一致。
- 隔离：每个测试使用临时用户根、临时项目、临时运行时目录，不碰真实的 `~/.claude`、`~/.codex`、`~/.fstar`（沿用现有测试的做法）。
- hook 测试：用伪造的宿主 JSON 作为输入，断言输出 JSON 的字段与取值。
- 注入预算：构造最坏情况样本，断言每次注入都在预算内。
- 迁移测试：用 0.14 格式的任务样本做迁移与回滚，断言字段映射与已归档任务未被改动。
- 安装测试：在临时宿主目录中模拟 0.14 安装，再执行更新，断言只删未改过的文件。
- Node 包测试：资源清单与发布文件一致。
- 删除功能时，同时删除对应测试，并在 A-030 的测试里断言这些命令与模块已不存在。
- 手工验收：A-034 至 A-039 由用户在本机判断。

## 13. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 自举：本任务由 0.14 管理，内核替换期间状态可能无法读取 | 实施中断 | 实施期间本机始终使用已安装的 0.14 管理任务；内核替换完成并通过全量回归后才迁移本任务 |
| 宿主行为与假设不符 | 部分设计不成立 | 实施前先完成实测；第 14 节为每项写了退路 |
| knowledge.py 重写量大（现有 3,214 行） | 引入缺陷 | 保留锁与恢复机制，只重写格式与加载；先写测试 |
| 删除大量旧测试导致覆盖下降 | 旧功能回归 | 只删已删除功能的测试；保留模块的测试必须继续通过 |
| 用户本机更新误删文件 | 用户数据损失 | 先预览；按 0.14 安装指纹判断；沿用事务日志可恢复 |
| Codex 能力不足 | Codex 上控制变弱 | 按实测降级，doctor 报告 |
| 并行实施时修改冲突 | 返工 | 并行步骤的文件范围不重叠；实施期间同时最多两个 |
| 范围大、周期长 | 难以验收 | 每步都有可执行的验证，测试通过即提交 |

## 14. 依赖实测的设计与退路

| 实测 | 影响的设计 | 结果不理想时 |
|---|---|---|
| T-001 `/clear` 后会话编号是否变化 | mode.json | mode.json 已不绑定会话编号，不受影响 |
| T-002 systemMessage 是否显示、能否多行 | 状态行、Loaded、Used | 压成一行；仍不显示则写入注入，由 AI 在回复开头转述 |
| T-003 每轮注入是否会显示给用户 | 每轮一行 | 会显示则只在状态变化时注入 |
| T-004 PreToolUse 能否向主对话注入上下文 | `trigger: path` | 会话开始时列出 path 条目的描述与路径 |
| T-005 AI 是否会按受管块中的目录读手册 | 受管块内容 | 受管块中多放要点 |
| T-006 Codex 的 hook 能力 | Codex 上的控制 | 只降级缺失的部分 |
| T-007 macOS 能否限制单个命令的内存 | 资源安全 | 只做超时 |
| T-008 子 agent 改文件时 PreToolUse 是否触发；能否识别调用来自哪个子 agent；能否改写派发说明 | 阶段拦截、文件范围、规则注入 | 离开阶段时用 git status 兜底；并行改为串行；规则路径由主 agent 写进派发说明 |
| T-009 如何检测 MCP 与 skill | 插件 | 只检测 cli；mcp、skill 按“已声明即可用”处理并提示 |
| T-010 宿主记忆能否只对单个项目关闭 | init 选项 | 写入项目 `.claude/settings.json` 并提示该文件会进仓库 |

## 15. 留给实施者与由我决定的事项

### 15.1 留给实施者

- 模块内部的函数划分与命名（第 5 节列出的接口除外）。
- 错误信息的具体措辞、文字输出的格式细节。
- 测试文件内部的拆分方式。
- 技能正文的具体写法，只要内容覆盖 5.20 的表、不超过 3KB。

### 15.2 设计中由我决定的点（2026-12-04 用户核对无修改，C-182）

- task.json 为 20 个字段，比 prd.md 多 plan 与 agenda（6.1）。
- 先红后绿改为“进入 work 时先记失败”（ADR-019）。
- 验收标准的指纹只包含能从命令识别出的测试文件（6.10）。
- 单次注入预算 8,000 字符（5.18）。
- 验收命令默认超时 600 秒、只保存输出末尾 2,000 字符（5.10）。
- 插件 cli 检测超时 5 秒（5.19）。
- 知识写入入口放在 `fstar note apply` 下，不新增顶层命令（7.2）。
- auto 条目以 2,000 行作为“一次读得完”的界线（5.11）。
- 多仓库登记表放在 `~/.fstar/runtime/repos.json`（5.9）。
- 迁移时 0.14 任务一律记为 full 模式（11.1）。
- fix 任务的 prd.md 使用问题、复现、根因、修复思路、验收标准、待定、执行记录七节，clarify 出口确认 `prd.诊断` 与 `prd.验收标准`（6.4、5.6）。
- 审查结论由 worker-result 从 fstar-check 的结论行写入，不提供写 review 的命令（5.16）。
- quick 的验收条件存在 mode.json；quick 验收通过、discuss 结束或 `mode --clear` 时回到未选模式（5.5、6.2）。
- 重新打开：archive 阶段且未移入归档目录时用 return；已移入的只读（7.2）。
- 离开 work 时的改动检查并入提交计划，不属于本任务的改动由用户标为保留（5.4）。
- 事件类型为 9 种，不含 verify（6.1）。
