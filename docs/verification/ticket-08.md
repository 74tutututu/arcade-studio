# MiniMax-M4 单图三消实测 · 2026-12-09

本次验收覆盖单张 PNG 的识别、游戏生成和桌面浏览器试玩。任务通过平台 Create API 发起，模型通过 RightAPI 的 Chat Completions 接口调用。

| 检查 | 观测结果 |
|---|---|
| 网关与模型 | 当前凭据请求 `https://api.site/v1/models` 返回 200，列表含 `MiniMax-M4`。worker 读到的 `LLM_BASE_URL` 为 `https://api.site/v1`，`LLM_VISION=true`。 |
| 单图盲测 | 测试图为蓝底、黄色圆形、随机数字 323。提示词只要求读取图片，响应为 `323 — yellow circle`。 |
| 第一次完整任务 | 策划读出了 323。实现步骤两次收到 `Upstream returned reasoning without an answer or tool call`，任务以失败结束。 |
| 成功任务 | `7621031b-73c5-407a-ae61-a0d7b999f0a8`。参数为 `LLM_REASONING_EFFORT=low` 和 `LLM_MAX_TOKENS=32768`。约 107 秒内完成策划、实现、校验及打包。此对照没有单独测量每项参数的影响。 |
| 图像应用 | 玩法说明主动写出数字 323。棋盘将原图用作一种棋子。清单、HTML 和 PNG 能从对象存储读回，PNG 与上传文件逐字节一致。 |
| 浏览器试玩 | 从零分开始，依次点击第 1 行第 2 列和第 2 行第 2 列，触发消除；此次到达 90 分，显示“胜利！”。点击“重新开始”后回到零分和教学棋盘。 |
| 代码回归 | 原有 19 个任务集成测试通过，新增单图测试通过。新增测试覆盖策划、实现和修复收到原 PNG，且任务详情不含内联图片数据。相关 Python 文件通过 Ruff 和 mypy。 |

![本局达到 90 分的胜利画面](ticket-08-minimax-match3.png)

测试账号、草稿和测试存储对象已清理。独立试玩文件见 [ticket-08-match3-standalone.html](ticket-08-match3-standalone.html)，内含生成代码和原图，使用受限 iframe 运行。
