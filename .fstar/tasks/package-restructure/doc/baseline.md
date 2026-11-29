# 测试基线实测（P-001）

- 实测时间：2026-11-29，分支 feat/package-restructure（基于 93db3dd 之后的任务工作区，代码未动）。
- 环境：Python 3.9.6、Node v24.14.0、macOS（Darwin 27.2）。

## Python 侧（unittest discover）

- 命令：`PYTHONPATH=src python3 -m unittest discover -s tests`
- 结果：**Ran 1146 tests in 158.369s — OK**（0 失败，0 错误，0 跳过输出）。
- 与上一任务报告基线 1146 一致；与 design §7.2 的 grep "def test" 估计 1125 相比多 21，差异来源：grep 静态计数与 unittest 实际发现（参数化/循环生成的用例、类继承展开）口径不同，以实跑 1146 为准。

## Node 侧（test_package.cjs）

- 命令：`node --test tests/test_package.cjs`
- 结果：**tests 16 / pass 16 / fail 0**。

## 基线口径

- 合计：**1162 用例，全部通过，0 失败**。
- 后续步骤（P-002 起）以此为对照：数量不减、全绿为完成判据。

## P-002 后复核（2026-11-29，分包迁移完成后）

- Python：`Ran 1146 tests — OK`（与基线同数量同通过）。
- Node：`node --test tests/test_package.cjs` → tests 16 / pass 16 / fail 0（与基线一致）。
- bin 冒烟：`bin/fstar.cjs --version` 输出 `fstar.version.v1` schema（resource_version selected 11 来自本机用户 pin，预期行为）；`bin/fstar-hook.cjs session-context` 输出 host 文本，退出码 0。
- doctor：与迁移前（HEAD）输出完全一致（本机用户缓存 11 缺 steward 卡的 RESOURCE_MISSING 为迁移前既有状态，非本次引入）。
- 残留 grep：`from fstar.<旧顶层模块>` / `import fstar.<旧模块>` 在 src、tests、scripts、bin 中零残留。
