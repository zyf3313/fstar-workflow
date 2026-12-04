# fstar 0.15 重构

> 本文件只写定稿结论。每条后面的编号对应同目录 `clarify.md` 中的结论（C-001 至 C-160），用户原话与讨论过程见该文件。

## 目标

把 fstar 改成“阶段由脚本推进、规则保持轻量”的工作流。

用户原话：

> 我想将这种核心阶段流程能够脚本去推而不是ai，ai有时候会混乱

> 我们就是要以轻也为核心改造目标

> 我是想整体改完然后一块发个版

两条核心原则：

1. 脚本推进阶段、检查闸门，AI 只负责写内容和对话；AI 不按顺序走时，由脚本拒绝。（C-003）
2. 轻：只保留必要的文件、规则、角色和命令，当下用不到的内容不注入。（C-027）

## 范围

**做**：下面“需求”中 R1 至 R10 的全部内容，整体改完后一次发版 0.15.0。（C-002、C-159）

**不做**：

- 外层编排脚本逐阶段调用 AI、新增宿主、更换技术栈（仍为 Python 标准库内核加 Node 启动器）、图形界面。（C-004）
- 本地会话对应远程项目（ssh 远程执行）。（C-080）
- 1.0.0 版本号，等试用后对外宣传时再定。（C-159）

## 需求

### R1 阶段与模式

- 五个阶段，顺序固定：clarify → plan → work → accept → archive。旧值对应：planning→clarify、in_progress→work、awaiting_acceptance→accept、completed→archive。（C-007、C-011）
- 只能逐步前进；能否跳过某阶段由模式决定，AI 不能自行跳过。（C-008）
- 阶段切换只能通过命令完成，离开每个阶段前由脚本做出口检查，不满足就拒绝：（C-039）
  - clarify：prd.md 的“需求”（fix 为问题、复现、根因、修复思路四节）与“验收标准”有用户确认且指纹一致；“待定”中没有阻塞问题；任务目录外没有改动。（C-040、C-078、C-132）
  - plan：模式要求的 design.md、plan.md 有用户确认；每条验收标准至少被一个任务项覆盖，编号存在，依赖无环；任务目录外没有改动。（C-040、C-135）
  - work：全部验收命令通过；full 模式另需审查结论；fix 模式另需失败基线；列出提交计划由用户确认一次，计划列出全部未提交改动，不属于本任务的由用户标为保留。（C-023、C-033）
  - accept：用户确认验收通过；npm 上存在 0.15.0-dev.1 且本地安装验证通过；所有子任务完成或丢弃；重跑本任务与全部修复子任务的验收命令。自验、提测、QA 由用户自己掌控。（C-127、C-129、C-130）
  - archive：知识候选已处理或明确跳过。
- `fstar return` 可从 plan、work、accept 退回更早阶段，须写原因并经用户同意，退回后自该阶段起的确认标为过期；处于 archive 阶段、尚未移入归档目录的任务也可用 return 重新打开，同样须用户原话；已移入归档目录的任务只读，另建任务以 origin 关联。（C-010、C-120）
- 检查不是阶段，在 work 内部。任何阶段都可以 drop，之后可 revive。（C-009、C-049）
- 四种模式：（C-012、C-013、C-051）

  | 模式 | 阶段 | 建任务 | 验证 |
  |---|---|---|---|
  | discuss | clarify | 否 | — |
  | quick | clarify → work → accept | 否 | 脚本跑验收命令 |
  | fix | clarify → work → accept → archive | 是 | 验收命令 + 回归测试先红后绿 |
  | full | 五个阶段 | 是 | 验收命令 + 一次独立审查 |

- 模式由 AI 选择，拿不准时问用户；中途只能升级（discuss → quick → fix → full），须用户同意，建任务后不能降级。（C-014、C-015）
- 不建任务模式的状态存于 `~/.fstar/runtime/projects/<编号>/mode.json`，不绑定会话 ID。（C-047、C-076）
- 各模式在对话中的确认时点按 C-025；quick 模式是否允许单处小改动免确认，按实测再定。（C-025、C-155）
- 模式与阶段在状态行和注入中用英文标识，其余内容跟随用户语言。（C-050）

### R2 任务结构

- 任务目录只有 task.json、prd.md，按需 design.md、plan.md，以及 `subtasks/`。取消 clarify.md、criteria.md、checks/、research.md、walkthrough.md。（C-028、C-032、C-137）
- 文件定位：task.json 回答“现在到哪了”，只由脚本写；prd.md 回答“做什么、做到什么程度”；design.md 回答“怎么做”；plan.md 回答“分几块、谁做、先后顺序”。（C-137）
- prd.md 分节：目标、范围、需求、验收标准、待定、执行记录。确认按章节记录指纹，执行记录随时追加、不参与确认。（C-018、C-032、C-078）
- 文件由 AI 写，用户只在对话中看要点、做确认；文件与对话的语言跟随用户。（C-017、C-019）
- task.json 字段：id、name、title、mode、phase、category、createdAt、completedAt、archivedAt、git（branch、base、worktree、commit）、repos（仅多仓库）、origin、confirmations、verify、review、agents、events、dropped、plan（任务项进度，仅有 plan.md 时）、agenda（议程，仅使用时）。（C-126、C-133、C-157）
- 一个功能分支（或 worktree）对应一个顶层任务，同一分支上的工作都归到它下面；建任务时脚本检查当前分支，已有进行中的顶层任务则提议作为其子任务；main、master 上不归并。（C-122、C-123、C-124）
- plan.md 是实施规划文件（参照 ECC 规划师）：按阶段分组的步骤，每步写文件、操作、原因、依赖、风险、覆盖验收标准与验证；脚本读取的字段（编号、类型、并行、覆盖、文件范围、依赖）放在每步一行固定格式的注释里。（C-135、C-138、C-177）
- 三种工作单元：（C-133、C-134、C-138、C-139、C-158）
  - 任务项：plan.md 中的一步，不建目录，进度由脚本记入父任务 task.json。
  - 能单独验收的子任务：离开 plan 时按 plan.md 建，full 模式，从 clarify 开始，有自己的 prd.md，可以有只含任务项的 plan.md。
  - 修复子任务：accept 阶段发现缺陷时建，fix 模式，阶段为 clarify → work → accept，prd.md 写问题、复现、根因、修复思路、回归测试、执行记录；不改父任务需求，完成时在父任务执行记录追加一行。（C-132）
- 父子关系只以目录表示，只有一层；子任务继承父任务分支；父任务须等子任务完成或丢弃才能验收；父任务归档时子任务一并归档；父任务显示自己的阶段，状态行另显示子任务进度。（C-127、C-128）
- 发现问题时：work 中的缺陷直接在父任务里修；accept 中的缺陷建修复子任务；需求变动由父任务退回 clarify 修改需求与验收标准；同分支新需求作为子任务，不同分支新需求另建顶层任务并以 origin 关联；归档后发现另建任务以 origin 关联。分类由 AI 先提出，用户确认。（C-120、C-121、C-125、C-130、C-131）
- 跨仓库：一个任务管多个仓库，task.json 声明 repos；只有一份 prd.md 与 plan.md；验收命令注明执行仓库；离开 work 时逐仓库检查 git status；用户级登记表让子仓库会话反查到主任务，AI 先问是否在处理该任务。（C-112、C-115）
- worktree：fstar 核心只管 git worktree，所有 worktree 共享主仓库数据根，一个 worktree 对应一个任务；不依赖 Herdr。（C-109、C-113）
- 同一任务被第二个会话使用时，状态行提示，不阻止。（C-153）

### R3 验证

- 每条验收标准写成“一句结果 + 一条命令”，脚本执行，退出码 0 为通过；无法写成命令的标“由你判断”，验收时在对话中列给用户。（C-020）
- `fstar verify` 跑全部验收命令，只记最后一次结果；超时按失败。（C-022、C-049）
- full 模式最后一次独立审查：看 diff 是否符合需求、有无多改、测试是否被削弱；机械问题可直接修，设计问题只报告；审查后重跑验收命令。（C-021、C-024）
- fix 模式先红后绿：进入 work 时先跑回归测试并记录失败基线，修复后 verify 必须通过，不撤回修复。（C-023）
- 项目级出口检查：项目配置中为某阶段列检查命令，对项目内所有任务生效。（C-063）

### R4 控制机制

- 5 个 hook：session-context（SessionStart）、prompt-context（UserPromptSubmit）、pre-tool（PreToolUse）、worker-result（SubagentStop）、turn-end（Stop，只显示状态、不拦截）。删除 doc-change。（C-035、C-043）
- 拦截：未选模式时拒绝 Edit/Write；clarify 与 plan 阶段拒绝修改任务目录外的文件、拒绝派发实施；Bash 写文件的情况在离开这两个阶段时用 git status 补查；并行子 agent 只能改任务项文件范围内的文件。（C-040、C-135）
- 未初始化 fstar 的项目一律放行：不要求选模式、不拦截、不注入；在 git 仓库中最多提示一次是否初始化。（C-146）
- 注入：按状态由脚本拼装，只装当下要用的内容，单项低于宿主 10,000 字符上限并留余量，超出时降级为“路径+描述”并提示；会话开始与阶段切换时注入完整 `<fstar-state>` 块，普通每轮只注入一行；“下一步”由脚本算出。（C-042、C-144）
- 状态行 `⏺ fstar · <模式> · <阶段> · <摘要>`，摘要不超过 20 字、由脚本算出、不显示分支与路径，只在变化时出现；会话开始显示 Loaded，一轮结束仅在用到时显示 Used，名称与数量由脚本统计；多行还是一行按实测定。（C-044、C-052、C-106、C-108）
- 资源安全：派发前检查可用内存，低于总内存 15%（最低按 2GB 计）时拒绝；不限制并发数；子 agent 不能再派子 agent，安装时经用户同意设置 `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`；验收命令带超时。（C-036、C-041、C-145）
- 异常路径按 C-049：同一条目连续两次无进展时提示用户；状态文件损坏报错不自修，由 doctor 诊断；hook 缺失或失败时降级为只用命令行并告知；宿主缺某个 hook 只降级那一块。
- 确认须带用户原话，记录时间与指纹；脚本无法分辨编造的原话，此限制明确承认。（C-048）

### R5 附属能力

- 3 个角色：fstar-research（后台调研，网页用宿主工具，只写任务目录）、fstar-check（full 最终审查）、fstar-implement（仅并行实施）。删除 steward、editor、learn。几秒能完成的事由主 agent 直接做；quick、fix 与无需并行的 full 由主 agent 写代码。（C-054、C-055、C-056、C-058）
- 6 个技能：fstar-clarify、fstar-plan、fstar-work、fstar-archive、fstar-create、fstar-bug，每个不超过 3KB。（C-057、C-071、C-114）
- fstar-clarify 包含澄清体验规则（C-077）；议程用 `fstar agenda` 维护，有任务时存 task.json，discuss 存 mode.json，状态行显示进度。（C-079、C-157）
- 能力放在宿主原生的项目级或用户级目录，不写 fstar 专用字段；“在某阶段用某个工具”统一由插件卡表达；阶段内的改动拦截由 pre-tool 兜底。（C-062、C-165）
- 插件是工具使用卡：一个工具一张，形态（命令行、MCP、skill）只决定检测方式；目录只含 PLUGIN.md（name、description、cli、mcp、skill、phases、install，正文按阶段分节）与可选 scripts/；只读检测、按阶段提示、可提供命令；脚本以独立进程运行，首次启用经用户确认并记录指纹，改动后需重新确认；放在 `~/.fstar/plugins/` 与 `<数据根>/plugins/`。所有插件（含 Magpie、codegraph）都不集成进内核，工具由用户自行安装。各插件的具体内容在核心开发完成后逐个对齐。（C-064、C-065、C-067、C-162、C-164、C-166、C-167）
- fstar-create 引导用户制作规则、skill、agent、插件，用户主动制作与归档提议共用它，不依赖外部技能。（C-068、C-069、C-070）
- 操作手册随安装放在 `~/.fstar/`，命令部分从 CLI 自动生成并由测试校验；全局与项目级 CLAUDE.md / AGENTS.md 只放固定长度的受管块（手册目录与路径），块外不动；替换现有经 Magpie 共享指令写入的 fstar 段落。（C-072、C-073、C-074、C-105、C-107）
- 提 bug：`fstar bug` 收集并脱敏环境信息，fstar-bug 在对话中写成报告，草稿存 `~/.fstar/inbox/bugs/`；本机 gh 可用时经用户确认后提交，否则给出文件与预填链接；仓库增加 bug 模板。（C-114、C-116）

### R6 知识沉淀

- fstar 只有一个知识库，条目用 trigger 区分：always 每次加载（即规则），auto 需要时读取。（C-082、C-170）
- 宿主自动记忆默认保持开启，不归 fstar 管：fstar 不读、不写；`fstar init` 提供关闭选项，用户同意时写入 `.claude/settings.local.json` 的 `{"autoMemoryEnabled": false}`。（C-169、C-172）
- 用户库 `~/.fstar/`：knowledge/、inbox/、plugins/、index.md；runtime/ 不属于库。项目级：`<数据根>/knowledge/`。两级格式相同；同名条目项目级覆盖用户级，注入时标明来源级别；内容冲突由 AI 在提案中列出、用户选择。（C-086、C-097、C-170、C-171）
- 字段：trigger（always / auto / path / manual）、description（auto 必填）、paths（path 必填）、phases、agents、source；除 auto 由 AI 按描述判断外，均由脚本识别；写入时校验，不合法则拒绝并说明原因。（C-085、C-092、C-096）
- 层级：只对某项目的放项目级；对某语言的放用户级并用 paths 限定；对所有项目的放用户级；长规范做成 skill；默认项目级，用户说过“所有项目”或两个以上项目出现才提议用户级，拿不准就问。（C-091、C-094）
- 两步沉淀：对话中仅在用户明确表达长期意图或纠正 AI 时用 `fstar note` 记一行候选；归档时 AI 统一提炼为提案，用户在对话中一次确认整批。（C-093、C-097、C-100）
- 质量门：脚本检查字段、来源、长度（所有 always 条目合计不超过注入预算；auto 条目单篇须一次读得完，否则提示拆分；不设固定字数上限）、重复、always 合计预算；AI 在提案中说明可执行性、用途、冲突、层级。（C-098、C-099、C-100）
- 现有拒绝方案台账转为“不要这样做”的规则。（C-152）
- 初始化：`fstar init` 只建骨架；随后 AI 在同一对话中先读已有约定文件（宿主本就加载的只链接不复制，宿主不加载的转为提案），再扫代码，只写代码推不出的内容（构建、测试、检查命令；与常规不同的约定并附真实路径；明显的坑）；查不到的不写、不留占位；作为一批提案经用户确认，走与归档提炼相同的质量门；同时提议项目级出口检查。（C-173）
- skill 与 agent 提炼：同类任务（按类别标签）归档满 3 次且无现成能力覆盖时提议；依据实际记录；默认 skill；使用次数存 `~/.fstar/runtime/`，长期不用的提议停用。分类标准按 C-104。（C-095、C-104、C-154）
- 支持 Obsidian `[[双链]]`，索引记录名字到路径的对应。（C-087）
- 迁移：`fstar export`、`fstar import`（冲突由用户决定）、`fstar sync`（默认私有仓库、默认排除 inbox/、首次同步前提示）。（C-088、C-090、C-151）
- 配置中只有一个语言字段 language（替代原 interaction、artifacts、specs 三项），init 时按系统语言给默认值并请用户确认。（C-083、C-148）

### R7 存放

- 三种存放模式（project-shared、project-local、user-directory）保持原样。（C-075）
- 项目数据放数据根目录（tasks/、knowledge/、plugins/、config.yaml）；本机运行状态放 `~/.fstar/runtime/projects/<编号>/`（会话指针、锁、写入中间状态、mode.json、跨仓库登记表）。（C-076）

### R8 命令

24 个，均由 AI 自己运行，用户只在对话中看到自然语言：（C-048、C-147）

- 工作流：mode、confirm、next、return、verify、accept、task、state、drop、archive
- 知识：note、export、import、sync
- 安装维护：init、install、update、uninstall、doctor、migrate、rebind、hook
- 其他：bug、agenda

### R9 删除、简化与保留

- 删除：扩展包与授权、租约、doc-edit 与 editor 防覆盖、doc-change hook、交付物登记、schema / review / correction / acceptance 命令、统一验收与跨项目主子任务、fstar 自己的记忆类型、本仓库 13 篇空模板规范。（C-101、C-109、C-110、C-118）
- 简化：证据只记 verify 结果与确认指纹；派发只记派了谁与结果摘要；事件只记生命周期：创建、模式、阶段切换、确认、退回、验收、丢弃与恢复、归档；知识代码按新格式重写；resource-* 并入 install / update / doctor。（C-110）
- 保留：worktree 共享数据根、三种存放模式与 rebind、分支绑定（补改绑命令）、origin、task locate、migrate 的快照与回滚。（C-109）
- 移出内核：Magpie 接入代码（`src/fstar/plugins/registry/magpie/` 及 installer 中的调用）与插件能力分类；0.14 交给 Magpie 库的旧技能，只在 `fstar update` 的迁移步骤中清理一次，Magpie 未安装则跳过。（C-141、C-164）

### R10 迁移、测试、发版、文档

- 新 task.json 为数据模式 2，用 `fstar migrate --to-schema 2` 迁移，保留快照可回滚；已归档任务不迁移，新内核只读名称、标题、分支、日期；升级前先用 0.14 归档已完成的旧任务。（C-140）
- `fstar update` 先预览再迁移；只删除 fstar 安装且未被修改的旧角色与技能；用户规则逐条转换并确认；旧记忆转为 inbox 候选；全局 CLAUDE.md 只给修改建议。（C-102、C-141）
- 存量清理（本仓库规范、用户规则）纳入本次范围，在用户本机进行。（C-103、C-104）
- 测试：删除已删功能的测试，保留模块的测试保留，新功能补测试；发版门槛为全量回归通过且实测清单 T-001 至 T-010 完成。（C-142）
- 发版：feat/fstar-1-0-refactor 经用户验收后合入 main，拉 release/0.15.0，发布 npm；推送与发布由用户确认并操作。迁移说明写明变化与回退方式（npm 装回 0.14 + `fstar migrate --rollback`）。（C-143、C-156、C-159）
- 重写 README，完整介绍 fstar，并新增“让 AI 安装”一节。（C-160）

## 验收标准

命令均在仓库根目录执行。

- A-001 只有五个阶段且只能逐步前进；`fstar next` 在出口条件不满足时拒绝切换并给出原因，各阶段出口条件符合 R1 → `PYTHONPATH=src python3 -m unittest tests.test_phase_gates`
- A-002 `fstar return` 可从 plan、work、accept 退回更早阶段，缺原因或缺确认时拒绝，退回后自该阶段起的确认标为过期；处于 archive 阶段且未移入归档目录时可重新打开，已移入归档目录的任务拒绝修改 → `PYTHONPATH=src python3 -m unittest tests.test_phase_return`
- A-003 四种模式经过的阶段与是否建任务符合 R1 的表；只允许升级，建任务后不能降级 → `PYTHONPATH=src python3 -m unittest tests.test_modes`
- A-004 不建任务模式的状态写在 `~/.fstar/runtime/projects/<编号>/mode.json`，换一个会话 ID 读取仍得到同一状态 → `PYTHONPATH=src python3 -m unittest tests.test_mode_state`
- A-005 新建任务的 task.json 只包含 R2 列出的 20 个字段，旧字段不再出现 → `PYTHONPATH=src python3 -m unittest tests.test_task_schema_v2`
- A-006 子任务只以 `subtasks/` 目录表示且只允许一层；子任务未完成或未丢弃时父任务不能离开 accept；父任务归档时子任务一并归档 → `PYTHONPATH=src python3 -m unittest tests.test_subtasks`
- A-007 plan.md 每一步的固定格式注释能被解析；有验收标准未被覆盖、编号不存在或依赖成环时拒绝离开 plan；类型为子任务的步骤在离开 plan 时建成目录 → `PYTHONPATH=src python3 -m unittest tests.test_plan_table`
- A-008 当前分支已有进行中的顶层任务时，建任务返回“建议作为其子任务”；在 main、master 上不归并 → `PYTHONPATH=src python3 -m unittest tests.test_branch_grouping`
- A-009 多仓库任务的验收命令在各自仓库执行；离开 work 时逐个仓库检查 git status；在登记过的子仓库中能反查到主任务 → `PYTHONPATH=src python3 -m unittest tests.test_multi_repo`
- A-010 `fstar verify` 逐条执行验收命令，退出码 0 为通过、超时为失败，结果写入 task.json；确认后命令或其测试文件被改动，确认失效 → `PYTHONPATH=src python3 -m unittest tests.test_verify`
- A-011 fix 任务进入 work 时 `fstar verify --baseline` 必须得到失败结果并记为基线，之后的 verify 必须通过；没有失败基线时不能离开 work → `PYTHONPATH=src python3 -m unittest tests.test_fix_red_green`
- A-012 安装写入的 hook 正好是 R4 的 5 个，不再注册 doc-change → `PYTHONPATH=src python3 -m unittest tests.test_hook_registration`
- A-013 最坏情况下（规则最多、任务最复杂）session-context 每项注入少于 10,000 字符，超出时降级为“路径+描述”；prompt-context 每轮只有一行；注入使用 `<fstar-state>` 固定字段格式 → `PYTHONPATH=src python3 -m unittest tests.test_injection`
- A-014 pre-tool：未选模式时拒绝 Edit/Write；clarify 与 plan 阶段拒绝任务目录外写入和派发实施；并行子 agent 越出任务项文件范围时被拒绝 → `PYTHONPATH=src python3 -m unittest tests.test_pre_tool_gate`
- A-015 未初始化 fstar 的项目中，所有 hook 放行且不注入状态块，初始化提示最多出现一次 → `PYTHONPATH=src python3 -m unittest tests.test_uninitialized_passthrough`
- A-016 可用内存低于总内存 15%（最低按 2GB 计）时拒绝派发并说明原因 → `PYTHONPATH=src python3 -m unittest tests.test_memory_guard`
- A-017 随包资源只有 3 个角色、6 个技能，每个技能不超过 3KB → `PYTHONPATH=src python3 -m unittest tests.test_bundled_resources`
- A-018 内核中不再有 fstar-phases 字段与 Magpie 接入代码；clarify 与 plan 阶段子 agent 的改动同样被拦截 → `PYTHONPATH=src python3 -m unittest tests.test_mounting`
- A-019 插件的 PLUGIN.md 被解析；cli、mcp、skill 任一检测到即视为已安装，检测只读；只注入已安装且挂在当前阶段的那一节；插件脚本以独立进程运行，未确认或指纹变化时不运行，超时则降级 → `PYTHONPATH=src python3 -m unittest tests.test_plugins`
- A-020 操作手册中的命令与 CLI 实际命令一致（24 个）；受管块的写入、替换、卸载只改动标记之间的内容 → `PYTHONPATH=src python3 -m unittest tests.test_manual_and_managed_block`
- A-021 `fstar bug` 生成的报告已脱敏；没有可用的 gh 时输出报告文件路径和预填链接 → `PYTHONPATH=src python3 -m unittest tests.test_bug_report`
- A-022 规则按 trigger、paths、phases、agents 正确加载；字段值不合法时写入被拒绝并说明原因 → `PYTHONPATH=src python3 -m unittest tests.test_rule_loading`
- A-023 质量门拒绝：无来源、字段不合法、与已有条目重复、always 条目合计超出注入预算；auto 条目过长时提示拆分 → `PYTHONPATH=src python3 -m unittest tests.test_quality_gate`
- A-024 `fstar note` 把候选写入 `~/.fstar/inbox/<项目>.md` → `PYTHONPATH=src python3 -m unittest tests.test_inbox`
- A-025 export 的包不含 runtime/；import 遇冲突时列出、不覆盖；sync 默认排除 inbox/，首次同步需确认 → `PYTHONPATH=src python3 -m unittest tests.test_vault`
- A-026 `[[双链]]` 能解析到对应文件路径 → `PYTHONPATH=src python3 -m unittest tests.test_wikilinks`
- A-027 配置中只有一个语言字段 language，规则、知识、状态摘要都使用它；原 interaction、artifacts、specs 三个语言字段不再存在 → `PYTHONPATH=src python3 -m unittest tests.test_config_language`
- A-028 `fstar migrate --to-schema 2` 迁移活跃任务并留快照，`--rollback` 可还原；已归档任务不被改动 → `PYTHONPATH=src python3 -m unittest tests.test_migrate_v2`
- A-029 从 0.14 执行 `fstar update` 时，只删除 fstar 安装且未被修改的旧角色与技能，被修改的保留并报告 → `PYTHONPATH=src python3 -m unittest tests.test_update_legacy_cleanup`
- A-030 已删除的命令与功能不再存在：extension、schema、review、correction、acceptance、doc-edit、租约、统一验收 → `PYTHONPATH=src python3 -m unittest tests.test_removed_surface`
- A-031 Python 全量回归通过 → `PYTHONPATH=src python3 -m unittest discover -s tests -t .`
- A-032 Node 包测试通过（含资源清单校验） → `node --test tests/test_package.cjs`
- A-033 版本号为 0.15.0：package.json 的 version 与 fstar.cli_version 一致 → `node -e "const p=require('./package.json');process.exit(p.version==='0.15.0'&&p.fstar.cli_version==='0.15.0'?0:1)"`
- A-034 在真实会话中能看到状态行和 Loaded / Used → 由你判断
- A-035 实测清单 T-001 至 T-010 已在你本机完成，结果写回设计 → 由你判断
- A-036 存量清理完成：本仓库规范按 C-104 处理，你的用户规则已转换，全局 CLAUDE.md 的修改建议已给出 → 由你判断
- A-037 README 完整介绍 fstar，并有“让 AI 安装”一节 → 由你判断
- A-038 迁移说明写明 0.14 到 0.15 的变化和回退方式 → 由你判断
- A-043 npm 上存在 `fstar-workflow@0.15.0-dev.1`，用户在本地安装成功并在本项目内跑通状态行与 `fstar doctor` → `npm view fstar-workflow@0.15.0-dev.1 version`
- A-039 五个插件（codegraph、Herdr、ego-browser、DBX、Magpie）在你本机逐个对齐并试用通过 → 由你判断
- A-040 `fstar init` 只创建骨架，不生成任何带“待补”占位的知识文件，不覆盖已有用户文件 → `PYTHONPATH=src python3 -m unittest tests.test_init_skeleton`
- A-041 用户级与项目级存在同名条目时，注入的是项目级条目，并标明来源级别 → `PYTHONPATH=src python3 -m unittest tests.test_knowledge_precedence`
- A-042 init 的宿主记忆选项只在用户同意后写入 `.claude/settings.local.json` 的 autoMemoryEnabled，不改动其他设置 → `PYTHONPATH=src python3 -m unittest tests.test_init_host_memory`

## 待定

**阻塞：** 无。

**非阻塞：**

- 插件逐个对齐与自带清单，滞后到核心开发完成后进行。（C-167）
- 实测清单 T-001 至 T-010，实施前在用户本机完成，结果可能调整 R1、R4、R5 中的对应设计。（C-016、C-036、C-042、C-047、C-052、C-092、C-107、C-108）
- `trigger: path` 的实现方式取决于 T-004。（C-092）
- quick 模式单处小改动是否免确认，按实测再定。（C-155）

## 执行记录

（执行中追加，不参与确认。）

- 2026-12-04 S03 完成并提交（47a3a23）：task.json v2 模型、骨架与配置辅助、章节与验收标准指纹、运行时路径；本步测试 16 个通过。改为 S03 至 S14 一次性改完后统一验证（C-188）。

- 2026-12-04 accept 出口与 A-043 的改动经用户确认（C-187，原话：“1、可以”）；开始实施。

- 2026-12-04 S02 完成：用 0.14 归档 antigravity-adoption、package-restructure；基线回归 Python 1,166 个用例 OK（2 skipped）、Node 16/16 通过；用 0.14 `start` 将本任务推进到 in_progress（对应 work）。

- 2026-12-04 按 C-185 修改 R1 的 accept 出口，新增 A-043（npm 预发布版本与本地安装验证），需重新确认。
- 2026-12-04 prd.md 改动经用户确认（C-182，原话：“2、可以”）；design.md 与 plan.md 经用户确认（原话：“3、没有”）；计划阶段结束，进入 work。实施由主 agent 直接写代码（C-183）；文档结构作为 fstar-plan 模板（C-184）。

- 2026-12-03 实施者检查后修改：R1 各阶段出口、fix 章节、重新打开；R2 task.json 20 个字段；R3 先红后绿；R6 语言字段；R9 事件类型；R10 实测范围；A-002、A-005、A-011、A-027、A-035。需重新确认（C-180）。

- 2026-12-03 按 C-177 修改 R2 中 plan.md 的格式与 A-007 的描述，需重新确认这两处。

- 2026-12-03 去掉自定的固定字数上限（C-174），修改 R6 质量门与 A-023；本次与 C-161 之后的全部改动经用户确认（C-175，原话：“1、行可以 2、可以”）。

- 2026-12-03 按 C-171–C-173 修改 R6：两级知识库同名项目级优先；宿主记忆默认开启、init 可关；新增初始化流程；长度上限按 trigger 区分（待确认）；新增 A-040–A-042。
- 2026-12-03 按 C-168–C-170 修改 R6、R7：规则与知识合并为一个知识库，项目级目录改为 knowledge/；宿主自动记忆不归 fstar 管。
- 2026-12-03 按 C-164–C-167 修改 R5、R9、A-018、A-019，新增 A-039。需求与验收标准有改动，按 C-018 原确认对这几处失效，需重新确认。

- 2026-12-03 需求 R1–R10 与验收标准 A-001–A-038 经用户确认（原话：“1、可以 2、可以 3、可以”）。`fstar confirm` 尚未实现，确认暂记于此与 clarify.md C-161；新内核实现后补登到 task.json。clarify.md 在本任务中保留作为依据。
