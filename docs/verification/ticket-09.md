# Ticket 09 · MiniMax M4 猫图主角验收

2026-12-09，用仓库的 `seed_assets/cat.png` 从 Create 页新建一条 S3 生成任务。创意要求用上传图作为可控制的主角，方向键左右移动，30 秒内接到 3 条鱼获胜。worker 使用 RightAPI 的 `MiniMax-M4`，开启 `LLM_VISION`，推理档位为 `low`，输出上限为 32768 tokens。

| 检查 | 实际结果 |
| --- | --- |
| 任务和版本 | `ccbff8e8-43b1-49ed-9139-5287659c95cf` 达到 `succeeded`，生成草稿版本 `164e9e21-9c57-495f-a98b-278f10a2f71c`。策划和实现均记录 `MiniMax-M4`，校验 `PASS`，打包成功。 |
| 图像识别 | 策划读出了橘色毛、绿色眼睛、粉色内耳和向右上方卷起的尾巴，创意文本未提供这些特征。 |
| 游戏包 | 清单声明 `assets/player.png`，包内 PNG 与上传文件逐字节一致。生成代码给 `catImg.src` 赋该相对路径，并用 `ctx.drawImage` 按玩家坐标绘制。 |
| 浏览器预览 | 重玩后画布底部中央显示猫图。按住左方向键，猫图移到左侧，计时器和落鱼持续运行。截图记录移动后的画面。 |

![左移后，上传的猫图显示为玩家主角](ticket-09-cat-sprite.png)

## 回归与审查

- 在 Compose 的真实 PostgreSQL 和 MinIO 上挂载当前 `backend`，运行 `python -m pytest -q -p no:cacheprovider`，67 项通过。针对性测试覆盖视觉开关两态、仅写「猫头贴图」的策划输出、实现和修复的提示、错误回显内联图像，以及供应商流式输出截断。
- 重建的 worker 镜像内执行 `ruff check --no-cache app tests`、`ruff format --no-cache --check app tests` 和 `mypy --cache-dir /tmp/arcade-mypy`，全部通过。
- Standards 和 Spec 以 `115f5f8` 为起点审查。复核确认截断输出进入重试、任务详情和日志清除内联 PNG、创意原文保留主角要求、Mock 实现与修复正常分流。

验收结束后清理了临时账号、草稿和 4 个存储对象。预览截图记录了主角渲染和移动，本次没有复验完整胜负流程。
