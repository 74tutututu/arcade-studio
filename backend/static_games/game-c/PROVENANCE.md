# game-c（猫接鱼）来源

这个目录不是手写的游戏包，是从一次真实 Create 流程的产物原样复制过来的，用于
`seed.py` 在空数据卷上还原第三款示例游戏。除本文件外，三个文件与对象存储中的
产物逐字节一致（`assets/player.png` 的 SHA-256 与上传的 `seed_assets/cat.png` 相同）。

| 项 | 值 |
|---|---|
| 生成任务编号 | `05fae5e5-7a48-4733-87fe-2618043d55a3` |
| 游戏 ID | `c0ab57e3-218f-435e-8536-304a39319135` |
| 版本 ID | `7bf778e2-2a26-42da-8d45-4062d30989d6` |
| 创意文本 | 用我的猫图做主角，30 秒内接到 3 条鱼就赢 |
| 上传素材 | `seed_assets/cat.png`（512×512 RGBA，50 724 字节，由 `seed_assets/generate_cat.py` 生成） |
| 模型调用 | `LLM_MOCK=1`，`MockLLMClient`（见 `docs/system-design.md` 的已知问题；真实模型走 `OpenAIClient`） |
| 对象存储（发布前） | `games/c0ab57e3-218f-435e-8536-304a39319135/7bf778e2-2a26-42da-8d45-4062d30989d6/{manifest.json,index.html,assets/player.png}` |
| 浏览器地址 | `http://localhost:9000/arcade-games/<上面的 key>` |
| 发布 | `POST /api/games/c0ab57e3-218f-435e-8536-304a39319135/publish` → 200，版本状态 draft → published |

生成时 `agent_steps` 记录的四步为 planner（输出玩法规格 JSON，目标 3 条鱼 / 30 秒）、
implementer（输出完整 `index.html`）、validator（PASS）、packer（上传三个对象并写入
draft 版本）；完整证据见 `docs/verification/ticket-07.md`。

## seed 如何使用这份副本

`backend/app/seed.py` 把本目录内容上传到 `games/game-c/`，并按标题 `猫接鱼`
插入游戏与 published 版本。若数据库里已存在同名游戏（例如上面的 Create 任务跑在同一套
数据卷上），seed 跳过，不产生第二张同名卡片。

## 重新导出

在发布该版本之后，从对象存储原样取回：

```sh
BASE=http://localhost:9000/arcade-games/games/c0ab57e3-218f-435e-8536-304a39319135/7bf778e2-2a26-42da-8d45-4062d30989d6
curl -sS -o backend/static_games/game-c/manifest.json "$BASE/manifest.json"
curl -sS -o backend/static_games/game-c/index.html "$BASE/index.html"
curl -sS -o backend/static_games/game-c/assets/player.png "$BASE/assets/player.png"
```
