---
name: fstar-archive
description: "归档阶段：从对话提炼长期候选、写知识提案、note apply 的格式与字段。"
---

# 归档（archive）

## 两步沉淀
1. 过程中随时 `fstar note add "用户原话" --scene 场景` 记候选（只记原话，不展开）。
2. archive 阶段把候选整理成提案，一次念给用户确认后 `fstar note apply 提案.json --quote "..."`。

## 提案格式（JSON 数组）
```json
[{"name": "entry-name", "level": "user|project", "action": "create|update|delete",
  "meta": {"trigger": "always|auto|path|manual", "description": "一句话",
           "paths": "src/**", "phases": "work", "agents": "fstar-implement",
           "source": "conversation:任务名"},
  "body": "正文"}]
```
- trigger：always 每次注入（合计有预算）；auto 按阶段/agent 注入描述；path 按改动路径；manual 只进索引。
- 项目级覆盖同名用户级条目。质量门拒绝：重名、正文高度相似、always 超预算、字段非法。

## 归档
`fstar archive` 把任务（含子任务）移入 archive/年-月/，登记的子仓库解除。inbox 有未处理候选时会拦下，先 `fstar note list` 处理。
