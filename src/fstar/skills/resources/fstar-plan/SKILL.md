---
name: fstar-plan
description: "design.md 与 plan.md 的写法、规划注释格式、什么时候拆子任务；附简版与完整版模板。"
---

# 规划（plan）

## 简版还是完整版（C-184）
- 简版：小改动不需要单独设计，design 并入 plan.md 开头的「设计要点」一节，`fstar confirm design` 与 `fstar confirm plan` 都指向该文件即可（先与用户说明）。
- 完整版：有架构取舍、多模块改动或需要 ADR 时，分开写 design.md 与 plan.md。

## 规划注释（固定格式，脚本解析）
`<!-- fstar:step id=S01 kind=item parallel=no covers=A-001 files=src/a.py depends=- -->`
- kind：item（自己做）或 subtask（建子任务，离开 plan 时自动建目录，加 name=）。
- parallel=yes 的步骤可以派 fstar-implement 并行；covers 必须覆盖全部验收标准；depends 只能引用已定义的编号，无依赖写 `-`。
- 有未覆盖的验收标准、编号不合法或依赖成环时，`fstar next` 拒绝离开 plan。

## 什么时候拆子任务
可独立验收、可并行、改动范围清晰时拆；其余保持 item。子任务只有一层。

## 完整版模板
design.md：背景 → 目标与非目标 → 方案（含取舍）→ 关键决策（每条：背景/决定/替代方案）→ 风险。
plan.md：设计要点（简版时）→ 步骤注释列表 → 每步的正文（做什么、改哪些文件、怎么验证）。

## 确认
设计与规划念给用户：`fstar confirm design --quote "..."`、`fstar confirm plan --quote "..."`，然后 `fstar next` 进入 work。
