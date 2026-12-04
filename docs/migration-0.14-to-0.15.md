# 从 0.14 升级到 0.15

## 0.15 变了什么

- **五个阶段、四种模式**：clarify → plan → work → accept → archive；discuss / quick /
  fix / full。阶段只能逐步前进，出口条件由脚本检查（`fstar next` 拒绝并说明原因）。
- **确认制**：需求、验收标准、设计、规划、提交计划、验收都要用户原话确认
  （`fstar confirm ... --quote "原话"`），并记录内容指纹；内容一变确认即失效。
- **验收 = 命令退出码**：prd.md 里每条验收标准是"一句结果 + 一条命令"，`fstar verify`
  执行并记录；代码或测试变了必须重跑。fix 任务进入 work 先 `fstar verify --baseline`
  固化失败基线（先红后绿）。
- **task.json 精简为 20 个字段**（数据模式 2）；租约、扩展包、统一验收、跨项目主子任务、
  doc-edit 防覆盖、evidence/correction/acceptance 命令均已删除。
- **hook 收为 5 个**：session-context / prompt-context / pre-tool / worker-result /
  turn-end；未初始化的项目全部静默放行。
- **资源收为 3 个角色 + 6 个技能**；Magpie 接入代码移出内核，改以插件卡片方式配合。
- **知识库统一格式**：触发器 + 描述 + 正文；项目级覆盖用户级；两步沉淀
  （过程中记候选原话，归档时提案一次确认）。
- **命令收为 24 个**；操作手册（`~/.fstar/manual/`）由安装器生成，命令清单与 CLI 同源。

## 升级步骤

```bash
npm install -g fstar-workflow@latest
cd <你的项目>
fstar update --dry-run        # 预览：要删的旧角色/技能、hook 变化、受管块
fstar update                  # 确认后执行；只删 fstar 安装且未被你改过的文件
fstar migrate --dry-run       # 预览任务迁移（schema 1 → 2）
fstar migrate --to-schema 2   # 执行；原 task.json 快照留档
fstar doctor                  # 健康报告
```

迁移规则：活跃任务按映射表改写（in_progress→work 等），归档任务不动；
没有新格式 prd.md 的任务退回 clarify，由 AI 依据旧 clarify.md 重写 prd.md 后再确认推进；
迁移后所有确认清空，下一次 `fstar next` 会列出需要补确认的项（C-181）。

## 回退到 0.14

```bash
npm install -g fstar-workflow@0.14.0
cd <你的项目>
fstar migrate --rollback <编号>   # 从快照恢复 task.json，schema 标记回 1
fstar update                      # 恢复 0.14 的 hook 与资源
```

迁移编号见 `fstar migrate` 的输出或 `.fstar/migrations/<编号>/manifest.json`。
