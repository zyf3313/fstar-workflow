# 实施规划：fstar 0.15

## 概述

把 0.14 的提示词驱动工作流改为脚本推进阶段的轻量工作流：新增阶段引擎、模式、确认、验收执行器；重写知识库、hook 与注入、技能与角色卡；删除扩展包、证据、派发记账、跨项目主子任务等模块。共 20 步，分 7 个阶段，最后两步是需要单独验收的子任务。

## 需求

见 `prd.md`：

- R1 阶段与模式；R2 任务结构；R3 验证；R4 控制机制；R5 附属能力
- R6 知识沉淀；R7 存放；R8 命令；R9 删除、简化与保留；R10 迁移、测试、发版、文档
- 验收标准 A-001 至 A-042

## 架构变更

### 新增

- `src/fstar/core/phases.py`：阶段契约、next、return（design 5.4）
- `src/fstar/core/modes.py`：模式表、mode.json、升级（5.5）
- `src/fstar/core/confirm.py`：确认记录与失效（5.6）
- `src/fstar/core/plan_table.py`：规划注释解析与检查（5.8）
- `src/fstar/core/repos.py`：多仓库与登记表（5.9）
- `src/fstar/core/verify.py`：验收执行器（5.10）
- `src/fstar/core/inbox.py`、`vault.py`、`bug.py`（5.12–5.14）
- `src/fstar/skills/resources/fstar-create/`、`fstar-bug/`、`fstar-work/`（5.20）
- `.github/ISSUE_TEMPLATE/bug.md`
- `docs/MIGRATION-0.15.md`

### 改写

- `src/fstar/core/models.py`、`store.py`、`config.py`、`tasks.py`、`project.py`（5.1–5.3、5.7、5.15）
- `src/fstar/core/knowledge.py`：保留锁与恢复，其余重写（5.11）
- `src/fstar/agents/hooks.py`、`inject.py`、`__main__.py`（5.16–5.18）
- `src/fstar/agents/resources/`：三张角色卡；runtime 只留阶段文字（5.20）
- `src/fstar/skills/resources/fstar-clarify/`、`fstar-plan/`、`fstar-archive/`（5.20）
- `src/fstar/plugins/`：只留 PLUGIN.md 加载与检测（5.19）
- `src/fstar/install/installer.py`、`migrate.py`；`integrations/`（5.22、5.23）
- `src/fstar/cli.py`：24 个命令（7.2）
- `README.md`；`package.json`

### 删除

- `src/fstar/core/evidence.py`、`dispatch.py`、`crossproject.py`、`extensions.py`、`learn_bridge.py`、`content.py`
- `src/fstar/plugins/registry/magpie/`、`src/fstar/plugins/capability_adapters.py`、`scripts/integrate-magpie.cjs`
- `src/fstar/install/global_resources.py`（功能并入 installer 与 doctor）
- 技能 fstar-init、fstar-help、fstar-continue、fstar-debug、fstar-execute、fstar-check、fstar-learn；角色卡 fstar-steward、fstar-editor、fstar-learn
- `resources/templates/` 中不再使用的模板（clarify、criteria、check、research 等）
- 上述功能对应的测试文件

## 实施步骤

### 阶段 0：准备（不改代码）

<!-- fstar:step id=S01 kind=item parallel=no covers=A-035 files=.fstar/tasks/fstar-1-0-refactor/clarify.md,.fstar/tasks/fstar-1-0-refactor/design.md depends=- -->
**S01 实测宿主行为**
- 文件：`clarify.md`、`design.md` 第 14 节
- 操作：在你本机逐项完成 T-001 至 T-010，记录命令、现象与结论；结论与设计假设不符时，按第 14 节的退路修改 design.md，并在对话中告诉你
- 原因：显示方式、注入是否可见、子 agent 拦截等设计依赖宿主的实际行为，先测再写可以避免返工
- 依赖：无
- 风险：中。T-008 不成立时，并行实施的文件范围限制改为串行
- 验证：十项都有结论记录，受影响的设计已更新
- 说明：需要你在本机配合，这个会话只能执行 ssh 命令

<!-- fstar:step id=S02 kind=item parallel=no covers=- files=.fstar/tasks/antigravity-adoption/**,.fstar/tasks/package-restructure/**,.fstar/archive/** depends=- -->
**S02 归档旧任务，记录基线**
- 文件：`.fstar/tasks/antigravity-adoption/`、`.fstar/tasks/package-restructure/`
- 操作：用已安装的 0.14 归档两个已完成的任务；跑一次全量回归，记录用例数与结果
- 原因：迁移时只剩本任务一个活跃任务（C-140）；基线用于之后对比
- 依赖：无
- 风险：低。0.14 归档要求 walkthrough，两个任务都已有
- 验证：只剩本任务为活跃任务；基线为 1,166 个用例通过、2 个跳过

### 阶段 1：数据基础

<!-- fstar:step id=S03 kind=item parallel=no covers=A-005,A-027 files=src/fstar/core/models.py,src/fstar/core/store.py,src/fstar/core/config.py,tests/test_task_schema_v2.py,tests/test_config_language.py depends=S02 -->
**S03 数据模型**
- 文件：`models.py`、`store.py`、`config.py`
- 操作：实现 task.json v2 的读写与校验、schema 1 只读视图、mode.json 路径、运行时目录各文件路径、章节指纹函数、只含三项的 config
- 原因：后面每一步都读写这些数据
- 依赖：S02
- 风险：中。store 中的存放模式与 worktree 解析要原样保留，改动时容易碰坏
- 设计依据：design 5.1–5.3、6.1–6.3、6.9、6.10
- 验证：A-005、A-027 的测试通过；`tests/test_storage_modes.py`、`tests/test_worktree_shared_root.py` 继续通过

### 阶段 2：核心引擎（可并行，同时最多两个）

<!-- fstar:step id=S04 kind=item parallel=yes covers=A-001,A-002,A-003,A-004 files=src/fstar/core/phases.py,src/fstar/core/modes.py,src/fstar/core/confirm.py,tests/test_phase_gates.py,tests/test_phase_return.py,tests/test_modes.py,tests/test_mode_state.py depends=S03 -->
**S04 阶段与模式**
- 文件：`phases.py`、`modes.py`、`confirm.py`
- 操作：阶段契约表与各阶段出口检查；next、return；模式表与升级；确认记录与失效
- 原因：阶段由脚本推进是第一条核心原则，hook 与命令都依赖它
- 依赖：S03
- 风险：中。出口检查写错会让流程放过不该放的情况，所以每个阶段的每条检查都要有正反两个测试
- 设计依据：design 5.4–5.6、ADR-001、ADR-002、ADR-003、ADR-005
- 验证：A-001 至 A-004 的测试通过

<!-- fstar:step id=S05 kind=item parallel=yes covers=A-006,A-007,A-008,A-009 files=src/fstar/core/tasks.py,src/fstar/core/plan_table.py,src/fstar/core/repos.py,tests/test_subtasks.py,tests/test_plan_table.py,tests/test_branch_grouping.py,tests/test_multi_repo.py depends=S03 -->
**S05 任务结构**
- 文件：`tasks.py`、`plan_table.py`、`repos.py`
- 操作：建任务与分支归并；子任务目录与两种子任务；规划注释解析与检查；任务项进度；多仓库声明与登记表；会话占用提示
- 原因：R2 的任务结构
- 依赖：S03
- 风险：中。tasks.py 现有 1,868 行，改写时注意保留 drop、revive、archive 与 origin 的行为
- 设计依据：design 5.7–5.9、6.5、ADR-006 至 ADR-010
- 验证：A-006 至 A-009 的测试通过；`tests/test_origin_unarchive.py`、`tests/test_branch_location.py` 中保留功能的用例继续通过

<!-- fstar:step id=S06 kind=item parallel=yes covers=A-010,A-011 files=src/fstar/core/verify.py,tests/test_verify.py,tests/test_fix_red_green.py depends=S03 -->
**S06 验收执行器**
- 文件：`verify.py`
- 操作：解析验收标准一节（full 与 fix 两种章节）；没有任务时读 mode.json 的 criteria（quick）；按仓库执行命令；超时；结果写入 task.json 或 mode.json；`--baseline` 记录 fix 的失败基线
- 原因：R3，验收由退出码判断
- 依赖：S03
- 风险：低
- 设计依据：design 5.10、6.4、ADR-004、ADR-019
- 验证：A-010、A-011 的测试通过

<!-- fstar:step id=S07 kind=item parallel=yes covers=A-022,A-023,A-024,A-025,A-026,A-041 files=src/fstar/core/knowledge.py,src/fstar/core/inbox.py,src/fstar/core/vault.py,tests/test_rule_loading.py,tests/test_quality_gate.py,tests/test_inbox.py,tests/test_vault.py,tests/test_wikilinks.py,tests/test_knowledge_precedence.py depends=S03 -->
**S07 知识库**
- 文件：`knowledge.py`、`inbox.py`、`vault.py`
- 操作：条目解析与按 trigger、paths、phases、agents 加载；两级同名覆盖；质量门；index.md 与双链；候选；export、import、sync
- 原因：R6
- 依赖：S03
- 风险：高。knowledge.py 现有 3,214 行，是最大的重写；保留锁与中断恢复，其余按新格式重写
- 设计依据：design 5.11–5.13、6.6、6.8、ADR-014、ADR-015
- 验证：A-022 至 A-026、A-041 的测试通过

<!-- fstar:step id=S08 kind=item parallel=yes covers=A-019 files=src/fstar/plugins/**,tests/test_plugins.py depends=S03 -->
**S08 插件机制**
- 文件：`src/fstar/plugins/`
- 操作：PLUGIN.md 解析；cli 检测与缓存；按阶段取正文；脚本的确认、指纹与超时。mcp、skill 的检测按 S01 中 T-009 的结论实现
- 原因：R5
- 依赖：S03
- 风险：低
- 设计依据：design 5.19、6.7、ADR-016
- 验证：A-019 的测试通过

### 阶段 3：命令收口

<!-- fstar:step id=S09 kind=item parallel=no covers=A-030 files=src/fstar/cli.py,src/fstar/core/**,src/fstar/plugins/**,scripts/integrate-magpie.cjs,tests/**,resources/templates/** depends=S04,S05,S06,S07,S08 -->
**S09 收为 24 个命令，删除旧模块**
- 文件：`cli.py`；架构变更中“删除”列出的模块与测试
- 操作：按 design 7.2 重写命令；删除旧命令、旧模块、旧模板与对应测试；补 A-030 的测试
- 原因：R8、R9
- 依赖：S04 至 S08
- 风险：中。删除面广，可能误删仍被引用的代码；以全量回归为准
- 设计依据：design 7.1、7.2、ADR-017
- 验证：A-030 的测试通过；第一次全量回归通过

### 阶段 4：宿主接入（可并行，同时最多两个）

<!-- fstar:step id=S10 kind=item parallel=yes covers=A-012,A-013,A-014,A-015,A-016,A-018 files=src/fstar/agents/**,tests/test_hook_registration.py,tests/test_injection.py,tests/test_pre_tool_gate.py,tests/test_uninitialized_passthrough.py,tests/test_memory_guard.py depends=S09 -->
**S10 hook 与注入**
- 文件：`src/fstar/agents/`
- 操作：5 个 hook；注入拼装与预算；状态行、Loaded、Used；pre-tool 的拦截、内存检查与派发说明改写；未初始化放行；hook 日志；worker-result 按 fstar-check 的结论行写入 review
- 原因：R4
- 依赖：S09
- 风险：高。hook 出错会影响用户所有会话，所以所有异常都必须以退出码 0 结束并降级
- 设计依据：design 5.16–5.18、7.3、ADR-011、ADR-012、ADR-018
- 验证：A-012 至 A-016 的测试通过；A-018 中“子 agent 改动被拦截”的部分通过

<!-- fstar:step id=S11 kind=item parallel=yes covers=A-017 files=src/fstar/skills/resources/**,src/fstar/agents/resources/fstar-research.md,src/fstar/agents/resources/fstar-check.md,src/fstar/agents/resources/fstar-implement.md,tests/test_bundled_resources.py depends=S09 -->
**S11 技能与角色卡**
- 文件：`src/fstar/skills/resources/`、三张角色卡
- 操作：写 6 个技能与 3 张角色卡；删除被合并的技能与角色卡；fstar-check 角色卡要求最后一条消息输出结论行；fstar-plan 内置 design.md 与 plan.md 的模板，分简版与完整版（C-184）
- 原因：R5
- 依赖：S09
- 风险：中。技能写得不清楚，AI 就用不好；完成后在对话中给你看要点
- 设计依据：design 5.20、ADR-013
- 验证：A-017 的测试通过

<!-- fstar:step id=S12 kind=item parallel=yes covers=A-028,A-040,A-042 files=src/fstar/core/project.py,src/fstar/install/migrate.py,tests/test_init_skeleton.py,tests/test_init_host_memory.py,tests/test_migrate_v2.py,tests/fixtures/** depends=S09 -->
**S12 初始化与数据迁移**
- 文件：`project.py`、`migrate.py`
- 操作：init 只建骨架；宿主记忆选项；`migrate --to-schema 2` 与回滚；0.14 格式的测试样本。迁移后活跃任务如何通过新闸门，按 C-181 的结论实现
- 原因：R6 的初始化、R10 的迁移
- 依赖：S09
- 风险：中。迁移映射写错会让用户现有任务丢失信息；回滚必须可用
- 设计依据：design 5.15、11.1
- 验证：A-028、A-040、A-042 的测试通过

<!-- fstar:step id=S13 kind=item parallel=yes covers=A-021 files=src/fstar/core/bug.py,.github/ISSUE_TEMPLATE/bug.md,tests/test_bug_report.py depends=S09 -->
**S13 提 bug**
- 文件：`bug.py`、`.github/ISSUE_TEMPLATE/bug.md`
- 操作：收集、脱敏、生成报告；gh 与手动两种提交方式；bug 模板
- 原因：R5
- 依赖：S09
- 风险：低。脱敏规则要有反例测试（含用户名、主机名、密钥的样本）
- 设计依据：design 5.14、第 10 节
- 验证：A-021 的测试通过

### 阶段 5：安装与更新

<!-- fstar:step id=S14 kind=item parallel=no covers=A-018,A-020,A-029 files=src/fstar/install/**,integrations/**,tests/test_manual_and_managed_block.py,tests/test_update_legacy_cleanup.py,tests/test_mounting.py depends=S10,S11,S12 -->
**S14 安装器**
- 文件：`src/fstar/install/`、`integrations/`
- 操作：注册 5 个 hook；受管块；操作手册生成；嵌套开关；删除 Magpie 接入；0.14 旧文件一次性清理；resource-* 并入
- 原因：R5、R9、R10
- 依赖：S10、S11、S12
- 风险：高。直接改用户本机的宿主设置；每项写入都要先预览、经确认，并保留事务日志
- 设计依据：design 5.21–5.23、11.2
- 验证：A-018、A-020、A-029 的测试通过（A-018 的命令为 `tests.test_mounting`）

### 阶段 6：收尾

<!-- fstar:step id=S15 kind=item parallel=no covers=A-031,A-032,A-033 files=package.json,resources/package-assets.json depends=S13,S14 -->
**S15 版本与全量回归**
- 文件：`package.json`、`resources/package-assets.json`
- 操作：版本与 cli_version 改为 0.15.0-dev.1；重建资源清单；跑 Python 与 Node 全量测试
- 依赖：S13、S14
- 风险：低
- 验证：A-031 至 A-033 通过

<!-- fstar:step id=S16 kind=item parallel=no covers=- files=- depends=S15 -->
**S16 最终独立审查**
- 操作：派 fstar-check 审查整个分支的改动：是否符合 prd.md、有没有多改、测试是否被削弱；它直接修机械问题，设计问题报告给你；之后重跑全部验收命令
- 依赖：S15
- 风险：低
- 设计依据：design ADR-004
- 验证：审查结论记录在 task.json；重跑后全部验收命令通过

<!-- fstar:step id=S17 kind=item parallel=no covers=A-037,A-038 files=README.md,docs/MIGRATION-0.15.md depends=S16 -->
**S17 README 与迁移说明**
- 文件：`README.md`、`docs/MIGRATION-0.15.md`
- 操作：重写 README，完整介绍 fstar，并加“让 AI 安装”一节；迁移说明写变化与回退步骤
- 依赖：S16
- 风险：低
- 设计依据：design 第 2 节、第 11 节
- 验证：你在对话中确认 A-037、A-038

<!-- fstar:step id=S18 kind=item parallel=no covers=A-034,A-043 files=- depends=S17 -->
**S18 发布预发布版本，在你本机安装并测试**
- 操作：经你确认后执行 `npm publish --tag next`（0.15.0-dev.1）；你在本机执行 `npm install -g fstar-workflow@0.15.0-dev.1`，在本地 fstar-workflow 项目中迁移并运行 `doc/manual-tests.md` 清单；你以自然语言给出结论，AI 核对后写回 clarify.md 与 design.md 第 14 节，必要时再发 -dev.2
- 依赖：S17
- 风险：中。第一次在真实环境运行；出问题时按迁移说明退回 0.14
- 验证：A-043（npm 上有该版本）、A-034（状态行、Loaded、Used），以及清单中的 T-002 至 T-010 都有结论

### 子任务（各有自己的 prd.md，单独确认、单独验收）

<!-- fstar:step id=S19 kind=subtask parallel=no covers=A-036 files=.fstar/knowledge/**,.fstar/specs/** depends=S18 -->
**S19 存量清理**
- 内容：本仓库规范按 C-104 处理；你的用户规则转换为知识条目；全局 CLAUDE.md 的修改建议
- 依赖：S18（要用 0.15 的知识库与 `note apply`）
- 风险：中。涉及你本机的文件，每一项都要你确认
- 验证：你确认 A-036

<!-- fstar:step id=S20 kind=subtask parallel=no covers=A-039 files=src/fstar/plugins/bundled/** depends=S18 -->
**S20 插件逐个对齐**
- 内容：codegraph → Herdr → ego-browser → DBX → Magpie，每个按说清用法、定插件卡、本机试用、实现后验收四步
- 依赖：S18
- 风险：低
- 验证：你确认 A-039

## 测试策略

- S03 至 S14 一次性改完，中间只跑本步新写的测试，不要求保留模块的旧测试通过（C-188）。
- S14 完成后：第一次全量回归与全部验收命令，失败就修，直到全部通过。
- S15：Python 与 Node 全量测试。
- S16 之后：重跑全部验收命令（`fstar verify` 尚不可用时，逐条执行 prd.md 中的命令）。
- 手工：A-034 至 A-039 在 S17 之后由你判断。
- prd.md 中的测试命令修改后需重新确认。

## 风险与缓解

整体风险见 design 第 13 节。规划相关的：

- 顺序：S01 的实测结论可能改变 S08、S10、S12 的做法，所以 S01 必须先完成。
- 并行：阶段 2 与阶段 4 中并行的步骤文件范围不重叠；实施期间同时最多两个，因为内存检查要到 S10 才有。
- 自举：S18 之前，本任务一直由已安装的 0.14 管理，不在中途切换。
- 连接：这个会话通过 ssh 操作服务器，连接经常超时；文件都在服务器上，中断后从工作区继续。S03 至 S14 期间不要求每步提交，全部通过后再提交（C-188）。

## 成功标准

- [ ] A-001 至 A-033、A-040 至 A-042 的命令全部通过
- [ ] A-034 至 A-039 经你确认
- [ ] T-001 至 T-010 都有结论，受影响的设计已更新
- [ ] 最终独立审查完成，结论已记录
- [ ] 0.15.0-dev.1 已发布到 npm，本机安装与清单测试通过（A-043）
- [ ] 你确认验收后，由你决定合入 main 与正式发布
