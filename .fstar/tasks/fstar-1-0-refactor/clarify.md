# 澄清记录：fstar 1.0 整体重构

## 背景与目标

用户原话：

> 核心点是在于控制阶段 模式比方说 有探讨 执行 验收 归档 模式 不同的模式对应的任务文件里的内容或者不创建任务，像hook、agent、skill 都属于针对fstar这些阶段的附属能力，像未来用户可以去扩展这些能力，可以留个口子去扩展

> 我想将这种核心阶段流程能够脚本去推而不是ai，ai有时候会混乱

> 我也局的我们的规则限制太多太乱我们要瘦身下

> 我是想整体改完然后一块发个版

## 已核实事实与来源

2026-12-01 核实。

- 会话开始注入 42.2KB，Claude Code 只向模型提供前 2KB 预览（本会话 SessionStart hook 输出提示）。
- `routing.md` 21,409 B，`prompt-states.md` 5,819 B，`capabilities.md` 3,249 B（`wc -c`）。
- SessionStart 状态行写在 stderr（`src/fstar/agents/__main__.py:73-80`）。
- 内核阶段为 planning / in_progress / awaiting_acceptance / completed（`src/fstar/core/models.py:24`）。内核硬检查：start 需用户确认；进入 awaiting_acceptance 需新鲜最终检查、已释放 lease、未阻塞（`src/fstar/core/tasks.py:879-911`）；accept 只能用户做。
- planning-review、persistent-task 等扩展包默认关闭（`capabilities.md`；`src/fstar/core/tasks.py:23-26`）。
- 内核允许在 planning 阶段、没有 plan 时创建子任务（本会话实际发生）。
- Trellis（mindfold-ai/Trellis @ f089cb3）：阶段由 AI 调用 `task.py` 推进；每轮注入 `[workflow-state:STATUS]` 提示；`cmd_start` 唯一硬检查是 jsonl 非空；PreToolUse 只注入上下文、一律 allow；没有 Stop hook。
- Antigravity（antigravity.google/docs，2026-12-01 读取）：`/plan` 不论评审策略都等用户批准；`/goal` 用 Stop hook 拦截提前结束；`/learn` 区分 rule 与 skill，先出 `learning_proposal.md` 再写入。
- 现有回退命令：`continue replan`（执行→planning，`src/fstar/core/tasks.py:1081`）、`recheck`（验收→执行，`tasks.py:981`）、`rework`（验收→planning，`tasks.py:944`）、`reopen`（已完成未归档→planning，仅用户）。均需原因和用户确认，replan 会把证据标为过期并标记需重看的文档。
- 检查不是阶段：实施后由独立 check 子代理核对，中间检查可修复，最终检查只读；进入验收前必须有新鲜且通过的最终检查（`tasks.py:894-896`）。
- `criteria.md`（验收标准）2026-11-22 由提交 48a2b47 引入；plan、check、验收、按规则自验收都引用其条目编号（A-001…）。
- 模式调研（2026-12-01 读取官方文档）：Claude Code plan mode、Cline Plan/Act、Aider ask/code 都是权限开关；Antigravity Fast/Planning、Kiro Quick/Feature Spec 区分流程轻重；Kiro Bugfix Spec、Roo Debug、spec-kit bug 扩展把缺陷修复单列为一种流程；Roo Orchestrator、Antigravity `/teamwork` 属于执行方式。
- 验证方式调研（2026-12-01）：Antigravity 四层验证为类型检查/lint、单测、浏览器检查、独立审查（verifier 看 diff）；Anthropic 强调从环境拿 ground truth，代码可由自动化测试验证；Superpowers 规定没有本轮新鲜的验证证据不得声称完成，回归测试需先红后绿；spec-kit 反复 implement → converge 直到 `Converged`；Claude Code 把“说做完其实没做完”归因于 AI 没有检查手段。
- 现有验证负担：`criteria.md` 每条 6 项；每轮派独立检查子代理并写报告；证据登记含新鲜度、条目快照与失效规则；最终检查必须只读。
- Trellis check（`.trellis/workflow.md` 2.2、`.trellis/agents/check.md`）：子代理看 `git diff` 对照 prd/design/implement 与规范，机械问题直接修、设计问题只报告，跑 lint/typecheck，报告回复在对话中，不存文件。验收标准是 `prd.md` 中 `## Acceptance Criteria` 勾选清单，由 AI 判断是否满足。`implement.md` 是复杂任务的执行计划（有序清单、验证命令、评审闸门、回滚点），235 个任务中 36 个有。
- `walkthrough.md`：归档闸门要求存在（`src/fstar/core/tasks.py:1650`，2026-11-29 提交 3a868ac 加入）；后续任务会注入父任务的 walkthrough（`src/fstar/agents/inject.py:248`）；34 个归档任务中 0 个有。
- Trellis 收尾（`.trellis/workflow.md` Phase 3、`finish-work`）：没有 walkthrough；3.3 规范更新必做（结论为无需更新也要走判断）；3.4 AI 列提交分组请用户一次确认，不认识的改动单独列出不擅自提交；会话日志按用户存于 `.trellis/workspace/`，样例中多节仍是模板占位符。
- 现有插件骨架（`src/fstar/plugins/`）：接口为 name/version/capabilities/detect/assist_install/bind/unbind；注册表显式列出，目前只有 magpie；能力类为 session-management、distribution、memory、scheduling；插件与阶段没有关联，只在 install/update 时调用。
- remote-fs MCP 只允许访问 `/root/workspace/my-project`，fstar-workflow 仓库仍通过 ssh 读写。
- 2026-12-01 用户本地电脑上，派出的子 agent 把内存打满导致电脑卡死；服务器无 OOM 记录、运行 32 天未重启。本地诊断报告因权限限制未读取。
- Claude Code hook 文档（code.claude.com/docs/en/hooks，2026-12-01 读取）：additionalContext、systemMessage、stdout 每个字符串上限 10,000 字符且不可调，超出时存文件、只给前 2,000 字符预览；exit 0 时 stderr 不给 Claude 看；PreToolUse 可返回 `permissionDecision: "deny"` 并把原因给 Claude；Stop 可返回 `decision: "block"` 加 `reason`，有 `stop_hook_active`，连续拦截 8 次后宿主强制放行；`/clear` 后会话 ID 是否变化文档未写明。
- Claude Code 子 agent 文档（code.claude.com/docs/en/sub-agents，2026-12-01 读取）：子 agent 默认可再派子 agent，最多嵌套 3 层，`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` 关闭嵌套；默认至少 20 个子 agent 可同时运行，总数无上限；自动委派依据 description。
- 存放模式（`src/fstar/core/store.py:21`，README “Where the project data lives”）：`project-shared`（默认，`<repo>/.fstar/` 随仓库提交）、`project-local`（`<repo>/.fstar/`，写入 `.git/info/exclude` 不上传）、`user-directory`（`~/.fstar/projects/<uuid>-<name>/`，仓库只留指针文件 `.fstar-pointer.json`，仓库移动后需 `fstar rebind`）。已初始化的项目不会被静默改变模式。
- 运行时目录默认为用户级 `~/.fstar/runtime/`（`src/fstar/core/store.py:809`），每个项目一个子目录 `projects/<编号>/`，内含 `sessions/`（会话指针与会话授权）、`knowledge/`（写入锁）、`operations/` 与 `staging/`（写入中间状态）；仓库 `.gitignore` 与 `.fstar/.gitignore` 已忽略 `runtime/`。
- 本仓库 `.fstar/specs/` 共 18 个文件、43,387 B，含未填写的模板（如 `frontend/component-guidelines.md` 正文为 “Document your project's component conventions here”），而 `index.md` 将其登记为“修改启动器、打包前要读”；知识沉淀代码 `knowledge.py` 3,214 行、`learn_bridge.py` 249 行；服务器上无用户级规则，用户规则在本地 Mac `~/.fstar/rules/`。
- 规则写法调研（2026-12-02）：Antigravity 规则文件必须有 `trigger`（always_on / model_decision / glob / manual），缺失或无效即被丢弃，单文件 24KB、合计 20,000 tokens，超出后最大的文件降级为“路径+描述”；AGENTS.md 无开头配置、始终生效、就近优先；Claude Code 的 CLAUDE.md 每个会话加载，自动记忆 MEMORY.md 加载前 200 行或 25KB。Cursor 规则文档被重定向，未读到。
- 本仓库 `.fstar/specs/`：backend/ 5 篇、frontend/ 6 篇为未填写模板（每篇 11–14 行占位提示），guides/ 4 篇有实际内容（code-reuse 7,381 B、cross-layer 14,979 B、defect-report-verification 3,508 B、impact-check 2,055 B）。Trellis 的 spec 按 `<package>/<layer>/` 划分（如 cli/backend、cli/unit-test），按阶段选用规范靠每个任务的 implement.jsonl / check.jsonl 清单。
- Claude Code 记忆文档（code.claude.com/docs/en/memory，2026-12-03 读取）：自动记忆保存 user、feedback、project、reference 四类笔记，跳过能从代码推出的内容和 CLAUDE.md 已写明的内容；可在某个项目的设置里写 `{"autoMemoryEnabled": false}` 单独关闭，或用环境变量 `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`；存于 `~/.claude/projects/<项目>/memory/`，可用 `autoMemoryDirectory` 改位置，只在本机。原生规则目录 `~/.claude/rules/` 与 `.claude/rules/` 只读开头配置中的 `paths`，用户级先于项目级加载，二者冲突时“Neither set overrides the other”。`/init` 会读取其他工具的指令文件生成 CLAUDE.md；`/doctor` 建议删掉能从代码推出的内容（目录结构、依赖列表、架构概览），保留坑点、理由和与默认不同的约定。
- Kiro steering（kiro.dev/docs/steering，2026-12-03 读取）：项目级 `.kiro/steering/` 与全局 `~/.kiro/steering/` 分开存放，冲突时项目级优先；“Generate Steering Docs” 生成 product.md、tech.md、structure.md，默认每次都加载；加载方式有 always、fileMatch、manual、auto 四种。
- Trellis 初始化（packages/cli/src/commands/init.ts，f089cb3）：init 只建空的规范目录，另建一个引导任务 `00-bootstrap-guidelines`，由 AI 在对话中完成：先从已有的约定文件（CLAUDE.md、AGENTS.md、.cursorrules、CONTRIBUTING.md、.editorconfig 等）导入；再扫代码，每种约定找 2–3 个真实例子并写真实路径；只写代码实际怎么做，不写理想做法。
- spec-kit constitution（templates/constitution-template.md，451edb8）：项目原则由用户输入交互生成，只有项目级。
- 宿主 hook 在本地 Mac 运行，当前目录为 `~/Workspace/my-project`（无 `.fstar/`），看不到远程项目。

## 已确认结论

### 议程

- C-001 探讨按 8 个议题顺序进行：0 目标与边界 → 1 核心阶段 → 2 模式 → 3 产物与沟通时点 → 4 控制机制 → 5 附属能力 → 6 知识沉淀 → 7 迁移、兼容与发版（C-037 将议题 6 改为“知识沉淀与能力生成”，C-059 在 6 与 7 之间加入 6.5“现有内核功能盘点”）。全部议题定完才进入 plan，子任务在 plan 时拆。依据：“先定每个阶段聊的重点内容，注意顺序与时机”；“我们聊完我理解是在 plan的时候才会创建那些子任务”；对议程回复“好”。
- C-002 整体改完一次发版，不分期发布。依据：“我是想整体改完然后一块发个版”。

### 议题 0：目标与边界

- C-003 总原则：阶段由脚本推进，闸门由脚本检查，AI 只负责写内容和对话；AI 不按顺序走时由脚本拒绝。依据：“我想将这种核心阶段流程能够脚本去推而不是ai”。
- C-004 不做：外层编排脚本（如 `claude -p` 逐阶段调用）、新增宿主、更换技术栈、图形界面。依据：“1、同意”。
- C-005 兼容：已归档任务只读不迁移；活跃任务经 `fstar migrate` 迁移，保留快照可回滚；旧扩展包授权不保留。依据：“2、可以”。
- C-006（已由 C-159 修订）版本 1.0.0，按破坏性变更处理。依据：“3、确认”。
- C-027 “轻”与 C-003“脚本推、不靠 AI”并列为两条核心原则；不怕打乱现有结构，以轻为改造目标。依据：“我们就是要以轻也为核心改造目标”；“1、可以”。

### 议题 1：核心阶段

- C-007 五个阶段，按顺序：澄清 `clarify` → 计划 `plan` → 执行 `work` → 验收 `accept` → 归档 `archive`。依据：对五阶段回复“可以”；对名称回复“clarify 可以”。
- C-008 阶段定义固定，内核只实现这一套状态机；模式是配置，决定走哪些阶段、每个阶段产出什么、确认点有几个。能否跳过阶段由模式配置决定，AI 不能自行跳过；阶段顺序不能调换。依据：用户问“会根据不同的模式场景每个阶段会不同吗”，结论随议题 1 一并确认。
- C-009 检查不是阶段，在执行阶段内部；最终检查通过是离开执行的条件。依据：“检查好像本来就不是单独一个阶段呀”。
- C-010 四条回退（replan / recheck / rework）合并为一个“退回”操作：从计划、执行、验收可退回到更早的任一阶段，需原因和用户明确同意；退回到哪个阶段，从该阶段起已确认的产物和证据标为过期。从归档重新打开单独处理，只有用户能发起。依据：“2、可以”。
- C-011 旧阶段值对应：planning→clarify、in_progress→work、awaiting_acceptance→accept、completed→archive；迁移细节在议题 7。

### 议题 2：模式

- C-012 四种模式：
  - 讨论：只走澄清；不建任务；产出结论摘要，调研时写报告，可选存档。
  - 快速：澄清 → 执行 → 验收；不建任务；在对话中说清目标和验收条件。
  - 修复：澄清 → 执行 → 验收 → 归档；建任务；澄清阶段产出复现步骤、根因、回归测试要求。
  - 完整：五个阶段全走；建任务；澄清阶段产出 clarify.md 与验收标准，需要时加 design.md（design.md 部分已由 C-026 替代；文件结构已由 C-028 替代）。
  深度、调研不单设模式，编排和多代理属于执行方式（议题 5）。依据：“1、可以”。
- C-013 修复模式固定跳过计划阶段；找到根因后改动变大，升级为完整模式。依据：“2、可以”。
- C-014 模式由 AI 选择，拿不准时问用户。依据：“我认为这个AI来选择就好了或者ai不确定可以访问下用户选哪种”。
- C-015 中途只允许升级，需用户同意，已定结论带入新模式；建任务后不能降级为不建任务的模式，不做了就丢弃。依据：“4、可以”。
- C-016 会话级状态：每个会话一个运行时文件，记录当前模式、阶段和关键确认；只由 fstar 命令写入，AI 不直接改；不进 git；会话结束作废，升级为建任务的模式时转入 task.json；沿用现有按会话存储的机制（`src/fstar/core/store.py:1077`、`:1131`）。依据：“3、可以”。

### 议题 3：产物与沟通时点

- C-017 产物文件归 AI 写、AI 和脚本读；fstar 只规定脚本必须读得懂的最小结构，其余由 AI 决定。用户只在对话中看要点、做确认。依据：“我只看ai在会话中列给我的内容，很少去看文件内容……文件的标准就让ai来走就行”；“这个文件我理解当时也就是给ai看的”。
- C-018 用户确认时脚本记录当时文件内容的指纹；文件改动后该确认自动失效，AI 须在对话中重新确认改动部分。依据：“4、可以”。
- C-019 文件与对话的语言跟随用户使用的语言。依据：“语言的敲定我觉得需结合用户使用的语言是什么对应就是什么”。
- C-020 验收标准每条写成“一句结果 + 一条命令”；命令由脚本执行，退出码为 0 即通过，与语言和构建工具无关（如 Java 项目写单测，用 `mvn -Dtest=…` 或 `gradlew test --tests …` 运行）。无法写成命令的条目标为“由用户判断”，验收时在对话中列给用户。验收标准和命令在澄清结束时由用户在对话中确认，之后改动则确认失效。依据：“行可以”。
- C-021 独立审查只在完整模式最后做一次，看 diff 是否符合需求、有无多改、测试是否被削弱；快速与修复模式不派。依据：“2、可以”。
- C-022 取消每轮检查报告与证据条目快照，只保留最后一次命令结果与审查结论，写入 walkthrough。依据：“3、可以”。
- C-023 各模式验证方式：快速＝脚本跑验收命令，结果在对话中报告；修复＝验收命令 + 回归测试先红后绿（脚本执行）；完整＝验收命令 + 一次独立审查 + walkthrough。依据：随 C-020–C-022 提出。
- C-024 完整模式最后的独立审查可直接修机械问题（lint、类型、import 等），设计或判断问题只报告、交回主会话；审查后脚本重跑验收命令。依据：“1、可以”。
- C-025 各模式在对话中的确认时点：
  - 讨论：结束时给结论摘要，问是否存档（告知）。
  - 快速：动手前确认目标、验收标准与命令；做完后确认命令结果与“由用户判断”条目。
  - 修复：澄清结束确认复现步骤、根因、修复思路、回归测试命令；做完后确认先红后绿与验收命令结果；归档时确认或跳过教训沉淀。
  - 完整：澄清结束确认需求要点、验收标准与命令；计划结束确认方案要点、步骤、子任务拆分；执行中只告知进度，计划要改时提出退回；做完后确认验收命令结果、审查结论、“由用户判断”条目；归档时逐条确认或跳过知识候选。
  验收标准与计划分属两个阶段，各确认一次，不合并。依据：“2、可以”。
- C-026 design.md 从澄清阶段移到计划阶段，与 plan.md 一起在计划结束时确认；澄清只定做什么、做到什么程度。依据：“3、可以”。

- C-028 任务目录：
  - `task.json`：状态，由脚本维护。
  - `prd.md`：目标、范围、结论，含固定格式的“验收标准”一节；澄清结束时必写。修复模式写复现步骤、根因与回归测试。
  - `design.md`：技术方案，计划阶段按需。
  - `plan.md`：步骤清单，每段结尾一条验证命令，计划阶段按需。
  - `walkthrough.md`：完整模式做完后必写。
  取消 `clarify.md`（不保留讨论过程，对话即记录）、`criteria.md`（并入 prd.md）、`checks/` 目录、单独的 `research.md`。确认指纹按章节记录，改验收标准一节才需重新确认。快速与讨论模式不写文件。依据：“2、可以”。
- C-029 主文档名 `prd.md`。依据：“3、可以”。
- C-030 本次重构的 `clarify.md` 继续记录到议题 7 结束，进入计划阶段时压缩为新格式的 `prd.md`。依据：“4、可以”。
- C-031 walkthrough.md 保留并做轻：只写改了什么（文件与提交）、验证结果、遗留问题三节；验证结果（验收命令输出、审查结论）由脚本自动写入，AI 只写改动与遗留问题；只有完整模式必写，修复模式的结果写在 prd.md。主要读者是后续任务、归档 learn 与恢复工作时的 AI。依据：“行可以”。

- C-032 取消 walkthrough.md：改了什么看 git 提交；验收结果由脚本记入 task.json；执行中发现的情况与遗留问题写入 prd.md 末尾“执行记录”一节，该节可随时追加，不参与确认指纹；归档条件改为验收已完成。C-028、C-031 中 walkthrough 相关内容由本条替代。依据：“1、可以”。
- C-033 执行阶段结束前加一步“提交计划一次确认”：AI 列出提交分组，用户确认一次后提交；不认识的改动单独列出，不擅自提交。借鉴 Trellis 3.4。依据：“2、可以”。

议题 3 结束。

### 议题 4：控制机制

- C-035 Stop 采用方案 B：执行阶段每次回合结束用 systemMessage 给用户显示一行真实状态（验收几条通过、最后一次运行后是否有改动），不拦截 AI；进入验收的命令自行重跑验收命令。依据：“B”。
- C-036 资源安全作为常驻安全底线，所有模式生效：不设子 agent 并发上限；派发前检查可用内存，阈值按用户电脑总内存计算，低于阈值时 PreToolUse 拒绝派发并说明原因；禁止子 agent 再派子 agent，改为脚本拦截（需实测 hook 能否区分主会话与子 agent）；验收命令带超时，能否限制单进程内存需按平台实测；派发超时或进程被杀记入 task.json。依据：“1、可以”；“默认并发上限不要做控制我觉得可以控制共用内存阈值 可以根据用户电脑本身内存来计算”。
- C-039 各阶段出口由脚本检查，不满足就拒绝切换：离开澄清需 prd.md 验收标准一节有用户确认且指纹一致；离开计划需模式要求的 plan.md/design.md 有用户确认；离开执行需脚本跑全部验收命令通过，完整模式另需审查结论，通过后列提交计划由用户确认一次；离开验收需用户验收确认；离开归档需知识候选已处理或明确跳过。依据：“1、可以”。
- C-040 拦截范围：未记录模式时拒绝 Edit/Write；澄清与计划阶段拒绝修改任务目录以外的文件、拒绝派发实施；Bash 写文件的漏洞在离开这两个阶段时用 `git status` 检查补上。依据：“2、可以”。
- C-041 内存阈值：可用内存低于总内存 15% 时拒绝派发，最低按 2GB 计。依据：“5、可以”。
- C-042 注入统一格式：给模型的注入用 `<fstar-state mode=… phase=… task=…>` 包裹，字段固定顺序（confirm / status / allowed / exit / next / manual），一行一个字段，值为中文短语；普通每轮为单行短式。依据：“1、可以”。
- C-043 hook 瘦身为 5 个：`session-context`（SessionStart）、`prompt-context`（UserPromptSubmit）、`pre-tool`（PreToolUse，合并原 worker-context 与 edit-gate，按工具名分发）、`worker-result`（SubagentStop）、`turn-end`（Stop）。删除 `doc-change`，确认失效改为离开阶段时比对指纹。依据：“hook 如果能保证瘦身 不影响现阶段流程就可以”。
- C-044 用户可见状态行只显示模式、阶段与一行状态摘要，不显示分支名、worktree 或路径（这些在 task.json 中可查）。依据：“标识后面的像分支名 然后woktree 这些 不都可以在 task.json 不都体现了嘛我不想在这个上面体现”。
- C-045 议题 4 在收尾前补两块：状态机与命令行、异常路径。依据：“2、可以”。
- C-046 探讨阶段的体验规则、无任务模式的落地细节、角色是否收缩，并入议题 5。依据：“3、可以”。
- C-047（`mode.json` 位置已由 C-076 修订）状态存储：建任务的模式存 `task.json`（mode、phase、每次确认的项目/用户原话/时间/章节指纹、验收命令结果）；不建任务的模式存项目级 `.fstar/runtime/mode.json`，不绑定会话 ID，`/clear` 后仍在；同项目多会话时后写覆盖先写。依据：“1、可以”。
- C-048 命令：`fstar mode <模式>`（新增）、`fstar confirm <项>`（统一记录用户确认与原话、指纹）、`fstar next`（进入下一阶段前跑出口检查）、`fstar return <阶段>`（合并 replan/rework/recheck，需原因与用户确认）、`fstar verify`（新增，跑全部验收命令并记录）、`fstar accept`（已有）；子任务、drop、archive 沿用现有命令并加阶段限制。防绕过：确认须带用户原话并记录时间与指纹，每次确认给用户一行提示，完整模式审查核对确认记录；脚本无法分辨 AI 编造的原话，此限制明确承认。依据：“2、可以”。
- C-049 异常路径：验收失败回执行继续改，同一条目连续两次无进展转 fstar-debug；离开阶段时工作区有任务目录外改动则拒绝并列出文件，由用户决定；不做了用 drop，可 revive；状态文件损坏报明确错误、不自动修，用 `fstar doctor` 诊断；hook 未安装或失败时降级为只走命令行并告知用户；宿主缺某个 hook 时只降级那一块；验收命令超时按失败记录；内存不足拒绝派发；多任务时以最后 start 的为当前任务。依据：“3、可以”。
- C-050 状态行与注入中，fstar 后面跟的模式与阶段一律用英文标识。依据：“fstar 后面跟 模式 当前状态 都用英文标识”。
- C-051 模式英文名：讨论 `discuss`、快速 `quick`、修复 `fix`、完整 `full`；阶段沿用 `clarify` / `plan` / `work` / `accept` / `archive`。只有模式与阶段用英文，状态摘要跟随用户语言。依据：“1、可以”；“2、对”。
- C-052 状态行格式 `⏺ fstar · <mode> · <phase> · <摘要>`。摘要由脚本从 task.json 或 mode.json 算出，不超过 20 字，只说卡在哪、差什么：clarify 显示缺哪个确认；plan 显示计划是否获批；work 显示验收通过几条；accept 显示是否有需用户判断的条目；archive 显示知识候选剩几条。特殊情况：未选模式、已拦截、改动后未重跑、hook 降级各有固定写法。依据：“1、可以”。

议题 4 结束。

### 议题 5：附属能力

- C-053 议题 5 按六个小项依次讨论：5.1 角色与技能收缩；5.2 挂载机制与扩展口；5.3 插件；5.4 给 AI 的说明（命令清单、CLAUDE.md/AGENTS.md 受管指针块）；5.5 澄清阶段体验规则；5.6 本地会话对应远程项目。依据：“1、可以”。
- C-054 产品代码由谁写：quick、fix 及无并行需求的 full 由主 agent 直接实现；大任务有并行场景时派 implement 子 agent。需同步修改用户级强制规则 `fstar-workflow-first.md` 中“主 agent 永不写产品代码”一条（议题 6/7 处理）。依据：“如果是快速或者普通的模式我们用主agent来实现没问题，那么想大的任务实施有并行的场景我们用子agent”。
- 背景：现有 steward/editor/learn 等角色的设计初衷是主 agent 只负责对话、不被打断，其余操作交给子 agent。依据：“当时出了这么多agent主要就是想围绕着主agent对话交流不打断，其余操作都交由子agent来处理”。
- C-055 是否放后台按耗时决定，不按操作类型：几秒能完成的（写文档、建任务、切阶段、记录确认）由主 agent 直接做；耗时长或读取量大的（调研、并行实施、最终审查）放后台；只是跑命令的用宿主后台命令，不派子 agent。依据：“1、可以”。
- C-056 角色由 6 个减为 3 个：删除 fstar-steward、fstar-editor、fstar-learn；保留 fstar-research（后台调研）、fstar-check（full 模式最终审查）、fstar-implement（仅并行实施）。依据：“2、可以”。
- C-057（数量已由 C-071 修订为 5 个）技能由 10 个减为 4 个：fstar-clarify、fstar-plan、fstar-work（合并 execute、check、debug 的内容）、fstar-archive（合并 archive、learn）。fstar-init、fstar-help、fstar-continue 改为命令、命令清单与注入；fstar-debug 的内容并入 fix 模式与异常路径。每个技能控制在 3KB 以内。阶段名与技能名保持对应，阶段名维持 `work`。依据：“1、可以”（去掉 debug）；“那还是work 吧”。
- C-058 research 的网页能力使用宿主工具（WebFetch、WebSearch），浏览器等更重的能力走插件，fstar 不自行实现；角色卡显式声明工具，写入限于任务目录，越界由 pre-tool 拦截；保留证据分级，网页内容按数据处理。依据：“3、行可以”。
- C-059 新增议题 6.5“现有内核功能盘点”，放在议题 6 与议题 7 之间：worktree 共享数据、跨项目主子任务、租约、事件日志、统一验收、分支绑定等逐项判断保留、简化或删除。依据：“2、行”。

5.1 结束。

- C-060（已由 C-165 替代） 挂载声明：能力文件开头配置中写 `fstar-phases: <阶段>` 声明挂在哪些阶段；宿主会忽略不认识的字段。挂了的能力只在对应阶段提示与允许派发；不挂的 fstar 不提示、不限制。无论是否挂载，clarify/plan 阶段改产品代码一律被 pre-tool 拦截。依据：“3、可以”。
- C-061（已由 C-165 替代） 挂载不强制：会改文件或数据的 agent 建议挂；只读 agent 与 skill 不必挂。fstar-implement 挂 work；fstar-research、fstar-check 为只读，仍写上挂载以便按阶段提示。能力生成时，会改动的 agent 自动加挂载。依据：“你觉得挂好还是不挂好 听从你的建议”。
- C-062 能力存放于宿主原生的项目级或用户级目录（如 `.claude/agents/`、`~/.claude/agents/`），fstar 不另建目录，只读取 fstar-phases 字段。依据：“2、可以”。
- C-063 项目级出口检查：在项目配置中为某个阶段列出检查命令，离开该阶段前由 `fstar next` 执行，退出码为 0 才放行；对项目内所有任务生效，与只管单个任务的验收标准区分。配置文件格式在实现时按内核解析能力确定。依据：“可以”。

5.2 结束。

- C-064 插件做三件事：只读检测工具是否安装；按阶段在注入中给出使用提示；可选地提供给验收或出口检查使用的命令。插件本身不干活。依据：“1、可以”。
- C-065 插件存放于 fstar 自己的目录：用户级 `~/.fstar/plugins/`、项目级 `.fstar/plugins/`（宿主不扫描插件）。依据：“3、可以只要ai能读到就行”。
- C-066（随附 skills/、agents/ 已由 C-166 删除）插件结构：一个目录，主文件 `PLUGIN.md`（开头配置 name、description、detect、fstar-phases，正文按阶段分节，进入某阶段只注入对应一节）；可选 `scripts/`、`skills/`、`agents/`，随附的 skill 与 agent 安装时复制到宿主目录。与 Claude Code 自身的“插件”区分命名。依据：“1、可以”。
- C-067（“自带插件可为内核 Python 包”已由 C-164 作废）用户插件可以带脚本：脚本放 `scripts/`，一律以独立进程运行，fstar 不导入插件代码；首次启用列出要运行的脚本由用户确认并记录指纹，脚本改动后需重新确认；运行加超时，失败降级不阻塞。fstar 自带插件可以是内核中的 Python 包。替代此前“用户插件只能是声明文件”的提议。依据：“这个不一定吧”；“2、可以”。
- 待定：哪些工具做成 fstar 自带插件，稍后讨论。依据：“4、这个我们稍后再讨论”。
- C-068 新增技能 `fstar-create`，引导用户制作规则、skill、agent、插件：先判断该做成哪种（短约束→规则；多步流程→skill；需隔离上下文、限制工具或并行→agent；接入外部工具→插件）；一次问一个问题，代码与现有配置能回答的不问；按格式生成文件，重点写准 description，会改动的 agent 自动加 fstar-phases；在对话中列出用途、存放位置、挂载阶段，用户确认后写入，插件脚本按 C-067 记录指纹；生成后给示例请求验证宿主能否选中。用 skill 而非 agent，因为过程需与用户来回确认。依据：“1、可以”；“2、可以”。
- C-069 用户主动制作与议题 6 归档时的能力生成提议共用 fstar-create，只是发起方不同。依据：“3、可以”。
- C-070 fstar-create 自行完成全部制作，不依赖或转交 skill-creator 等外部技能。依据：“直接交给fstar-create 就好了”。
- C-071 技能总数为 5 个：fstar-clarify、fstar-plan、fstar-work、fstar-archive、fstar-create。修订 C-057 的数量。

5.3 结束。

- C-072 命令清单：只收 AI 会用的命令（mode、confirm、next、return、verify、accept、建任务与子任务、state show、drop、archive），每条一行写用途、可用阶段与前提；从 CLI 参数定义自动生成，测试校验与实际命令一致；随 fstar 安装（如 `~/.fstar/commands.md`）；不注入，会话开始只给路径。依据：“1、可以”。
- C-073 受管块：项目级 `CLAUDE.md` / `AGENTS.md` 中写入 `<!-- fstar:begin -->…<!-- fstar:end -->` 三行（说明使用 fstar、查看状态命令、命令清单路径、未见 `<fstar-state>` 时提示 hook 未生效）；init 时写入，uninstall 只删块内，块外不动；直接写文字，不依赖 `@` 导入。依据：“2、可以”。
- C-074 用 C-073 的受管块替换现有经 Magpie 共享指令写入的“fstar workflow entry”段落。依据：“3、可以”。

5.4 结束。

- C-075 三种存放模式（project-shared、project-local、user-directory）保持原样；user-directory 是否简化放入议题 6.5。依据：“1、行”。
- C-076 存放规则：项目数据放数据根目录（任务与 prd/plan 在 `tasks/`，规范在 `specs/`，项目级插件在 `plugins/`，出口检查在 `config.yaml`）；本机运行状态放用户级运行时目录 `~/.fstar/runtime/projects/<编号>/`（会话指针、锁、写入中间状态，以及不建任务时的 `mode.json`）。数据根随存放模式变化；运行状态永不进仓库，删除只丢失进行中的状态。依据：“行 可以 你觉得怎么好更明确以及结构定位更好就放哪”。
- C-077 澄清阶段体验规则（写入 fstar-clarify）：1 话题多时先定议程，按依赖排序，用户确认后逐个讨论，中途冒出的后续话题记入对应议题不展开；2 每轮最多 3–4 个待定点，各附推荐答案；3 代码、文档、成熟工作流能回答的先自查，对比业界做法注明出处；4 用户提问时先回答再推进；5 每个议题收尾给结论由用户确认，推翻须明确指出并回原议题改；6 离开澄清前列出已确认与待定两份清单。按模式适用：full 全部；discuss 话题多时用议程、结论在对话中；fix 不定议程、先讨论复现与根因；quick 只用一条消息说清目标与验收条件。依据：“1、可以”。
- C-078 离开澄清时由脚本检查 prd.md 的“待定”一节中没有阻塞问题，有则拒绝进入下一阶段。依据：“2、可以”。
- C-079 议程用命令记录，状态行显示议题进度（如 `⏺ fstar · full · clarify · 议题 5/8`），主线不依赖 AI 记忆。依据：“3、可以”。

5.5 结束。

- C-080 本地会话对应远程项目（ssh 远程执行）不在本次重构范围内：本次会话的用法是特例，正常使用时会话与项目在同一台机器上。5.6 取消。依据：“这个场景你不用考虑 现在只是本次使用了这种特殊形式，正常的话不会这样的 可以先不用考虑 远程ssh 这个场景”。

议题 5 结束。

### 议题 6：知识沉淀与能力生成

- C-081 议题 6 分四个小项：6.1 知识分几类、放在哪；6.2 什么时候沉淀；6.3 质量门；6.4 能力生成与存量清理。依据：“1、可以”。
- C-082 取消 fstar 自己的记忆类型：记忆使用当前宿主 agent 自带的记忆能力；fstar 只保留规则与知识库（规范）。依据：“2、可以”；“记忆这个使用什么agent就使用对应的记忆能力，我们fstar 只保留知识库、规则”。
- C-083 知识与规则的语言跟随用户语言，替代 knowledge-format.md 中“规则与记忆一律英文”。依据：“4、可以”。
- C-084 用户级规则与知识库须可迁移到其他机器使用；知识库内容可用 Obsidian 查看；需提供命令把知识库打包导出并在新机器上导入，支持压缩包或 GitHub 形式。规则与知识库的组织见 C-086。依据：“用户级的规则和知识库即便你是换到别的机器上同样也可以使用……知识库里维护的内容我觉得可以使用obsidian去看的……需要有一个命令可以将这个知识库如果安装到别的机器上可以帮助其放到我们新的机器上不论是压缩包还是github形式”。
- C-085 规则开头配置改为 `trigger`（always 会话开始注入全文 / auto 只注入描述、匹配时读全文 / path 操作匹配文件时注入 / manual 只在点名时用）、`description`（auto 必填）、`paths`（path 必填）、`source`（可选），替代 strength 等字段。依据：“1、可以”。
- C-086 用户级规则与知识放在同一个库 `~/.fstar/`，分 `rules/`（短约束）与 `knowledge/`（较长文档，默认 auto）两个文件夹，格式统一，可通过改 trigger 互相升级；`runtime/` 不属于库。依据：“2、可以”。
- C-087 支持 Obsidian 的 `[[双链]]`。依据：“3、最好支持”。
- C-088 提供知识库迁移命令，支持压缩包导出导入与 git 仓库同步；导入冲突时列出冲突由用户决定，不直接覆盖；命令名取易懂的名字。依据：“4、可以 命令名字 可以取个 易懂的”。
- C-089 落这些内容的目的是让 AI 能读到；设计以 AI 能可靠读取为准。依据：“需要特别注意的是落这些的目的是为了让ai能够读到”。
- C-090 知识库迁移命令：`fstar export <文件>`（打包用户库，不含 runtime/）、`fstar import <压缩包或仓库地址>`（导入，冲突由用户决定）、`fstar sync`（用户库为 git 仓库时推送或拉取）。依据：“3、可以”。
- 背景：fstar-learn 原设计为后台 agent，从对话中自动识别意图并沉淀，以免打断主对话。实际问题：落下的规则质量低；意图识别不准；放项目级还是用户级判断不稳。依据：“之前之所以加这个agent主要是为了……但是真实场景下来落的规则的质量特别低而且意图识别也不准，不知道哪个放在项目级哪个放在用户级上也不稳”。
- 待议：项目专属规则与不同编程语言的规则如何安放；按阶段、agent 等维度控制加载以节省上下文。依据：“我是怕 每个项目下都有自己专属的规则且如果不同的项目使用的语言不通那怎么办”；“看看能用什么规则或者结构能够控制到什么阶段读什么规则什么agent读哪些”。
- C-091 规则按管辖范围安放：只对某项目的放项目级 `<数据根>/rules/`（格式同用户库）；对某种编程语言的放用户级并用 `paths` 限定文件类型；对所有项目的放用户级不加限定；较长的语言规范做成 skill。替代此前“不设项目级规则”的提议。依据：“1、可以”。
- C-092 加载控制只用四个字段：`trigger`、`paths`、`phases`、`agents`，未写表示不限制。主对话只加载当前阶段的 always 全文与 auto 描述；子 agent 由 pre-tool 只注入挂给它的规则；超预算时降级为“路径+描述”并在状态行提示。`trigger: path` 依赖宿主在工具调用前注入上下文，待核实。依据：“2、可以”。
- C-093 知识沉淀改为两步：对话中只在用户明确表达长期意图或纠正 AI 时，由主 agent 用一条命令记一行候选（原话与当时在做什么），不确定就不记，不派子 agent；归档时统一提炼，每条给出类型、层级、trigger、正文提案，优先更新已有条目，用户在对话中一次确认整批。不再自动识别与后台写入。依据：“3、可以”。
- C-094 层级判断按固定规则：默认项目级；用户说过“所有项目”或同一候选在两个以上项目出现才提议用户级；语言相关放用户级加 paths；拿不准问用户一个问题。依据：“4、可以”。

- C-095 skill/agent 的提炼：建任务时由 AI 打类别标签（优先复用已有标签）；归档时脚本按标签计数，同类任务归档 3 次以上且无现成能力覆盖时，由 AI 阅读同类任务判断是否有共同流程并提议生成；用户也可随时用 fstar-create 主动发起。参考数据为实际记录：同类任务的 prd.md/plan.md、task.json 中通过的验收命令、候选与纠正记录、git 改动文件（用于 paths），可选的会话记录搜索。默认做成 skill，满足隔离上下文、限制工具或并行条件才做 agent。pre-tool 统计能力使用次数，长期未用者在归档时提议停用。依据：“1、可以”。
- C-096 规则字段由脚本识别：always、path+paths、phases、agents 均由脚本匹配；只有 auto 由 AI 根据描述判断是否读取全文。AI 只负责写对字段，fstar-create 与 fstar-archive 中放字段说明表；写入时脚本校验，字段值不合法则拒绝并说明原因（不静默丢弃）。依据：“2、可以”。
- C-097 候选记录在用户库 `~/.fstar/inbox/`：按项目分文件，另有 `_all.md` 存“所有项目”类候选；每条一行（日期、任务、原话、场景）；用 `fstar note "<原话>"` 写入；随 export 迁移，不进项目仓库；归档时读取并删除已处理的条目；超过 10 条时状态行提示待整理。依据：“3、行”。

6.1、6.2 结束。

- C-098（长度上限已由 C-174 替代）质量门的脚本检查（不通过即拒绝写入并说明原因）：字段合法（trigger 取值、auto 须有 description、path 须有 paths、phases/agents 只能填已有名称）；有来源（source 为用户原话或具体任务记录）；长度（规则正文不超过 500 字符、description 不超过 200 字符、知识单篇不超过 8KB，超出拆分或改做 skill）；不重复（与已有条目比对，相似则提示改为更新）。依据：“1、行”。
- C-099 always 规则合计不能超过注入预算，超出时拒绝新增，提示降级已有规则或改为 auto。依据：“2、可以”。
- C-100 由 AI 在提案中说明、用户判断：能执行（写成做什么/不做什么）、description 写清用途、冲突时列出两条原文请用户选择（不自行合并）、按 C-094 说明层级。归档时在对话中列出整批提案（类型、层级、trigger、来源，以及跳过的条目和原因），用户一次确认，可逐条改、删；未通过脚本检查的条目只在末尾注明数量。依据：“3、行”。

6.3 结束。

- C-101 删除 `.fstar/specs/backend/`、`frontend/` 下 13 个空模板文件。背景：沿用自 Trellis，按包与代码层划分规范目录；新设计中代码范围用 `paths`、阶段用 `phases`、角色用 `agents` 表达，不再需要按目录划分。依据：“如果你觉得没有用就删掉吧”。
- C-102 用户级规则用转换命令逐条转为新格式，与新设计冲突的一并改写；全局 CLAUDE.md 只给建议（原文、冲突原因、建议改法），由用户决定是否修改。依据：“3、可以”。
- C-103 存量清理（项目规范、用户规则、全局 CLAUDE.md 建议）纳入本次 1.0 重构范围，在实施阶段于用户本地机器进行。依据：“4、可以”。
- 待议：guides 文档中哪些应提炼为 skill；状态行显示本次加载的规则、知识数量与使用的 skill。依据：“这些都只是规则而已，我觉得你是不是要区分下什么内容能提炼skill呀”；“能不能有标识注入了多少数量个规则呢……或者能不能标识出来使用了哪些skill，主要的目的就是让用户知道”。
- C-104 内容分类标准：一两句话、随时要遵守的为规则；需要时查阅、无固定步骤的为知识；遇到某类事要按顺序做几步并有固定产出的为 skill。guides/ 四篇的处理方案（defect-report-verification、impact-check、cross-layer 做成 skill；code-reuse 拆为一条 work 阶段规则加一篇知识）仅为示例，在实施阶段按此标准正式处理。依据：“可以，这个目前你只是给个例子是吧不是要真的处理”。
- C-105 全局 CLAUDE.md 中与 fstar 相关的内容只保留一段固定长度的 fstar 指引，fstar 的规则与规范全部放在用户库，不往 CLAUDE.md 追加；对现有内容的修改建议只在 1.0 迁移时给出一次。依据：“你如果按照如上面格式那么 后续不会越来越多吗我理解 CLAUDE.md 只会放fstar 工作流的指引或者fstar工作流相关的一些规范事项”。
- C-106 会话开始显示本次加载的规则与知识数量；一轮结束时仅在本轮用到时显示使用的 skill、读取的规则与知识、派发的 agent。由脚本从注入内容与 pre-tool 记录统计，不由 AI 自报。格式采用结构化的分组列表（参照用户给出的 “Sources:” 样式）。SessionStart 与 Stop 上 systemMessage 是否显示需实测。依据：“3、可以，格式可以再结构化些”。
- C-107 fstar 提供一份操作手册，随 fstar 安装：命令、阶段、规则与知识的写法、字段含义等集中在手册里；全局与项目级 CLAUDE.md / AGENTS.md 的受管块只放手册目录与路径，不放规则正文。AI 是否会按目录去读手册需实测，实测结果决定受管块里放多少内容。C-072 的命令清单并入手册。依据：“fstar要出个类似操作手册，claude.md 只放目录，不过读不读需要实测”。
- C-108 Loaded / Used 显示格式以实现方便为主，按实测结果确定（多行分组列表或压缩为一行）。依据：“这个我觉得需要实测下定……实际也要以实现方便为主，按照你的建议来”。

### 实测清单

实施阶段开始前在用户本地机器上实测，结果决定对应设计的最终形态：

- T-001 Claude Code 执行 `/clear` 后会话 ID 是否变化（影响 C-016、C-047）。
- T-002 SessionStart 与 Stop 的 `systemMessage` 是否显示给用户、能否多行（影响 C-052、C-106、C-108）。
- T-003 UserPromptSubmit 的 additionalContext 是否在会话中显示给用户（影响 C-042 的“每轮一行”）。
- T-004 PreToolUse 能否向主对话注入上下文，决定 `trigger: path` 的实现方式（影响 C-092）。
- T-005 AI 是否会按 CLAUDE.md 受管块里的目录去读操作手册（影响 C-073、C-107）。
- T-006 Codex 的 hook 是否支持拒绝工具调用与 Stop，是否有限制子 agent 嵌套的开关（影响 C-036、C-043）。
- T-007 macOS 上能否可靠限制单个验收命令的内存（影响 C-036）。
- T-008 子 agent 调用 Edit/Write 时 PreToolUse 是否触发、能否按阶段拦截（影响 C-040、C-165）。
- T-009 如何可靠检测某个 MCP 服务或 skill 是否已安装，含经网关提供、名称带前缀的情况（影响 C-166）。
- T-010 宿主自动记忆的关闭开关能否只对单个项目生效；Codex 是否有自动记忆及其开关（影响 C-168）。Claude Code 部分已由文档确认可在项目设置中单独关闭；仍需实测写在 `.claude/settings.local.json`（不进仓库）是否生效，以及 Codex 的情况。

议题 6 结束。

### 议题 6.5：现有内核功能盘点

- C-109 保留：worktree 共享数据根、三种存放模式与 rebind、分支绑定（补改绑命令）、后续任务关联 origin（注入内容改为 prd.md 及其执行记录）。删除：扩展包与授权（extension 命令、grants）、doc-edit 与 editor 防覆盖、交付物登记 deliverables、schema 命令、review/correction/acceptance 三个命令（由 confirm、note、accept 承担）。依据：“1、可以”。
- C-110 简化：证据只记 verify 结果与确认指纹；派发记账只记派了哪个 agent 与结果摘要，由 worker-result 写入；事件日志只记阶段切换、确认、退回、验收；知识沉淀按议题 6 重写；resource-* 四个命令并入 install/update/doctor。租约（lease）删除，并行实施改为要求各子 agent 修改不同文件。依据：“2、按照你的建议”。
- C-111 顶层命令由 30 个收为约 15 个：工作流 mode、confirm、next、return、verify、accept、task、state、drop、archive；知识 note、export、import、sync；安装维护 init、install、update、uninstall、doctor、migrate、rebind、hook。依据：“4、可以”。
- 背景（跨项目）：用户最近遇到跨项目开发，想在主项目中描述需求、分别到对应项目实施；问题是各项目的 fstar 任务互不相连，到后续修改调试阶段出现断层，这个项目改这里、那个项目改那里。跨项目方案单独讨论。依据：“这个跨项目的我们可以单聊嘛……到了后续修改调试的阶段就会出现断层这个项目改这个那个项目改那个”。
- 背景（worktree 与 Herdr）：worktree 结合 git，用于同一项目的并行需求。用户的做法是主项目（master 分支）下用 Herdr 开 worktree 子文件夹，每个需求单独拉分支。Herdr 作为插件，向 AI 介绍如何稳定使用 Herdr；Herdr 的特点是可以跨会话开 agent，或与另一个窗口直接对话。依据：“herdr 我是想放在插件里的……主的就是master分支子的就是各个需求单拉的分支这样做法”。
- 待议：给 fstar 提 bug 的能力用脚本、skill 还是 agent。依据：“我想给fstar 搞一个如果在日常工作中发现fstar有问题了想要提bug……你看是脚本好呢还是skill还是 个agent”。
- C-112 跨项目改为“一个任务管多个仓库”：主项目任务的 task.json 声明 repos（名称、路径、分支）；只有一份 prd.md 与 plan.md；验收命令注明执行仓库；离开 work 时逐仓库检查 git status；一次验收覆盖所有仓库；用户级登记表（`~/.fstar/runtime/`）记录“仓库路径→主项目与任务”，在子项目开会话时注入该任务状态；子项目按 paths 加载各自规范。替代现有主任务+子任务的跨项目设计。依据：“1、可以是可以”。
- 待议（议题 6.5 内）：在子项目单独开会话、只调试子项目时，修改如何同步到对应任务；大任务在调试测试中发现问题时，修复任务挂在原任务下作为子任务还是单独建任务（用户倾向挂在原任务下），以及放在哪个阶段处理。依据：“如果在子项目单独开了个会话只调试子项目的内容这个场景会同步到对应的任务里嘛”；“我之前是希望在这个任务下的”。
- C-113 fstar 自身的 worktree 支持与 Herdr 分开：fstar 核心只管 git worktree（共享数据根、一个 worktree 对应一个任务、绑定分支），不依赖 Herdr；Herdr 作为独立的可选插件，只向 AI 介绍如何使用 Herdr，不使用 Herdr 的用户不受影响。依据：“我不想将fstar任务中 本身的worktree和herdr 中的worktree 模式放在一块，因为有些用户是不使用herdr 的”。
- C-114 提 bug：`fstar bug` 命令收集环境信息（版本、doctor 结果、当前模式与阶段、最近 hook 输出与报错，去除用户名与密钥）；`fstar-bug` skill 在对话中问清做了什么、期望什么、实际发生什么并写成报告；草稿存 `~/.fstar/inbox/bugs/`。依据：“3、行”。
- 待议：无法在本地使用 GitHub 的电脑如何提交 bug。依据：“有些公司电脑是不能在本地开github 的 只能手动提我希望有个模式就是可以将 提交的内容可以给用户列出来 让用户可以在浏览器上提也行”。
- C-115 在子项目开会话时，hook 按登记表找到对应任务并注入状态；AI 先问一句是否在处理该任务，是则改动、执行记录、验收都记到主项目任务上，否则在子项目按普通方式选模式。依据：“1、可以”。
- C-116 提 bug 自动判断提交方式：本机 gh 已登录时，展示完整内容经用户确认后用 `gh issue create` 提交；否则进入手动模式，报告存为 Markdown 文件并给出预填 title/body 的 GitHub 新建 issue 链接，正文过长时只预填标题。仓库增加 bug 模板 `.github/ISSUE_TEMPLATE/bug.md`；生成后先让用户查看完整内容（含脱敏结果）再决定是否提交。依据：“3、可以”。
- C-117 新增小议题 6.6“子任务与任务内修复”：大任务在调试测试或验收中发现问题（缺陷或需求变动）时如何处理；修复与变更子任务可以用什么模式、在哪些阶段可以创建；task.json 中与子任务相关的结构。用户指出这类子任务不一定是 fix 模式，测试时也可能出现需求变动。依据：“这个不一定只是fix模式我觉得也有可能在测试的时候出现需求变动呢……你定个小阶段我们专门聊这个场景同时可以定一下 任务里与子任务相关的结构”。
- C-118 删除统一验收（accept_unified），并入普通 accept；跨项目由 C-112 的单任务多仓库承担。依据：“1、可以”。

议题 6.5 结束。

### 议题 6.6：子任务与任务内修复

- C-119 6.6 按四项讨论：1 work/accept 阶段发现的问题分类与处理方式；2 子任务可用模式与可创建阶段，与“只能在 plan 拆子任务”的关系；3 父子任务关系（父任务验收是否等子任务、需求变动是否回写父任务 prd 与验收标准）；4 task.json 中 children、parent、origin、repos 的结构。依据：“2、可以”。
- 现有内核：子任务存于父任务目录 `subtasks/<名字>/`，父任务 `children` 列出名字（`src/fstar/core/tasks.py:276-278`、`:390-405`）；父任务须等所有子任务完成或丢弃才能验收（`:1003-1005`、`:1164-1165`）；父任务显示阶段取未丢弃子任务中最靠前的阶段（`:996-1001`）；origin 指向原任务，原任务归档时其后续任务移入 `subtasks/`（`:1797-1808`）。
- C-120 work/accept 阶段发现的问题分四类处理：缺陷（需求与验收标准不变，work 中直接修，accept 中小问题退回 work、需单独排查的建子任务）；需求变动（改验收标准须用户确认、原确认失效，小则退回 clarify，大则建子任务）；新增需求（同分支作为子任务，不同分支单独建任务并以 origin 关联，见 C-122、C-125）；归档后发现（单独建任务，origin 关联，归档任务只读）。子任务模式不限于 fix，排查缺陷用 fix，实施需求变动按大小用 quick 或 full。依据：“1、可以”。
- C-121 问题分类由 AI 先提出类型与处理方式，用户确认后再动手。依据：“3、可以”。
- C-122 不新增“需求”实体：顶层任务表示需求，一个功能分支（或一个 worktree）对应一个顶层任务；子任务是同一分支上的各项工作（最初实施、测试中发现的缺陷、需求变动、随同上线的新需求）。规则：同一分支上的工作都归到该分支的顶层任务下。依据：“1、可以”；用户原提议“只要是跟着这个需求一块上的都放到一个任务中……能不能根据分支来划分创建任务呢”。
- C-123 默认分支（main/master）上不按分支归并，每次单独判断。依据：“2、可以”。
- C-124 建任务时脚本检查当前分支：已有进行中的顶层任务则由 AI 提议作为其子任务，用户确认；没有则建新顶层任务并绑定分支。quick 与 discuss 不建任务，不受影响。依据：“3、可以”。
- C-125 新增需求：同分支作为子任务放进原任务；不同分支单独建顶层任务并以 origin 关联。修订 C-120。依据：“4、可以”。
- 现有 task.json：必需字段 26 个（`src/fstar/core/models.py:8-13`），可选字段 6 个（status、status_detail、work_items、next_step、deliverables、origin），meta 下有 disposition、git_binding、related_tasks、reminders、templates。
- C-126 task.json 精简为约 15 个字段：id、name、title、mode、phase、category、createdAt、completedAt、archivedAt、git（branch/base/worktree/commit）、repos（仅多仓库）、origin、confirmations（项目/原话/时间/章节指纹）、verify（验收命令结果）、review（full 审查结论）、agents（派发记录与结果摘要）、events（阶段切换、确认、退回、验收）、dropped。删除 lease、capabilities、extensions、deliverables、priority、creator、assignee、pr_url、notes、status_detail、work_items、next_step、meta、evidence。依据：“1、可以”。
- C-127 父子关系只以目录表示：子任务放在父任务的 `subtasks/` 下，删除 children 字段，不加 parent 字段；只允许一层嵌套；子任务继承父任务分支，自身不记 git；父任务须等所有子任务完成或丢弃才能验收；父任务归档时子任务一并归档。依据：“2、可以”。
- C-128 父任务显示自己的阶段，状态行另显示子任务进度（如 `⏺ fstar · full · accept · 子任务 1/2 未完成`），不再取子任务中最靠前的阶段。依据：“3、行”。
- 待议：用户自验收、提测到 test 环境、QA 测试三段中发现问题时的阶段切换；何时改父任务文档、何时建子任务；子任务目录结构；子任务改动影响原 PRD 时是否同步更新。子任务可用模式也一并重议。依据：“需求整体开发完了到了用户验收的阶段了用户验收完就停在那 合test环境待QA 测试……这些都好像还没聊”。
- C-129 accept 阶段不再细分为自验、待 QA 等步骤；用户自验、提测、QA 由用户自己掌控，fstar 只在用户明确确认验收通过后才允许离开 accept。依据：“这个我觉得你不用分，让用户自己做控制就行”。
- C-130 accept 阶段发现的缺陷（用户自验或 QA 提出）一律建修复子任务，父任务停在 accept 不退回 work；离开 accept 前须所有子任务完成，并重跑父任务验收命令与全部回归测试。依据：“可以是可以”。
- C-131 需求变动不建子任务：父任务用 `fstar return` 退回 clarify，修改 prd.md 的需求与验收标准，原确认作废，须用户重新确认后重新走 work 与 accept；修复中发现是需求问题时，修复子任务停下，改按需求变动处理。依据：“3、可以”。
- C-132 修复子任务目录：`subtasks/<名字>/` 下只有 task.json（mode 固定为 fix，无 git、repos、review）与 prd.md（问题与发现者、复现步骤、根因、修复思路、验收标准即回归测试命令、执行记录）；无 plan.md、design.md；阶段为 clarify → work → accept，归档随父任务。子任务不改父任务的需求与验收标准，完成时只在父任务 prd.md 的“执行记录”追加一行（问题、根因、子任务名）。依据：“4、可以”。
- 待议：plan 阶段拆出、可并行开发的子任务，与 accept 阶段的修复子任务如何区分。依据：“大型任务在plan阶段会自动派份一个个子任务这些子任务是可以并行开发，类似这种怎么跟开发完的这类区分呢”。
- 用户意见：plan.md 的定位为排期表，只负责划分任务、安排派发，划分出的每一项都是一个子任务；不写成带实现细节的步骤。需要逐一明确任务中每个文件的定位。依据：“我理想的 plan.md 不是这样的我理解他只负责划分任务去做派发而已是个类似排期表那种似的 划分出一个个任务出来，看来我们还要对task任务中的每个文件的定性需要聊下”。
- 调研（2026-12-03，服务器克隆源码）：spec-kit 用一个 tasks.md，每个任务一行（`[ID] [P?] [Story] 描述`，P 表示可并行即文件不同、无依赖，含具体文件路径），按阶段分组并设检查点，不为任务建目录；Superpowers 在计划文档中一节一个任务（文件、接口 Consumes/Produces、带验证命令的步骤），任务划分标准为“自带测试周期、审查者可单独否决”，独立子系统拆为独立计划；Trellis 只在交付物能单独规划、实施、检查、归档时建子任务，父任务负责原始需求、任务地图与跨子任务验收。
- C-133 计划拆出的项默认是 plan.md 中的任务项，不建目录；进度由脚本记录在父任务 task.json 中（并行项由 worker-result 记录，主 agent 做的项用命令标记）。替代此前“按 plan.md 自动建子任务、用 kind 区分”的提议。依据：“1、可以”。
- C-134 只有两种情况建子任务目录：能单独验收的交付物（沿用 Trellis 标准，有自己的 prd.md），以及 accept 阶段的修复子任务（C-132）。两者用 mode 区分（full / fix），不另设 kind 字段。依据：“2、可以”。
- C-135（格式已由 C-177 替代）plan.md 是排期表，格式为一张表：编号、内容、并行（P）、覆盖验收标准、文件范围、依赖、接口（可选，仅并行时填）。标 P 的项各派一个 fstar-implement，文件范围限制其可改文件，越界由 pre-tool 拒绝。离开 plan 时脚本检查每条验收标准至少被一项覆盖、编号存在、依赖无循环。依据：“3、可以”。
- C-136 文件名保持 plan.md。依据：“就plan.md”。
- C-137 任务文件定位：task.json 回答“现在到哪了”（模式、阶段、确认、验收结果、任务项进度），只由脚本写；prd.md 回答“做什么、做到什么程度”（需求、验收标准、执行记录），离开 clarify 时确认需求与验收标准两节；design.md 回答“怎么做”，按需，离开 plan 时确认；plan.md 回答“分几块、谁做、先后顺序”，按需，离开 plan 时确认。依据：“1、可以”。
- C-138（“类型”改为步骤注释中的字段，见 C-177）plan.md 排期表增加“类型”列（任务项 / 子任务，默认任务项）；离开 plan 时脚本按标为子任务的行建目录，用 full 模式；子任务 prd.md 写自己的需求与验收标准，父任务 prd.md 只保留跨子任务的整体验收标准；子任务从 clarify 开始，由用户确认其验收标准。依据：“2、行”。
- C-139 子任务创建时机：能单独验收的交付物在离开 plan 时按 plan.md 建；修复子任务在 accept 阶段建；work 阶段发现缺陷不建子任务，直接在父任务修。替代议题 4 中“子任务只能在 plan 阶段创建”。依据：“3、好”。

议题 6.6 结束。

### 议题 7：迁移、兼容与发版

- C-140 项目数据迁移：新 task.json 格式定为数据模式 2，扩展 `fstar migrate --to-schema 2`，沿用快照与回滚；已归档任务不迁移，新内核只读其名称、标题、分支、日期，供 task locate 与 origin 使用；升级前先用 0.14 归档已完成未归档的旧任务（antigravity-adoption、package-restructure）；本任务的 clarify.md 按 C-030 压缩为 prd.md。依据：“1、行”。
- C-141 用户级迁移：`fstar update` 检测到旧版本时先预览、经用户确认再迁移；删除旧角色（steward、editor、learn）与被合并的技能时只删 fstar 安装且未被修改的文件，改过的保留并告知；Magpie 中分发的旧技能沿用现有清理机制；替换 Magpie 共享指令中的旧 fstar 段落（C-074）；用户规则按 C-102 逐条转换；旧 `~/.fstar/memory/` 转为 inbox 候选（C-082、C-097）；全局 CLAUDE.md 只给建议；子 agent 嵌套开关先问再写入。依据：“2、可以”。
- C-142 测试：删除已删功能的测试（扩展包、租约、证据快照、跨项目主子任务等）；保留模块的测试保留；新功能补测试（阶段出口检查、拦截、注入预算、质量门、命令清单一致性）。发版门槛：全量回归通过，且实测清单 T-001–T-007 已在用户本机测完并写回对应设计。依据：“3、可以”。
- C-143 发版按 CONTRIBUTING：feat/fstar-1-0-refactor 经用户验收后合入 main，拉 release/1.0.0，发布 npm；推送与发布由用户亲自确认并操作（需 OTP）；重写 README，另写 0.x 升级到 1.0 的迁移说明。依据：“4、可以”。

### 补记（此前已确认、未写入）

- C-144 注入预算不写死数字：每种状态只装当下要用的内容，单项低于宿主 10,000 字符上限并留余量，由测试守住，超出时降级为“路径+描述”并在状态行提示。会话开始（startup/clear/compact）与阶段切换时注入完整块；普通每轮只注入一行，只给模型；给用户的状态只在变化时出现。依据：“这个调整最优就行”；对三层注入回复“1、可以 2、可以”。
- C-145 子 agent 不能再派子 agent，用宿主开关 `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` 实现，替代 C-036 中“脚本拦截”的做法；该开关为全局设置，安装时先问用户。依据：“我想要的就是 子agent 就不能再派子agent的 只能有主agent去派遣”。

- C-159 本次重构不发 1.0.0，仍按 0.x 发版（下一个次版本，即 0.15.0），作为破坏性变更在迁移说明中写明；用户整体试用、测试后，准备对外宣传时再另定 1.0.0。修订 C-006、C-143 中的版本号。任务名 fstar-1-0-refactor 与分支名保持不变。依据：“版本先不要定为1.0.0 还是按照 0.** 定 因为我想你改完整体我再使用使用测测 等我正式想对外宣传使用再定 1.0.0”。
- C-160 整体改完后重写 README：完整介绍 fstar 工作流（核心原则、阶段、模式、任务结构、验证、附属能力、知识沉淀、命令），并新增“让 AI 安装”的方式。依据：“你再排个整体改完 将项目里readme 文件将fstar工作流整体好好介绍下，然后再补个ai安装的方式”。

- C-161 prd.md（需求 R1–R10、验收标准 A-001–A-038）经用户确认，澄清阶段结束；clarify.md 在本任务中保留作为依据。依据：“1、可以 2、可以 3、可以”。
- C-162 插件的定位：插件是一张“工具使用卡”，向 AI 说明一个市面上好用的工具怎么用、在哪个阶段用，让 AI 不必每次在对话里重新学；插件本身不干活。依据：“集成到 fstar的插件就是一个 说明一个市面上好用的工具给ai说明其使用方式，让其ai能够不用重复对话然后去使用对应的工具”。
- C-163 自带插件按三条标准判断：工具公开可得、对大多数用户有用、价值明确。依据：“1、没问题”。
- C-164 Magpie 与 codegraph 也只做插件，不集成到 fstar 本身：工具由用户自行安装，fstar 插件只负责配合使用。现有内核中的 Magpie 接入代码（`src/fstar/plugins/registry/magpie/`，及 installer 中的调用）移出内核；C-067 中“fstar 自带插件可以是内核中的 Python 包”作废，所有插件统一按 PLUGIN.md 与独立进程脚本的机制运行。依据：“magpie 和 codegraph 也做插件 不集成到 fstar 本身上去，有这些工具或者用户想使用这些工具都要自己安装然后fstar插件才能配合使用”。
- 事实：用户确认 codegraph、Magpie、Herdr、DBX、ego-browser 均为公开工具。依据：“上面提到的都是公开的”。
- 待议：工具形态不只是应用，也可能是 skill 或 MCP；skill 与 MCP 本身可直接使用，插件对它们起“推荐使用”的作用，如何划分未定。依据：“我说的这个工具 不一定只是个app 可能是个skill，也可能是个mcp……skill 和mcp我认为是可以直接用的但是我推荐使用相当于是”。
- C-165 删除 fstar-phases：宿主原生文件（skill、agent）不再写挂载字段；“在某阶段让 AI 用某个工具”统一用插件卡表达，自己的能力与第三方工具相同。阶段内的改动拦截仍由 pre-tool 兜底（C-040），子 agent 调用工具时 pre-tool 是否触发需实测（T-008）。替代 C-060、C-061、C-150 中的 fstar-phases；凡依赖它的结论（C-057 角色挂载、C-095 生成 agent 时自动加挂载、C-104 分类示例、能力生成等）在实施时一并调整。依据：“可以，但是要注意之前定的方案 使用了 fstar-phases 这个都需要调整”。
- C-166 插件按工具划分：一个工具一张插件卡，形态（命令行、MCP、skill，可兼有多种）只决定检测方式，任意一种检测到即视为已安装；插件卡开头配置用平铺字段 cli、mcp、skill、phases、install；插件目录只含 PLUGIN.md 与可选 scripts/，不再随附 skills/、agents/。MCP 与 skill 的检测方式需实测（T-009）。依据：“1、可以”（对一个工具一张卡的方案）。
- C-167 插件逐个对齐：每个插件按四步进行——说清工具与用法、定插件卡（检测、阶段、每阶段提示）、在用户本机真实场景试用、实现后验收；顺序为 codegraph → Herdr → ego-browser → DBX → Magpie。插件对齐滞后到 fstar 核心开发完成后再进行；五张插件卡是否全部自带也届时确定（替代 C-149 的“计划阶段确定”）。依据：“2、可以”；“插件可以先滞后等所有fstar 核心开发完之后在商讨”。
- 事实（2026-12-03 本机 which）：codegraph 有命令行 `~/.npm-global/bin/codegraph`；Herdr 命令行为 `~/.local/bin/hc`；ego-browser 有命令行 `~/.local/bin/ego-browser`；`magpie`、`dbx` 不在 PATH 上，二者在会话中经 Magpie 网关以 MCP 形式提供。
- C-168（默认关闭的建议已由 C-172 修订）宿主自动记忆的记录内容由宿主自行决定，fstar 无法控制，只能控制开关。在 fstar 项目中，`fstar init` 询问一次是否关闭宿主自动记忆（Claude Code 的 autoMemoryEnabled / CLAUDE_CODE_DISABLE_AUTO_MEMORY），默认建议关闭，用户不同意则保持原样；长期内容只通过 fstar 沉淀。能否只对单个项目生效需实测（T-010）。依据：“claude code 记忆他应该是自动触发的我们 控制不了，我们只能控制沉淀我们的内容”；“1、可以”。
- C-169 收回“归档时只读读取宿主记忆作为候选来源”的提议：fstar 不读、不写、不管宿主记忆。依据：“2、可以”。
- C-170 规则与知识合并为一个知识库：用户级 `~/.fstar/knowledge/`，项目级 `<数据根>/knowledge/`（替代 `<数据根>/rules/` 与 `<数据根>/specs/`）；取消 rules/ 目录；条目用 trigger 区分（always 每次加载即“规则”，auto 需要时读取）。修订 C-086、C-091、C-097 中的目录，以及 C-075/C-076 中的项目数据目录。依据：“有记忆 有 知识库 有规则 这些 太多了”；“3、可以”。
- （已由 C-173 解决）初始化新项目时是否根据代码生成项目知识、在什么时候执行。现有 fstar-init 第 6 步为每个主题写 directory-structure、error-handling 等明细文件并留“待补”占位，正是本仓库 13 篇空模板的来源。依据：“初始化一个新项目时要根据代码初始化这个项目上的规则这个动作还需要嘛在什么时候执行”。

- C-171 用户级 `~/.fstar/knowledge/` 与项目级 `<数据根>/knowledge/` 分两处存放、格式相同；同名条目项目级覆盖用户级，注入时标明来源级别；内容上的冲突由 AI 在提案中列出两条原文由用户选择（C-100）。参照 Kiro steering“项目级优先”。依据：“1、行”。
- C-172 宿主自动记忆默认保持开启，与 fstar 分工：宿主记忆是本机自动笔记，fstar 知识库是用户确认、可跨工具与机器的约定；`fstar init` 提供关闭选项，用户同意时写入 `.claude/settings.local.json` 的 `{"autoMemoryEnabled": false}`；fstar 不读、不写宿主记忆（C-169 不变）。修订 C-168 的默认关闭建议。依据：“2、可以”。
- C-173 初始化流程：`fstar init` 只建骨架、不写内容；随后 AI 在同一对话中先读已有约定文件（宿主本就加载的如 CLAUDE.md、AGENTS.md 只链接不复制，宿主不加载的如 .cursorrules 转为提案），再扫代码，只写代码推不出的内容（构建、测试、检查命令；与常规做法不同的约定并附真实文件路径；明显的坑）；查不到的不写、不留占位；全部作为一批提案在对话中由用户确认，走与归档提炼相同的流程与质量门；同时提议项目级出口检查（C-063）。替代现有 fstar-init 第 4–6 步的骨架与明细文件生成。参照 Trellis bootstrap 任务与 Claude Code `/doctor` 的取舍。依据：“3、可以”。
- 调研（2026-12-03）：Anthropic《Effective context engineering for AI agents》指出上下文越长，模型准确回忆其中信息的能力越差（“the model's ability to accurately recall information from that context decreases”），每个 token 消耗注意力预算，应寻找“最小的高信号信息集合”，且“minimal does not necessarily mean short”。宿主硬性上限：hook 输出每字符串 10,000 字符；skill 描述 1,536 字符截断；MEMORY.md 前 200 行或 25KB；CLAUDE.md 超 200 行告警；SKILL.md 建议 500 行以内；Antigravity 单个规则文件 24KB、合计 20,000 tokens。
- C-174 去掉此前自定的 500 字符、8KB、200 字符三个固定上限（无出处）。长度检查只保留有依据的部分：所有 always 条目合计不超过注入预算（C-099）；auto 条目不设固定上限，单篇须一次读得完，否则提示拆分；description 不设字数上限，只要求写清何时使用（C-100）。“一两句话、写成做什么或不做什么”作为写作建议放进 fstar-create 与 fstar-archive，脚本不按字数拒绝。依据：“1、行可以”。
- C-175 prd.md 自 C-161 以来的改动（R5、R6、R7、R9，A-018、A-019，新增 A-039–A-042）经用户确认。澄清阶段结束。依据：“2、可以”。

- 调研（2026-12-03，服务器克隆）：ECC（xu-xiang/everything-claude-code-zh @ dfbf946）architect 要求设计提案含架构图、组件职责、数据模型、接口契约、集成方式，每个重要决定写 ADR（背景、决定、正负影响、替代方案），并对照系统设计清单（功能、非功能、技术设计、运维）；planner 的计划含概述、需求、架构变更、按阶段分组的步骤（每步文件、操作、原因、依赖、风险）、测试策略、风险与缓解、成功标准。Superpowers brainstorming 要求设计文档写到“实施者拿着它就能写计划”：意图与原因、目标/非目标/反目标、约束、方案取舍、已定做法、留给实施者的部分，并由新 agent 做实施者检查。spec-kit plan 模板含技术背景、原则检查、项目结构、复杂度说明。
- C-176 design.md 按 15 节重写：背景与目的；目标、非目标、反目标；约束；总体架构；组件设计；数据模型；接口契约；关键决策（ADR）；错误处理与降级；安全；兼容、迁移与回滚；测试策略；风险与缓解；依赖实测的设计与退路；留给实施者决定的部分。依据：“1、可以”。
- C-177 plan.md 是实施规划文件，不是排期表，参照 ECC 规划师：概述、需求（引用 prd.md）、架构变更、按阶段分组的实施步骤（每步写文件、操作、原因、依赖、风险、覆盖验收标准、验证）、测试策略、风险与缓解、成功标准。脚本需要读取的字段（编号、类型、并行、覆盖、文件范围、依赖）放在每步一行固定格式的注释里。替代 C-135 的表格格式与 C-138 的“类型”列。依据：“plan.md 也不是排期表的意思 类似于规划文件吧 参考  ECC 规划师”。
- C-178 文档写完后先做实施者检查（参照 Superpowers builder check）：由一个未参与讨论的 agent 通读，问题分三类——讨论中已有答案的补进文档；次要、可自行决定的自行决定并标注；只有用户能定的一次性问用户。依据：“3、可以”。
- C-179（已由 C-184 决定）这套结构是否作为 0.15 fstar-plan 的模板（按规模分简版与完整版），重写完成后再定。依据：“4、你重写完在决定”。

- C-180 实施者检查（C-178）结果：一个未参与讨论的 agent 通读 design.md、plan.md、prd.md，提出 7 个问题与 7 处矛盾。处理：讨论中已有答案的补进文档——fix 的 prd.md 章节（C-132）、离开 work 时的改动并入提交计划（C-033、C-040）、accept 重跑本任务与全部修复子任务的验收命令（C-130）、配置“只有一个语言字段”（C-148）、实测范围扩到 T-010、迁移模式映射笔误；次要的由 AI 决定并在 design.md 15.2 标注——fix 的 clarify 出口确认 prd.诊断、审查结论由 worker-result 从 fstar-check 结论行写入、quick 的验收条件存 mode.json 且结束后回到未选模式、archive 阶段未移入归档目录时可用 return 重新打开、事件 9 种不含 verify；task.json 20 个字段与先红后绿新做法写入 prd.md（A-005、A-011）。prd.md 的上述改动待用户重新确认。
- C-181 0.14 迁移来的活跃任务：保留所在阶段并标记“待补确认”，状态行显示；下一次 `fstar next` 时 AI 在对话中列出需补的确认项，用户确认一次后继续。没有新格式 prd.md 的旧任务迁移后退回 clarify，由 AI 依据旧 clarify.md、criteria.md 写出新 prd.md，用户确认后再推进。不把迁移前的确认直接视为有效（C-048）。依据：“1、可以”。
- C-182 prd.md 自 C-175 以来的改动（R1 各阶段出口、fix 章节、重新打开；R2 20 个字段与规划注释；R3 先红后绿；R6 语言字段；R9 事件类型；R10 实测范围；A-002、A-005、A-007、A-011、A-027、A-035）经用户确认；design.md 15.2 中由 AI 决定的各点用户无修改意见。依据：“2、可以 3、没有”。
- C-183 本次实施的代码由主 agent 直接写，只有标为可并行的步骤派 fstar-implement。这与用户本机强制规则 `fstar-workflow-first.md`（主 agent 不写产品代码）不一致，本任务按用户本次明确选择执行；该规则在 S19 存量清理中按 C-054 改写。依据：“4、A”。
- C-184 design.md 与 plan.md 的结构（design 15 节、plan 参照 ECC 规划师、写完做实施者检查）作为 0.15 fstar-plan 的文档模板，按规模分简版（每节一两行）与完整版。在 S11 中写入 fstar-plan。依据：“可以作为”（对 C-179）。

- C-185 开发与测试方式：在服务器的 feat/fstar-1-0-refactor 分支上开发；全部完成后打 0.15.0-dev.1 预发布版本并发布到 npm；用户在本地 Mac 安装后，在本地 fstar-workflow 项目中测试。要求 npm 上存在该预发布版本（`npm view fstar-workflow@0.15.0-dev.1` 退出码为 0）且本地安装验证通过。本机实测与 A-034 至 A-039 都在这之后进行；不满足时继续修，直到通过。依据：“你服务器开发完 然后可以发布 然后再我本地 mac 环境下载下来 当前项目内进行测试”。
- C-186 各项实测的归属：能在服务器上得出结论的（T-001 的会话无关性、T-006 的文档结论、T-007 的 Linux 部分）在服务器上确认；其余（T-002 至 T-005、T-008 至 T-010）在本地安装预发布版本后进行，用户按 doc/manual-tests.md 测试并以自然语言给出结论，由 AI 核对后记入本文件与 design.md 第 14 节。

- C-187 按 C-185 修改 R1 的 accept 出口并在 prd.md 新增 A-043，经用户确认；用户同意从 S03 开始实施。依据：“1、可以 2、开始”。

计划阶段结束，进入 work。

所有议题结束。

### 遗漏检查（2026-12-03，用户确认“按照你的建议都补上就行”，结论见 C-146–C-158）

- G-01（重要）hook 装在用户级配置，会在所有项目触发。须明确：未初始化 fstar 的项目里 pre-tool 一律放行、不要求选模式、状态行不显示或只提示一次是否初始化。
- G-02 命令数不一致：C-111 写“约 15 个”，实际列出 22 个；`fstar bug`（C-114）与议程命令（C-079）不在清单里。
- G-03（重要）状态摘要由脚本生成且跟随用户语言，但脚本如何得知用户语言未定；现有 config.py 默认 interaction/artifacts 为 zh-CN、specs 为 en，与 C-083 冲突。
- G-04 fstar 自带插件清单未定（C-067 待定）：codegraph、Magpie、Herdr、DBX、ego-browser。
- G-05 字段名不统一：宿主文件用 fstar-phases（C-060），规则用 phases（C-092），PLUGIN.md 用 fstar-phases（C-066）。
- G-06（重要）用户库经 `fstar sync` 同步到 GitHub 时，inbox 与知识中可能含公司项目原话与路径，需默认私有仓库并支持排除 inbox。
- G-07 现有“拒绝方案台账”（rejected.md）在盘点中未处理。
- G-08 租约删除后，同一任务在两个会话中同时进行没有任何提示。
- G-09 能力使用次数（C-095）的存放位置未定。
- G-10 quick 模式每次动手前都要确认目标，一行改动也要一轮确认，可能偏重。
- G-11 1.0 出问题时如何回到 0.14 未写明。
- G-12 议程（C-079）的存放位置与命令形态未定。
- G-13 能单独验收的 full 子任务是否走 plan、能否有自己的 plan.md 未定（C-127 只允许一层嵌套）。

依据：“遗漏检查 按照你的建议都补上就行”。

- C-146（G-01）未初始化 fstar 的项目里 hook 一律放行：不要求选模式、不拦截改文件、不注入状态块；在 git 仓库中最多提示一次是否初始化，用户拒绝后不再提示。
- C-147（G-02）命令清单定为 24 个：工作流 mode、confirm、next、return、verify、accept、task、state、drop、archive；知识 note、export、import、sync；安装维护 init、install、update、uninstall、doctor、migrate、rebind、hook；另加 bug、agenda（议程）。手册按最终清单生成。修订 C-111。
- C-148（G-03）配置只保留一个 `language` 字段，规则、知识、状态摘要、文件内容都跟随它；init 时按系统语言给默认值并请用户确认；删除现有 config.py 中 interaction/artifacts/specs 三个语言字段（specs 默认 en 与 C-083 冲突）。
- C-149（G-04）fstar 自带插件清单单独讨论，放在计划阶段确定，候选为 codegraph、Magpie、Herdr、DBX、ego-browser。
- C-150（已由 C-165 替代）（G-05）字段命名：fstar 自己的文件（规则、PLUGIN.md）用 `phases`；宿主原生文件（agent、skill）用 `fstar-phases`。修订 C-066 中 PLUGIN.md 的字段名。
- C-151（G-06）`fstar sync` 默认要求私有仓库，首次同步前提示并展示将同步的文件；支持排除 `inbox/`，默认排除。
- C-152（G-07）现有拒绝方案台账（rejected.md）并入规则：被用户否决的做法写成“不要这样做”的规则，走质量门；迁移时转换已有条目。
- C-153（G-08）运行时记录“哪个会话正在使用该任务”；第二个会话进入同一任务时，状态行提示另一会话正在使用，不阻止。
- C-154（G-09）能力使用次数存放在 `~/.fstar/runtime/`。
- C-155（G-10）quick 模式的确认按实测再定，候选为“单处、可一行说清的改动免确认”。
- C-156（G-11）迁移说明写明回退方式：npm 安装回上一个 0.x 版本，并用 `fstar migrate --rollback` 回滚数据。
- C-157（G-12）议程有任务时存于 task.json，讨论模式存于 mode.json，通过 `fstar agenda` 命令维护。
- C-158（G-13）能单独验收的 full 子任务可以有自己的 plan.md，但其中只能是任务项，不能再建子任务，保持一层嵌套。

### 议程补充

- C-034 新增两个理念，均作为 fstar 的扩展附属能力：
  - 插件：结合 fstar 自身阶段，集成市面上的各类工具。
  - 能力生成：用户长期做某个事项时，生成对应的 agent 和 skill。
  依据：“我再补充一个阶段就是当前项目我还引用了插件的概念……我还有个理念就是用户长期做某个事项 生成agent 和 生成 skill……但都是作为 fstar 的扩展附属能力去做”。“补充一个阶段”指议程事项，不是新的工作阶段（“3、对”）。
- C-037 插件并入议题 5（附属能力的阶段挂载）；能力生成并入议题 6，议题 6 改名为“知识沉淀与能力生成”。依据：“4、可以”。
- C-038 目的与闭环：插件和用户自定义 agent/skill 都是为了让 AI 更懂用户。用户长期做某件事时，把它固化为 skill 或 agent；下次做同类事时自动启用，agent 作为子 agent 运行。fstar-* 的 agent 与 skill 是基础，阶段推进与核心靠脚本命令。用户请 AI 借鉴成熟工作流完善此思路。依据：“我想让用户自定义的目的是为了闭环……用户下次在做这个事情的时候就会自动启动这个agent给他做，当然这个agent就会当做子agent进行”。

## 假设与未知

- 假设：hook 改为输出 JSON（`systemMessage` / `additionalContext`）能解决 stderr 不可见的问题。未实测，议题 5 前在服务器安装 fstar 后验证。
- 未知：Claude Code SessionStart `additionalContext` 的确切体积上限。议题 4 前实测。
- 未知：Claude Code 执行 `/clear` 后会话 ID 是否变化；若变化，不建任务模式的会话状态会丢失。议题 4 前实测。
- 假设：升级路径按“讨论 → 快速 → 修复 → 完整”的顺序判断；快速→修复、讨论→修复未单独确认，由 C-015 推定。

## 候选方案与取舍

| 方案 | 判断与理由 |
|---|---|
| 外层编排脚本逐阶段调用 AI | 不采用：失去对话中途的交互，探讨阶段无法使用（C-004） |
| 内核阶段契约 + hook 控制点 | 采用为方向，细节在议题 4 |

## 开放问题

**阻塞：** 无。
**非阻塞：**
- 当前模式显示在会话加载标识中，用户可随时更改（议题 5，尚未确认）。

## 被替代结论及原因

- 2026-12-01 在讨论未完成时提前创建了 9 个子任务，已删除。原因：用户指出子任务应在 plan 时创建。
- 曾提议分期发版，改为一次发版（C-002）。
- 曾提议调试不做成模式；对照 Kiro、Roo、spec-kit 后改为设修复模式（C-012）。
- 曾提议设深度模式；改为完整模式在澄清末尾决定是否需要 design.md（C-012）。
- 曾提议验收标准改名为 `acceptance.md`，已收回。
- C-012 曾定完整模式在澄清阶段产出 design.md，改到计划阶段（C-026）。
- 曾有开放问题“验收标准与计划是否合并确认”，按 C-025 两者分属不同阶段，不合并。
- 曾建议验收标准单独放 `criteria.md`；以轻为原则后改为并入 `prd.md` 的“验收标准”一节（C-028）。
- 曾定保留并做轻 walkthrough.md（C-031），改为取消（C-032）。
- 曾提议每条验收标准写 6 项、每轮派独立检查；改为“一句结果 + 一条命令”、独立审查只在完整模式做一次（C-020、C-021）。

## 调试清单

议题 7 统一处理。

- `task create` 不接受 `--actor-role coordinator`，报错没有说明原因（`src/fstar/core/tasks.py:338`）。
- 没有解除父子关系、改绑分支的命令，本次只能手改 `task.json`。
- 内核允许在 plan 之前创建子任务。
- `knowledge-format.md` 规定规则与记忆一律英文，与 C-019 冲突（议题 6）。

## 下一步

work 阶段，按 plan.md 从 S01（实测）、S02（归档旧任务与基线）开始。

## 相关资料

- Trellis 源码：服务器 `/tmp/trellis-ref`（f089cb3）
- https://antigravity.google/docs/plan/
- https://antigravity.google/docs/commands/goal/
- https://antigravity.google/docs/commands/learn/
- https://antigravity.google/docs/cli/modes/
