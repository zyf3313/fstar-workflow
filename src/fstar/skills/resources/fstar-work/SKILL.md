---
name: fstar-work
description: "实施阶段的推进方式：并行派发、verify、独立审查、提交计划；fix 的先红后绿；卡住时怎么办。"
---

# 实施（work）

## 怎么干
quick/fix/无并行需求的 full：主 agent 直接实现（C-054）。大任务中 parallel=yes 的步骤派 fstar-implement，派发说明里写明：`文件范围：src/a.py,src/b.py`（pre-tool 据此拦截越界改动）。

## 验收
`fstar verify` 逐条跑验收命令并记入 task.json；改动测试文件或命令后需重跑。多仓库任务命令在各仓库执行。

## fix 的先红后绿（ADR-019）
进入 work 先 `fstar verify --baseline`，必须得到失败结果才算固化了复现基线；修复后 `fstar verify` 必须全绿。不通过 revert 代码来造红。

## 最终审查（full 模式）
派 fstar-check 独立审查，其结论行写入 task.json 的 review；没有 pass 结论不能离开 work。

## 提交计划
列出要提交的文件清单给用户确认：`fstar confirm commit-plan --keep 路径1 --keep 路径2 --quote "..."`。计划外的脏文件会被出口检查拦下。

## 卡住时
需求变了：`fstar return clarify --reason ... --quote ...`；做不下去：`fstar drop --reason ... --quote ...`（可 `--revive` 恢复）。
