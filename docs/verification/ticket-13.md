# Ticket 13 · Create 多图上传与玩法素材

2026-12-09 按 [故事 S3](../story-acceptance.md#s3--创作者生成并预览)和[代码验收规范](../CODING_STANDARDS.md)验证 [GitHub #6](https://github.com/74tutututu/arcade-studio/issues/6)。基线为 `8abf300`。浏览器使用独立 Docker Compose 数据卷，模型为视觉开启的 MiniMax-M4。

## Create 和试玩

从 Create 同时选择五个文件，其中 `corrupt.jpg` 占图 3。提交后在同一页面看见该文件名和格式错误。移除它并选择 `goldfish.webp`，图 1、2、4、5 的文件和编号保持，金鱼补到图 3。修正后页面进入任务 `638411af-6102-4985-994f-6fba88d22d00`，任务详情保留五个编号和文件名。

策划从一张编号拼图把图 1 识别为浅橙色圆底里的卡通猫、图 2 识别为有月亮和山的池塘夜景、图 3 识别为橙红金鱼。草稿 `ad3a3aeb-1398-4993-aace-ca65a4af0e32` 自动加载《月塘拾鱼》。预览显示左下主角、全屏池塘背景和居中的金鱼按钮。点击「收集金鱼」一次后，平台显示「这一局结束」，浏览器收到 `{type: "GAME_OVER", score: 1, won: true}`。

| 编号 | 私有原件 | 草稿用途 |
|---|---|---|
| 1 | `apricot-cat.png` | 左下主角，`assets/image-1.png` |
| 2 | `moonlit-pond.jpg` | 池塘背景，`assets/image-2.png` |
| 3 | `goldfish.webp` | 可点击道具，`assets/image-3.png` |
| 4 | `bonus-star.png` | 策划未选用 |
| 5 | `red-buoy.jpeg` | 策划未选用 |

私有 MinIO 对象与五个本地文件的 SHA-256 逐一匹配，MIME 类型和实际格式一致，匿名读取均返回 403。清单仅列出图 1、2、3。三份游戏 PNG 的像素与原图一致，图 1 和图 3 保留透明通道。

## 边界和回归

- 通过 Nginx 提交五张各 5 MiB 的 PNG 返回 201。其中一张增加 1 字节后返回 400，错误包含 `one-byte-over.png`。
- PostgreSQL 和 MinIO 集成测试覆盖损坏、格式不符、单图超限、六图、缺失素材编号、部分原件写入失败回滚，以及历史单图任务。使用固定模型输出覆盖编号拼图、关闭视觉时用编号生成、未指定素材用途时自动挑图、逐图裁边与改色、只在注释中写路径时进入修复。
- 后端 pytest 全量运行 97 项，应用相关断言 96 项通过，草稿清单 URL 测试写死了默认端口。改用当前配置后，该测试和三项多图定向回归均通过。前端 Vitest 11 项通过，TypeScript 检查、生产构建、Ruff 和 mypy 通过。
- Ego Browser 的截图调用超时。本次保留任务编号、模型步骤、对象核对及浏览器结算记录。[试跑日志](ticket-13-live.log)
