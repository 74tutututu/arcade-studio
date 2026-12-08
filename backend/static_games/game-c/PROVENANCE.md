# game-c 来源记录

本目录是 Create 流程产出的真实游戏包，由 DeepSeek (`deepseek-flash`) 生成。

| 项 | 值 |
|---|---|
| 生成任务 | `03d97215-fb5c-4c0f-b2b6-ab5c04d10dfa` |
| 游戏 ID | `674fb758-2829-4a87-87eb-d46cd35aebed` |
| 版本 ID | `9bbd36cd-1d7d-4c63-8b3a-7e58ddc834bb` |
| 创作者账号 | `realtest@arcade.studio` |
| 模型 | `deepseek-flash` via `https://api.deepseek.com` |
| 创意文本 | 用我的猫图做主角，20 秒内接到 4 条鱼就赢，太空星空背景 |
| 素材 | `seed_assets/cat.png`（SHA-256: `919e8147...`） |
| MinIO 路径 | `games/674fb758-…/9bbd36cd-…/` |
| 生成日期 | 2026-12-08 |

## 重新导出命令

```bash
GAME_ID=674fb758-2829-4a87-87eb-d46cd35aebed
VERSION_ID=9bbd36cd-1d7d-4c63-8b3a-7e58ddc834bb
BASE=http://localhost:9000/arcade-games/games/$GAME_ID/$VERSION_ID
curl -s "$BASE/manifest.json" -o backend/static_games/game-c/manifest.json
curl -s "$BASE/index.html"    -o backend/static_games/game-c/index.html
curl -s "$BASE/assets/player.png" -o backend/static_games/game-c/assets/player.png
```
