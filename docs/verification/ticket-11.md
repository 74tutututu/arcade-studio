# Ticket 11 · 上传素材按创意生成改色版本

2026-12-09 用开启视觉的 MiniMax M4 验收。上传一张由 `seed_assets/cat.png` 加白边制成的测试图，明确要求将猫图本身改成橙色 `#FF7800`、蓝色 `#0055FF`、紫色 `#A020F0`，并用作 3×3 教学三消的棋子。[GitHub #3](https://github.com/74tutututu/arcade-studio/issues/3)

| 检查 | 实际结果 |
| --- | --- |
| 真实生成 | 任务 `394ea470-b96e-40bc-af76-4edf133038b5` 达到 `succeeded`，草稿版本为 `0410367f-708f-49cd-a581-e206a73ee488`。策划识别出卡通猫、圆形背景和明显的白边，实现与修复均收到策划的 `asset_usage` 和变体路径。 |
| 素材处理 | 外缘由 `768×768` 裁至 `504×502`。清单和 HTML 引用了 `assets/player.png`、`assets/player-ff7800.png`、`assets/player-0055ff.png` 和 `assets/player-a020f0.png`。四张 PNG 均通过 HTTP 读取，哈希各异，尺寸和 Alpha 通道一致。草稿预览可以辨认三种颜色的同一只猫。 |
| 同类型消除 | 依次点击第 1 行第 2 列、第 2 行第 2 列，交换后首行三枚蓝猫淡出。比分从 0 升至 100，平台收到 `GAME_OVER`，其中 `won=true`，`score=100`。 |
| 原图 | 私有 MinIO 上传对象与本地测试图的 SHA-256 一致，均为 `521b750f575df28087e0c44193bc248d288ca1f972bb80711cf7d29237f83e9a`。 |
| 默认行为 | 集成测试验证仅要求更改底牌或保留原色时会使用原色素材。#2 的裁边、保留背景和 16 位 PNG 回退用例通过。 |

![橙、蓝、紫三种猫棋子出现在草稿预览中](ticket-11-recolored-board.png)

![三枚蓝猫消除，首行清空并显示获胜](ticket-11-cleared-row.png)

![草稿预览显示本局结束和得分 100](ticket-11-match-won.png)

## 回归和审查

- Compose 后端 `python -m pytest -q -p no:cacheprovider` 通过 77 项。改色和裁剪的 10 项定向回归全部通过。
- `ruff check --no-cache app tests`、`ruff format --no-cache --check app tests` 和 `mypy --cache-dir /tmp/arcade-mypy` 均通过。
- Standards 和 Spec 审查以 `611012f` 为基线。改色文件路径传入实现和修复步骤，缺少变体引用时会触发修复。回归测试覆盖显式中文改色、紧贴中文的色值、底牌颜色以及否定表达。

首次真实生成暴露了改色来源末尾带中文句号时的匹配问题，修复后已加入回归测试。重跑时校验发现首次生成的 HTML 缺少原色素材引用，模型修复后通过。两次试跑的测试账号、草稿和存储对象均已清理。
