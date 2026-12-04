"""The operations manual under ~/.fstar/manual/ (design 5.21, A-020).

commands.md is generated from the real argparse parser, so the manual and
the CLI cannot drift apart.
"""
from __future__ import annotations

from pathlib import Path

FILES = ("index", "commands", "phases", "modes", "tasks", "knowledge", "plugins", "init")

INDEX = """# fstar 操作手册

- [命令清单](commands.md)：24 个命令的参数与用途
- [阶段与出口](phases.md)：五阶段各检查什么
- [模式](modes.md)：discuss / quick / fix / full 的差别
- [任务与子任务](tasks.md)：task.json 字段、子任务、多仓库、分支
- [知识库](knowledge.md)：条目字段、触发器、质量门、inbox
- [插件](plugins.md)：PLUGIN.md 字段与脚本信任
- [初始化](init.md)：init 做什么、不做什么
"""

PHASES = """# 阶段与出口检查

| 阶段 | 出口要求 |
|---|---|
| clarify | prd 需求/验收标准已确认（指纹一致）、无阻塞待定、任务目录外无改动 |
| plan | design/plan 已确认；规划注释覆盖全部验收标准、编号合法、依赖无环 |
| work | verify 全绿（fix 需先有失败基线）；full 需 fstar-check 的 pass 结论；提交计划已确认且无计划外脏文件 |
| accept | 用户确认 accept；子任务全部完成/丢弃；验收与回归全过 |
| archive | inbox 候选已处理（apply 或明确跳过） |

退回：`fstar return <阶段> --reason ... --quote ...`，自该阶段起的确认全部过期。
"""

MODES = """# 模式

| 模式 | 阶段 | 建任务 | 适用 |
|---|---|---|---|
| discuss | clarify | 否 | 只聊，不落盘 |
| quick | clarify→work→accept | 否 | 一次说完目标与验收条件的小事 |
| fix | clarify→work→accept→archive | 是 | 修 bug，先红后绿 |
| full | 五阶段 | 是 | 完整交付 |

模式只升不降；discuss/quick 状态在 runtime/mode.json，`fstar mode --clear` 退出。
"""

TASKS = """# 任务与子任务

task.json 20 字段：id、name、title、mode、phase、category、createdAt、completedAt、
archivedAt、confirmations、agents、events、git、repos、dropped、plan、agenda、
verify、review、origin。

子任务只在 subtasks/ 目录、只有一层；plan 阶段 kind=subtask 的步骤在离开 plan 时
建目录；accept 阶段可建 --fix 修复子任务；父任务归档时子任务一并归档。
多仓库：task create --repo name=path@branch，验收命令在各自仓库执行，
离开 work 时逐仓库检查 git status。
分支：默认分支不归并；当前分支已有顶层任务时建议 --parent 或 --top。
"""

KNOWLEDGE = """# 知识库

条目字段：trigger（always/auto/path/manual）、description、paths、phases、agents、
source；正文一条只管一件事。项目级覆盖同名用户级条目。
注入顺序：状态块 → always 全文 → 当前阶段插件提示 → auto 描述 → 索引 → 手册指针，
单次预算 8,000 字符，超出的段降级为"路径+描述"。
候选：`fstar note add "原话" --scene 场景`；archive 阶段整理成提案，
`fstar note apply 提案.json --quote ...` 过质量门后写入。
导出/导入：`fstar export / import`；同步：`fstar sync --yes`（私有仓库）。
"""

PLUGINS = """# 插件

PLUGIN.md frontmatter：name、description、cli、mcp、skill、phases、install；
正文按阶段分节（## clarify 等）。
检测：cli 只读子进程 5 秒超时；mcp 查宿主配置（含网关前缀）；skill 查目录。
任一形态命中即视为已安装；结果缓存 runtime/plugins.json，会话开始时刷新。
脚本放 scripts/，独立进程运行；首次运行需用户确认并记指纹，改动后重新确认。
"""

INIT = """# 初始化

`fstar init [路径] [--storage ...]` 只建骨架：数据根、config.yaml、空 knowledge/、
索引标题。不写任何"待补"占位，不覆盖已有文件。
`--host-memory off` 在用户同意后仅写 .claude/settings.local.json 的
autoMemoryEnabled=false，其他键不动。
初始化后的首批知识由 AI 在对话中提案，经 `fstar note apply` 写入。
"""


def _command_docs() -> str:
    from .. import cli
    parser = cli.build_parser()
    lines = ["# 命令清单（自动生成，勿手改）", ""]
    action = next(a for a in parser._actions if hasattr(a, "choices") and a.dest == "command")
    for name in sorted(action.choices):
        sub = action.choices[name]
        parts = ["fstar %s" % name]
        for option in sub._actions:
            if option.dest in ("handler", "help") or option.__class__.__name__ == "_HelpAction":
                continue
            flag = (option.option_strings or [option.dest])[0]
            if option.nargs == "?":
                parts.append("[%s X]" % flag)
            elif option.nargs == "+":
                parts.append("%s X..." % flag)
            elif option.const is True:
                parts.append("[%s]" % flag)
            elif option.required:
                parts.append("%s X" % flag)
            else:
                parts.append("[%s X]" % flag)
        for positional in sub._actions:
            if positional.dest in ("handler",) or positional.option_strings:
                continue
            mark = "" if positional.required else "[]"
            body = ("<%s>" % positional.metavar) if positional.metavar else ("<%s>" % positional.dest)
            parts.insert(1, mark + body + mark if mark else body)
        lines.append("- `%s`" % " ".join(parts))
    return "\n".join(lines) + "\n"


def render_all(directory: Path) -> list:
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for name in FILES:
        path = directory / ("%s.md" % name)
        content = _command_docs() if name == "commands" else globals()[name.upper()]
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written
