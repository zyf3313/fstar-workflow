# fstar 工作流

给 AI 编码代理（Claude Code / Codex）用的任务工作流。核心思想一句话：

> **阶段由脚本推进，闸门由脚本检查，AI 只负责写内容和对话。**

AI 会混乱、会跳步、会"顺手"合并未确认的东西；fstar 把"现在在哪个阶段、还差什么才能走"
交给命令与 hook 脚本判定，AI 只产出内容，用户只说原话。

## 安装

```bash
npm install -g fstar-workflow
```

要求：Node 18+，Python 3.9+。装完在任何项目里 `fstar init` 即可（见下）。

## 让 AI 安装（推荐）

不想自己敲命令，把下面这段直接发给你的 AI 助手：

```text
请帮我安装并启用 fstar 工作流：
1. 运行 `npm install -g fstar-workflow`（需要 Node 18+ 和 Python 3.9+）。
2. 在这个项目根目录运行 `fstar init`，然后 `fstar install`（先给我看 --dry-run 预览，
   我确认后再执行）。
3. 完成后运行 `fstar doctor` 给我看健康报告，并解释接下来怎么开始一个任务。
```

AI 会先预览要写入的 hook、技能与受管块，经你确认后落盘，最后用 `fstar doctor` 自检。

## 五个阶段

clarify（澄清）→ plan（规划）→ work（实施）→ accept（验收）→ archive（归档）

每个阶段的出口条件由脚本检查，`fstar next` 不满足就拒绝并说明缺什么：

- **clarify**：需求与验收标准经用户确认（原话 + 章节指纹）；无阻塞性待定。
- **plan**：design/plan 经确认；规划注释覆盖全部验收标准、依赖无环。
- **work**：验收命令全绿（fix 任务先固化"失败基线"）；独立审查有结论；提交计划经确认。
- **accept**：用户验收确认；子任务全部完结。
- **archive**：知识候选处理完毕。

验收标准的写法是"一句结果 + 一条命令"，`fstar verify` 逐条执行，退出码 0 即通过；
改了代码或测试后旧结果自动失效，必须重跑。

## 四种模式

| 模式 | 阶段 | 建任务 | 适合 |
|---|---|---|---|
| discuss | clarify | 否 | 只聊，不落盘 |
| quick | clarify→work→accept | 否 | 一条消息说清目标和验收的小事 |
| fix | clarify→work→accept→archive | 是 | 修 bug，先红后绿 |
| full | 五阶段 | 是 | 完整交付，可并行派子任务 |

模式只升不降。quick 的状态在机器本地，不建目录。

## 宿主接入（5 个 hook）

安装后 fstar 注入一个固定的 `<fstar-state>` 块：当前模式、阶段、本阶段允许做什么、
出口还差什么、下一步建议——都由脚本算出，不是 AI 写的。pre-tool 会在未选模式时拒绝
改代码、在 clarify/plan 拒绝写任务目录外的文件、在内存不足时拒绝派子 agent。
没初始化 fstar 的项目一切照旧，hook 静默放行。

## 附属能力（都是扩展，不进内核）

- **3 个角色**：fstar-research（只读调研）、fstar-implement（限定范围实施）、
  fstar-check（独立审查，结论以 `FSTAR-REVIEW:` 行回写）。
- **6 个技能**：clarify / plan / work / archive / create / bug，每个不超过 3KB。
- **插件**：一张 PLUGIN.md 卡片告诉 AI 某个市面工具怎么用；cli/mcp/skill 三种形态
  自动检测，脚本需用户信任后才运行。codegraph、Magpie 等都以插件卡片接入。

## 知识库

一条知识是一个 markdown 文件：触发器（always / auto / path / manual）+ 描述 + 正文。
项目级覆盖同名用户级。注入有预算（8,000 字符），装不下自动降级为"路径 + 描述"。
过程中听到值得长期记住的话就 `fstar note add "原话"`，归档时整理成提案一次性确认入库。

## 从 0.14 升级

见 [docs/migration-0.14-to-0.15.md](docs/migration-0.14-to-0.15.md)：先预览再迁移，
留快照可回滚。

## 命令一览

24 个命令的完整参数看生成的手册：`~/.fstar/manual/commands.md`（`fstar install` 生成）。
常用：`fstar mode / task create / confirm / next / verify / accept / archive / state / doctor`。

## 开发与测试

```bash
git clone https://github.com/zyf3313/fstar-workflow.git
cd fstar-workflow
PYTHONPATH=src:. python3 -m unittest discover -s tests -t .   # Python 内核
node --test tests/test_package.cjs                              # 打包
```

Python 3.9+ 标准库内核 + Node 启动器，无第三方依赖。
