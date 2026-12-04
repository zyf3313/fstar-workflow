---
name: fstar-bug
description: "用户报告 fstar 自身问题时使用：问清三件事、收集 doctor 结果、生成与提交 issue。"
---

# 报告 fstar 的问题（fstar-bug）

## 问清三件事
1. 你做了什么（命令或操作序列）？
2. 期望发生什么、实际发生了什么（贴原文）？
3. 环境：fstar 版本（`fstar --version`）、宿主（Claude Code/Codex）、系统。

## 收集
`fstar doctor` 的输出、`~/.fstar/runtime/projects/<编号>/hook.log` 最近 20 行、复现命令。不要贴用户数据或密钥。

## 生成与提交
`fstar bug` 生成报告（含以上内容）并给出链接；用户确认后 `fstar bug --submit` 用 gh 提交（gh 不可用时把报告内容给用户，让其手动开 issue）。
