# 包结构体系重构执行计划

依据：clarify.md（2026-11-28 用户逐点确认收敛）、criteria.md（A-001 至 A-005）、design.md（终稿，含 2026-11-28 runtime 三件套迁移修订）。步骤划分按 design §5/§7.1 的五个提交顺序组织；每步第八字段"验证方式"为 A-003 规则要求：写明该步如何证明完成。适用规范入口：.fstar/index.md 所列 backend/frontend/guides 索引，具体正文按变更范围选择；检查结果与未验证范围以实际证据登记为准，计划步骤本身不代表验收通过。

<!-- fstar:item:P-001:start -->
## P-001 测试基线实测
- 目的：在动任何代码前取得可对照的全量测试基线（总数与通过状态），作为 A-005 "无破坏性变更" 的度量起点。
- 输入：当前分支 feat/package-restructure 工作区、design §7.2（grep "def test" 计 1125 个的估计需实跑确认）。
- 行动：实跑全量 pytest（含 cjs 侧 test_package）记录用例总数、通过数、失败/跳过明细；grep "def test" 计数与实跑数对照，差异记入证据；记录 pytest 实跑输出作为基线证据登记。
- 产出：基线记录（总数、通过数、环境信息），登记为任务证据。
- 完成判据：基线数字落定且可复现（A-005 前置）；grep 计数与实跑差异有解释。
- 遇阻处理：环境跑不起来则停下报告，不得在没有基线的情况下进入 P-002。
- 依赖与调整：无前置；若实跑发现既有失败，先与用户确认是否既知问题，再决定基线口径。
- 验证方式：pytest 实跑输出（含 -q 统计行）作为证据登记；design §7.2 的 grep 计数与实跑数并列记录差异。
<!-- fstar:item:P-001:end -->

<!-- fstar:item:P-002:start -->
## P-002 分包与资源迁移原子提交
- 目的：完成 design §7.1 commit 3——本任务最大的原子提交：core/skills/agents/install 分包 + runtime 三件套与 skills/agents 资源迁入 + 全量 import 重写 + 打包配置。
- 输入：design §2（完整文件映射表）、§2.4（runtime 三件套修订）、§2.5（import 重写）、§2.6（bootstrap/cli 适配）、§2.7（package.json/build-package/package-assets）、P-001 基线。
- 行动：先 git mv 得到纯移动语义（保 follow history），再按映射表落 core/skills/agents/install 子包；resources/skills、resources/agents、resources/runtime 三件套迁 src/fstar/{skills,agents}/resources/；content.py 按设计 2.3 拆分（校验入 skills/registry.py，ROLES 入 agents）；全量 import 重写（含测试内嵌代码字符串，design §7.2 列出的 5 处）；cli.py:488 注册表与 bootstrap 白名单更新；package.json files 新增 src/fstar/**/*.md、build-package.cjs 收集根改为 templates/references + 两个新资源根；npm run build:package 重建 package-assets.json；resource_version 升 "12"。
- 产出：一个原子提交（移动与改写可分层 review）；新 package-assets.json。
- 完成判据：全量测试数量不低于 P-001 基线且全绿；bin 冒烟（fstar version / hook plan）通过；npm test:package 通过（对应 A-001、A-005）。
- 遇阻处理：半迁移状态必然红，不产生中间提交；发现 design 映射遗漏（如未列出的消费方 import）按 design 原则补齐并在实施说明中记录，不静默扩大范围。
- 依赖与调整：依赖 P-001；commit 1/2（integrations、plugins）可与其任意先后，若先行则并入本步前完成相应 import 改写。
- 验证方式：pytest 全量实跑与基线对照；grep 旧路径（fstar.tasks、fstar.magpie、from .runtime 等）应零残留；bin/fstar.cjs 冒烟输出正常；package-assets.json 中 destination 路径不变（缓存契约，design §2.7）。
<!-- fstar:item:P-002:end -->

<!-- fstar:item:P-003:start -->
## P-003 integrations 切分与 plugins 骨架
- 目的：完成 design §7.1 commit 1 与 commit 2——host 绑定外移 integrations/、插件接口骨架与 magpie 迁入。
- 输入：design §3（插件接口）、§6（integrations 切分表）、1.5（magpie 调用方清单）、P-001 基线。
- 行动：integrations/（与 src 并列）：base.py 定义 HostAdapter 协议，claude-code/、codex/ 各自承载 registration.py 的 host 条目数据与专属 plan/apply（§6 切分表逐条外移），installer 改经 integrations.get_adapter(host) 调用；事务/备份机制保留 install/。plugins/：base.py 固定接口（Plugin Protocol）、__init__ 的 get_plugin()/PLUGIN_REGISTRY、registry/ 显式清单，magpie.py 主体迁 registry/magpie/integration.py（bind 只做薄门面，不改内部签名，design 3.3 取舍），capability_adapters.py 迁入 plugins/；新增 test_plugins.py（工厂返回、detect→assist_install(choice="skip")→bind 冒烟、插件异常降级不失败）。
- 产出：两个可独立提交（commit 1、commit 2）；test_plugins.py。
- 完成判据：test_installer/test_external_host_upgrade/test_magpie 全量通过且不改断言只改 import；用户侧命令面（fstar install --host 等）参数与输出 schema 不变（对应 A-001、A-002）。
- 遇阻处理：magpie 适配中发现行为漂移风险时回退到"保留具体函数签名、bind 薄门面"的既定取舍；integrations 切分若牵动事务机制边界，按 design §6 原则（备份与原子写留 install/）处理并记录。
- 依赖与调整：依赖 P-001；与 P-002 的先后按 design §7.1（commit 1/2 可独立、commit 3 必须一次成型）；若在 P-002 之后执行，import 已按最终布局书写。
- 验证方式：pytest 相关套件全绿；新增 test_plugins.py 三项场景通过；手动冒烟一条完整链路（detect 到 bind，A-002 验证要求）；grep 确认 installer.py 无 host 专属条目数据残留。
<!-- fstar:item:P-003:end -->

<!-- fstar:item:P-004:start -->
## P-004 布局版本机制与迁移
- 目的：完成 design §7.1 commit 4——布局版本定义、探测点、update 自动迁移、doctor 布局项、stale-resources 清理。
- 输入：design §4（版本机制）、§5（一次性迁移，复用 global_resources 事务体系）、P-002/P-003 成果。
- 行动：PACKAGE_LAYOUT_VERSION=2 写入 src/fstar/__init__.py（含变更规则注释）；~/.fstar/layout-version 探测点与 manifest.layout_version、项目 config.yaml layout_version；install/migrate.py 实现布局迁移，挂 resource-migrate --layout 并被 fstar update 自动调用（--dry-run 只报告）；doctor 新增 _doctor_layout；update 完成后提示并支持 resource-migrate --prune-stale（显式确认，移动到 install-backups/stale-resources-<date>/ 非删除）；新增 layout 1 旧布局 fixture 的回归用例（含老任务数据在新包下读写，A-005）。
- 产出：commit 4；install/layout.py、install/migrate.py；卸载重装路径文档（design §5.2，也可与 P-005 文档合并提交）。
- 完成判据：模拟旧布局环境跑 fstar update 后 doctor 通过、功能正常；两条升级路径（自动迁移/卸载重装）均有文档（对应 A-003、A-004、A-005）。
- 遇阻处理：迁移失败走既有事务回滚（resource-migration.json）；stale-resources 清理绝不静默删除，交互确认不可用时报错退出。
- 依赖与调整：依赖 P-002（分包落地后才有 layout 可编号）；文档部分可延后并入 P-005 的 commit 5。
- 验证方式：旧布局 fixture 测试用例通过（test_installer fake-roots 模式）；实跑 --dry-run 输出迁移计划；doctor 输出含布局检查项；prune-stale 先 dry-run 列目录再确认的交互实测。
<!-- fstar:item:P-004:end -->

<!-- fstar:item:P-005:start -->
## P-005 独立检查、walkthrough 与交付
- 目的：独立验证 A-001 至 A-005 全部达标并正式登记终检证据，完成交付。
- 输入：P-001 至 P-004 全部产出、criteria.md、全量测试结果。
- 行动：走 dispatch harvest 正式链路派独立 fstar-check：coordinator 派 check 时必须显式要求 harvest 登记（上一任务教训）；证据须绑 artifact_map 快照、A-001~A-005 逐条 passed、read_only、producer 独立（非生产者本人）；检查发现的缺陷在范围内修复并复查；walkthrough 走查（含 bin 冒烟、npm test:package、fstar doctor）；文档收尾（README 结构说明、卸载重装路径，design §7.1 commit 5）；按 A-005 做关联功能影响检查（不只跑测试）；最后按任务验收规则提交用户确认。
- 产出：终检证据（经 harvest 登记）、walkthrough 记录、文档、交付基线。
- 完成判据：A-001 至 A-005 每条有独立检查证据且全部 passed；未验证与不可自动判定项如实列明；交付基线（commit/branch）记录。
- 遇阻处理：检查失败返回对应步骤修复后重新走检查；证据不满足 harvest 要求（未绑快照/非独立/非只读）视为未完成，重新派发。
- 依赖与调整：依赖 P-002、P-003、P-004 全部完成。
- 验证方式：harvest 登记的终检证据可查（绑 artifact_map 快照、criteria 逐条 passed、read_only、producer 独立）；walkthrough 输出留档；对照 criteria.md 五条逐一核验通过。
<!-- fstar:item:P-005:end -->
