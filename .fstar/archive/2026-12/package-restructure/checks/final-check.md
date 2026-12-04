# Final check: package-restructure（P-005 独立检查）

- 检查者：fstar-check（独立于实施方 P-002/P-003/P-004 的派发；本检查由独立 check 角色执行，非生产者本人）。
- 日期：2026-11-29。分支 feat/package-restructure，HEAD cfebc3a。
- 依据：criteria.md A-001~A-005、plan.md P-005、design.md。
- 全量回归（本检查独立复跑）：`PYTHONPATH=src python3 -m unittest discover -s tests` → **Ran 1166 tests in 163.302s — OK**；`node --test tests/test_package.cjs` 与 `npm run test:package` → **16 pass, 0 fail**。对照 P-001 基线 1146+16：净增 20（test_plugins.py 9 + test_layout_version.py 11），零回归。
- 本次检查为最终检查：read_only，无 changed_paths（检查阶段未修改任何交付物；walkthrough.md 与本报告为检查/交付文档产出，非对既有交付的修改）。

## A-001 分包结构落地 — 通过

- 目录实核：`src/fstar/` 下 core/（models、store、evidence、tasks、dispatch、config、project、knowledge、crossproject、learn_bridge、content、extensions —— knowledge.py 在 core，符合条目）、skills/（resources 迁入 + registry.py）、agents/（hooks.py、inject.py、__main__.py、registration 数据 + resources/ 角色卡与 runtime 三件套）、plugins/；`integrations/` 与 src 并列且 claude_code/ codex/ 分开摆放；cli.py 单文件未拆。
- 验证：全量 1166 Python 测试通过；`fstar doctor` 退出码 0、read_only、无 pending 事务（本机用户根为旧 layout-1 安装，doctor 如实报 LAYOUT_VERSION_MISSING 并给修复命令——这是 A-004 机制正常工作，非失败）。
- import 链完整性：`from fstar.tasks|magpie|hooks|inject...`、`from .runtime`、`fstar.runtime.` 等旧路径在 src/tests/bin/scripts grep 零残留（详见 Challenger 节）。mock.patch 挂载点全量枚举核对：所有 patch 目标均指向新布局（fstar.agents.inject.*、fstar.core.store.*、fstar.install.installer.*、integrations），无一指向旧路径。

## A-002 插件接口骨架与 magpie 迁入 — 通过

- `plugins/base.py`：Plugin Protocol 固定接口（name/version/capabilities/detect/assist_install/bind + 可选 unbind），工厂模式——接口统一定义、各插件自主实现（@runtime_checkable Protocol + dataclass 结果类型）。
- `plugins/__init__.py`：`get_plugin(name)` 工厂；`registry/__init__.py` 显式清单（无动态扫描、无 entry_points）；magpie 主体在 `registry/magpie/integration.py`，bind 为薄门面（action 分发到原函数，kwargs 原样透传，不改内部签名——design §3.3 取消落实）。capability_adapters.py 迁入 plugins/。
- 测试：test_magpie/test_installer/test_external_host_upgrade 全量通过且未改断言（1166 全绿含之）；tests/test_plugins.py 9 用例通过（工厂返回、detect→assist_install(skip)→bind、插件异常降级）。
- 手动冒烟完整链路（隔离环境，2026-11-29）：`detect(user_root)` → available: True, version "magpie 0.1.5036"；`assist_install(choice="skip")` → action "skipped"（插件不自主决策）；`bind(action="route_skills", ..., dry_run=True)` → `fstar.magpie-routing.v1` 预览报告正常返回。
- 未做第二个插件（符合"本期不做"边界）。

## A-003 一次性完整迁移 — 通过

- `install/migrate.py` `migrate_layout`：覆盖已安装场景的三个写入面（快探针、安装 manifest、各缓存版本 manifest）；幂等（已在目标布局 → `noop`）；dry-run 只报告不写（现场验证：dry-run 后探针文件不存在）。
- 自动路径：`fstar update` 在布局落后时于 planning 前自动跑迁移（installer.py:3379-3383，dry-run 模式同样报告）；test_layout_version.py `test_update_runs_layout_migration_automatically` 覆盖。
- 卸载重装路径文档：README 记录两条升级路径与 stale-resources 归档语义（commit cfebc3a 正文确认）。
- 旧布局环境验证：隔离 fixture（layout-1 用户根：version 指针 11、v11 缓存目录、无布局标记）跑迁移 → `migrated`、探测点全部落位、resource_version 11 保留不变（缓存契约未动）；再跑 doctor 类检查（`_doctor_layout`）无 LAYOUT 告警。test_layout_version.py 全套 11 用例通过。

## A-004 布局版本机制 — 通过

- `PACKAGE_LAYOUT_VERSION = 2` 在 `src/fstar/__init__.py`（含变更规则注释）。
- 三处探测点齐全：`layout-version` 快探针、`.install-manifest.json` 的 `layout_version`、项目 `config.yaml` 可选 `layout_version`（`project_layout_version`）。
- `fstar update` 检测落后自动迁移（见 A-003）；doctor `_doctor_layout`（installer.py:2619）四类 finding 各带修复命令（MISSING/OUTDATED/MISMATCH/AHEAD），现场构造 probe=2/manifest=1 成功触发 `LAYOUT_VERSION_MISMATCH`。
- stale 清理："当前版本 + 结构版本号"保留窗口（keep=2 = effective + 1 个回滚版）；现场验证 11/10/9 三版 → 仅 9 进 stale、11 与 10 保留；归档为移动（install-backups/stale-resources-<date>/），dry-run 先列清单、非 TTY 无 --confirm/--yes 时 `confirmation_required` 拒绝不猜测。
- 模拟旧布局环境测试用例（test_layout_version.py 11 项，含探测、迁移、回滚、update 自动、doctor、prune 门控）全部通过。

## A-005 兼容性 — 通过

- 全量 1166+16 全绿（数量不低于基线且无失败），为"无破坏性变更"的整体度量。
- 老任务数据在新包下读写（现场验证）：隔离 fixture 用 initialize_project 建 project-shared 项目，手写旧式 task.json（schema_version 1、全部 26 个 TASK_FIELDS、无新可选字段）→ 新包 `TaskStore.read` 正常读出；写回（meta 增字段）→ 再读 roundtrip 成功。旧字段零 unknown 告警。
- 用户缓存契约：package-assets.json `resources/` 前缀 38 个 destination 新旧（93db3dd vs cfebc3a）集合相等且逐条 sha256 相等——缓存布局逐字节一致；schema 字符串 `fstar.package-assets.v1` 与 cli_version 0.12.0 不变；`fstar.version.v1` 输出 schema 不变。
- v11 缓存升 12 完整路径（隔离 fixture）：按旧 manifest 从 93db3dd 构造真实 v11 用户缓存 → 新包 layout 迁移 → 缓存内资源（如 fstar-check SKILL.md）经新代码可读，缓存 manifest 获 layout_version 2，resource_version 保持 11（升级版本是 update 的职责，迁移不越权）。

## Challenger 结论（反例/边界用例，结构重构 → 全量对抗）

| 反例 | 结果 |
|---|---|
| import 链残留（旧路径 grep） | 零残留。`from fstar.tasks/magpie/hooks/inject/store/models/content/installer`、`from .runtime`、`fstar.runtime.` 在 src/tests/scripts/bin 全量 grep 无命中（仅 __pycache__ 二进制旧缓存命中，非源码）。mock.patch 挂载点全量枚举（40+ 目标）全部指向新布局。 |
| 迁移脚本幂等 | 通过。已在目标布局的 root 重跑 → `noop`，无多余写入。 |
| 迁移中断恢复 | 通过。mock 第一次 manifest 写抛错 → journal.restore() 回滚（probe 未落、manifest 无 layout_version）→ 重跑 `migrated` 成功。既有 test_migrate_layout_rolls_back_journal_on_failure 覆盖同一机制。 |
| 迁移回滚 | 通过（同上）。三步写入全部经 journal.record_write 记录快照，异常路径 restore。 |
| plugin registry 对未注册名 | `get_plugin("nonexistent")` → `KeyError: unknown plugin: nonexistent (registered: ['magpie'])`，消息含已注册清单；docstring 明确调用方按"无此插件"降级走 fallback，不崩溃核心流。 |
| integrations re-export 与 mock.patch 挂载点一致性 | `integrations/__init__.py` re-export 完整（get_adapter/read_settings/append_hook/remove_owned_hooks/find_hook_group/hook_commands/launcher_installed/HOOK_SEMANTICS 等）；installer 经 `from integrations import get_adapter` 消费；`get_adapter("ghost")` → `DomainError("unknown_host")` 含支持清单，不猜测。测试 patch 目标无一处指向旧 registration 模块。 |
| package-assets destination 与旧版对比（P-002 声称一致） | **核验通过**。`resources/` 前缀（用户缓存契约面）38 条 destination：集合相等、sha256 逐条相等、无增无减。非 resources/ 的 44 条公共 destination 中仅 4 条内容变化（bootstrap/hook/__init__/cli.py，均为本任务有意修改）；source 路径变化不影响缓存。worktree 79 条 sha256 与文件实hash 全部复核一致。 |
| 布局探测三处优先级冲突 | probe 优先：probe=1/manifest=3 → detected 1；probe 损坏（garbage/blank）→ 回落 manifest；probe=3（ahead）→ layout_outdated=False（不再触发迁移）；probe/manifest 不一致 → doctor 报 MISMATCH 而非静默。语义一致、无歧义路径。 |
| build-package.cjs 干净 checkout 可重跑 | 通过。`git worktree add --detach /tmp/clean-checkout-p005 cfebc3a` → `node scripts/build-package.cjs` 退出 0，重建 package-assets.json 与提交版逐字节一致（diff IDENTICAL），工作树无残留改动。 |
| 老 .fstar 布局项目在新包下读写 | 见 A-005：旧式 task.json 读写 roundtrip 成功（隔离 fixture）。 |
| 非 TTY prune 无确认 | `confirmation_required` DomainError，拒绝执行而非猜测（design §4.4 静默禁止）。 |

## 影响检查（memory 规则：不只跑测试）

- 安装/升级链路：test_installer、test_external_host_upgrade、test_global_resources 全绿；v11→新包完整路径现场验证（A-005 节）。
- hooks/注入链路：test_hooks 全绿；bin/fstar-hook.cjs session-context 冒烟退出 0。
- doctor：本机实跑一致（P-002 baseline 复核段），新增布局项行为经隔离 fixture 验证。
- worktree/共享数据根：test_worktree_identity、test_worktree_shared_root 全绿。
- 发版面：README 结构说明与两条升级路径已就位；npm 发版留给用户（未执行）。

## 修复记录

- 检查过程未发现需要修复的缺陷。无 changed_paths（最终检查，read-only）。

## 未覆盖项（如实报告）

1. **真实用户环境迁移**：本机 `~/.fstar` 为 layout-1 旧安装，终检未对其执行真实 `fstar update`（避免动用户数据）；机制经隔离 fixture + doctor 只读探测双重验证。待用户自跑 `fstar update` 完成真实迁移。
2. **npm 发布后真实包安装**（`npm install -g fstar-workflow@0.12.x` 后的 bootstrap/资源解包）：源码级与 npm run test:package（16 项，含 packaged 布局测试）已覆盖，真实 registry 安装留给发版后用户验证。
3. 第二个插件（未实现，criteria 明确本期不做，非缺陷）。
