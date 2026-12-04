---
name: fstar-create
description: "引导用户制作长期资产：知识条目、skill、agent、插件 PLUGIN.md；字段说明与写准 description。"
---

# 制作长期资产（fstar-create）

## 先问三件事
用户重复在做什么？希望 AI 在什么时候自动想起来？放在用户级还是项目级（跨项目用 user，绑定本仓库用 project）？

## 知识条目
最轻的资产。字段见 fstar-archive；写法要点：一条只管一件事，正文给可执行的动作而不是态度。

## skill
目录 + SKILL.md（frontmatter：name、description）。description 是触发面：写清楚「什么时候用」，用户下次说类似的话才会命中。正文写步骤与判断标准，不超过 3KB，长的拆 references。

## agent（角色卡）
单文件 markdown：定位、可用工具、边界（能改什么不能改什么）、返回格式。fstar 的三张卡（research/check/implement）是范例。

## 插件
目录 + PLUGIN.md（frontmatter：name、description、cli、mcp、skill、phases、install），正文按阶段分节（## clarify 等）。cli 是只读探测命令；mcp/skill 填名称，检测自动做。脚本放 scripts/，运行前需用户信任。

## description 的写法
「动作 + 场景 + 触发词」，例：把 PRD 的验收标准写成一句结果 + 一条命令；用户要求写验收标准或 prd 时使用。
