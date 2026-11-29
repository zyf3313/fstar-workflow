# Walkthrough: package-restructure

任务目录：`.fstar/tasks/package-restructure/`。改了什么 + 如何验证 + 证据。

## 改了什么（按 P-001 ~ P-005）

### P-001 测试基线（无独立 commit，记录于 doc/baseline.md）

- `PYTHONPATH=src python3 -m unittest discover -s tests` → **Ran 1146 tests — OK**；
  `node --test tests/test_package.cjs` → 16 pass / 0 fail。合计 1162，全部通过。
- design §7.2 的 grep "def test" 估计 1125 与实跑 1146 差异已记录（静态计数 vs 实际发现口径）。

### P-002 分包与资源迁移（commit 3a868a）

- `src/fstar/` 按体系分包：`core/`（models/store/evidence/tasks/dispatch/config/project/knowledge/crossproject/learn_bridge/content/extensions）、`skills/`（resources/skills 迁入 + registry 校验）、`agents/`（runtime 三件套 hooks/inject/__main__ + registration + resources/agents 迁入 + ROLES）、`install/`（installer、global_resources）。cli.py 保持单文件薄壳。
- `resources/skills` → `src/fstar/skills/resources`，`resources/agents` → `src/fstar/agents/resources`，runtime 三件套 → `src/fstar/agents/resources/runtime/`；`resources/` 只留 templates/、references/、package-assets.json。
- content.py 拆分：资源校验入 `skills/registry.py`，ROLES 入 `agents/__init__.py`。
- 全量 import 重写（src/tests/scripts，含测试内嵌代码字符串与 mock.patch 挂载点；bootstrap 别名按 design §2.6）。
- package.json 新增 `src/fstar/**/*.md`；build-package.cjs 收集根改为 templates/references + 新资源根；resource_version "11"→"12"；重建 package-assets.json。
- git mv 纯移动语义（见证据）。

### P-003 integrations 切分与 plugins 骨架（commit 5eb5e1e、7187c97）

- `integrations/`（与 src 并列）：base.py 定义 HostAdapter 协议与 host 无关 settings 助手，claude-code/、codex/ 承载各自 host 条目数据与专属 plan/apply；installer 经 `integrations.get_adapter(host)` 调用，事务/备份/原子写保留 install/。
- `src/fstar/plugins/`：base.py 固定接口（name/version/capabilities/detect/assist_install/bind）、`get_plugin()` 工厂、`registry/` 显式清单（无动态扫描）；magpie 主体迁 `plugins/registry/magpie/integration.py`，bind 薄门面不改内部签名；capability_adapters.py 迁入 plugins/。
- 新增 tests/test_plugins.py（9 用例：工厂返回、detect→assist_install(skip)→bind 冒烟、插件异常降级）。

### P-004 布局版本机制与迁移（commit cfebc3a）

- `PACKAGE_LAYOUT_VERSION = 2` 写入 `src/fstar/__init__.py`（含变更规则注释）。
- 三处探测点：`~/.fstar/layout-version` 快探针、安装 manifest `layout_version`、项目 `config.yaml` 可选 `layout_version`（fstar init 写入新项目）。
- `install/layout.py`：探测、标记写入、stale 版本发现、确认门控归档（当前+上一版保留，其余移入 install-backups/stale-resources-<date>/，绝不删除）。
- `install/migrate.py`：一次性布局迁移，复用 installer journal 事务（快照/回滚/中断恢复）；幂等、dry-run。
- `fstar update` 布局落后时自动迁移（dry-run 只报告）；`resource-migrate --layout/--prune-stale/--confirm/--yes`；doctor 新增 `_doctor_layout`（MISSING/OUTDATED/MISMATCH/AHEAD 各带修复命令）；install/update 记录布局标记。
- README 记录两条升级路径（自动迁移 / 卸载重装）。
- tests/test_layout_version.py：11 用例（layout-1 fixture 回归：探测、迁移、journal 回滚、update 自动迁移、doctor、stale-prune 确认门控、effective+previous 不归档）。

### P-005（本 commit）

- 本 walkthrough.md；`checks/final-check.md`（A-001~A-005 逐条独立核验 + Challenger 反例结论）。

## 如何验证

- 全量 Python：`PYTHONPATH=src python3 -m unittest discover -s tests` → **Ran 1166 tests — OK**（2026-11-29 独立复跑，163s）。
- Node：`node --test tests/test_package.cjs` / `npm run test:package` → **16 pass / 0 fail**。
- bin 冒烟：`bin/fstar.cjs --version` → `fstar.version.v1`，cli 0.12.0，resource_version 12；`bin/fstar-hook.cjs session-context` → 注入文本、退出码 0。
- `fstar doctor`（本机）：read_only、无 pending 事务；本机用户根为 layout-1 旧安装，doctor 如实报 `LAYOUT_VERSION_MISSING`（正是 A-004 机制在工作，修复命令已给出）；RESOURCE_MISSING 为本机用户 pin 11 缺 steward 卡的迁移前既有状态（P-002 baseline.md 已记录，非本次引入）。
- Challenger 现场用例见 checks/final-check.md（旧布局 fixture 迁移三态、探测优先级冲突、v11 缓存升 12 完整路径、老任务数据读写、干净 checkout 重建）。

## 证据

- 五 commit：3a868ac（P-002 分包+资源迁移）、5eb5e1e（P-003 commit 1 integrations）、7187c97（P-003 commit 2 plugins/magpie）、cfebc3a（P-004 布局机制+迁移）、本 commit（P-005 文档与终检）。
- 基线对比：P-001 1146+16 → P-005 1166+16（+20 = test_plugins.py 9 + test_layout_version.py 11），全绿，零回归（A-005 度量）。
- git mv 历史保留：`git show 3a868ac -M --summary` 计 37 个 rename 条目（resources/skills、resources/agents、runtime 三件套等均以 rename 记录，100% 相似度条目如 fstar-check.md 等零内容变更）。
- package-assets 契约核验：`resources/` 前缀的 38 个 destination（用户缓存契约面）新旧 manifest 完全一致（集合相等、sha256 逐条相等）；源路径变更是唯一差异（resources/skills/... → src/fstar/skills/resources/...）；worktree 79 条目 sha256 与工作树逐一复核通过；schema 仍为 `fstar.package-assets.v1`、cli_version 0.12.0 不变。
- doctor 一致性：同一命令迁移前后输出一致（P-002 baseline.md 复核段）；新探测点行为见 final-check.md。
- A-002 冒烟链路（2026-11-29 隔离环境实跑）：detect → available: True, magpie 0.1.5036；assist_install(choice="skip") → skipped；bind(route_skills, dry_run) → `fstar.magpie-routing.v1` 预览报告。
- 干净 checkout 可重跑：`git worktree add --detach /tmp/clean-checkout-p005 cfebc3a && node scripts/build-package.cjs` → 退出 0，重建 package-assets.json 与提交版逐字节一致（diff IDENTICAL）。
- v11 缓存升级完整路径：从 93db3dd 的旧 manifest 构造 v11 用户缓存 fixture → 新包 `migrate_layout` → migrated、cache manifest 获 layout_version 2、缓存内容可读（见 final-check.md Challenger 节）。
