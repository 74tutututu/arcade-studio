# Ticket 11 · 上传素材按创意生成改色版本

2026-12-09 用开启视觉的 MiniMax M4 验收 [GitHub #3](https://github.com/74tutututu/arcade-studio/issues/3)。上传一张 `seed_assets/cat.png`，明确要求将猫图本身改成橙色 `#FF7800`、蓝色 `#0055FF`、紫色 `#A020F0`，并用作 3×3 教学三消的棋子。

| 检查 | 实际结果 |
| --- | --- |
| 真实生成 | 任务 `394ea470-b96e-40bc-af76-4edf133038b5` 达到 `succeeded`，草稿版本为 `0410367f-708f-49cd-a581-e206a73ee488`。 |
| 素材处理 | 打包摘要记录外缘由 `768×768` 裁至 `504×502`，并生成 `assets/player-ff7800.png`、`assets/player-0055ff.png` 和 `assets/player-a020f0.png`。草稿预览可以辨认三种颜色的同一只猫。 |
| 同类型消除 | 依次点击第 1 行第 2 列、第 2 行第 2 列，交换后首行三枚蓝猫消除。游戏显示得分 100 并判定获胜，预览接收到了结束结果。 |
| 原图与默认行为 | 集成测试通过任务 API 和对象存储验证原始上传文件逐字节保留、改色版本沿用原 PNG 透明通道。仅更改底牌或明确要求保留原色时，不生成改色版本。#2 的裁剪、背景保留和 16 位 PNG 回退继续通过。 |

![橙、蓝、紫三种猫棋子出现在草稿预览中](ticket-11-recolored-board.png)

![三枚蓝猫消除，首行清空并显示获胜](ticket-11-cleared-row.png)

![草稿预览显示本局结束和得分 100](ticket-11-match-won.png)

## 回归和审查

- Compose 后端 `python -m pytest -q -p no:cacheprovider` 通过 77 项。改色和裁剪的 10 项定向回归全部通过。
- `ruff check --no-cache app tests`、`ruff format --no-cache --check app tests` 和 `mypy --cache-dir /tmp/arcade-mypy` 均通过。
- Standards 和 Spec 审查以 `611012f` 为基线。改色文件路径传入实现和修复步骤，缺少变体引用时会触发修复。回归测试覆盖显式中文改色、紧贴中文的色值、底牌颜色以及否定表达。

验收试玩发生在草稿预览中。试玩完成后清理了本次临时任务及其素材，保留上述截图和记录。
