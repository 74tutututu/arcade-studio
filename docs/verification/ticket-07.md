# Ticket 07 · 种子数据、系统设计文档与整体集成验收

日期：2026-12-08。范围：S1–S4 整体验收、三款种子游戏、`docs/system-design.md`、README 收尾，对应 `.scratch/arcade-studio/issues/07-seed-docs-integration.md`。

按用户要求未提交 Git；以下结果均来自当前工作区的实际运行。演示数据（create 任务、版本、用户）**保留在数据卷里**，没有清理。

## 1. 真实 Create 流程生成并发布「猫接鱼」

### 1.1 素材

`seed_assets/cat.png`，由 `seed_assets/generate_cat.py`（纯 Python，无图像库依赖）渲染：512×512 RGBA、50 724 字节，橙色虎斑猫，耳朵、眼睛、胡须、尾巴齐全，透明背景 + 奶油色圆底，能一眼认出是猫。

SHA-256 `919e8147a1815dc4a9cf8062cf90fbc7e8b60d58ddba4e85e3310212b709618d`（与对象存储里的 `assets/player.png` 完全一致）。

### 1.2 模型边界（必读）

**本次生成走 mock**。环境里没有可用的 provider key（`env` 无 `LLM_API_KEY`/`LLM_MODEL`，仓库只有 `.env.example` 占位值），因此用 `LLM_MOCK=1` 启动了一个临时 worker：

```sh
docker compose stop worker
docker compose run -d --rm --name arcade-worker-mock -e LLM_MOCK=1 worker
# 日志：INFO:__main__:LLM_MOCK=1: using MockLLMClient
```

真实接入方式：不设 `LLM_MOCK`、在 `.env` 填 `LLM_API_KEY` 与 `LLM_MODEL` 即为 `OpenAIClient`（`timeout=60`、`max_retries=0`，重试归状态机），接口、状态机、校验、打包、发布都不变。mock 的具体边界写在 `docs/system-design.md` 第 11 节：它只从创意里读"几条鱼/多少秒"，然后渲染固定的接鱼模板，不懂自由创意；数据库里 `agent_steps.model = 'mock'` 可区分。

### 1.3 提交与执行

表单值用 UTF-8 文件传入（第一次直接用 shell 参数时被 GBK 编码污染、库里出现乱码，已删除那次任务与其对象后重做）：

```sh
curl -sS -b cookies.txt -X POST http://localhost:8000/api/tasks \
  -F 'prompt=<prompt.txt' \
  -F 'file=@seed_assets/cat.png;type=image/png'
# → 201 {"task_id":"05fae5e5-7a48-4733-87fe-2618043d55a3"}
```

创意：`用我的猫图做主角，30 秒内接到 3 条鱼就赢`；账号 `demo@arcade.studio`。

`GET /api/tasks/05fae5e5-7a48-4733-87fe-2618043d55a3` 的终态：

| 项 | 值 |
|---|---|
| 任务状态 | `succeeded`，`current_step=packer`，`error_summary=null` |
| 游戏 | `c0ab57e3-218f-435e-8536-304a39319135`（标题 `猫接鱼`） |
| 版本 | `7bf778e2-2a26-42da-8d45-4062d30989d6`，发布后 `published` |
| 素材 | `assets/7f7b0a7a-ae1a-4a04-98dd-7fd1044f6817.png`，image/png，50 724 B |

`agent_steps`（`docker compose exec db psql …` 实际输出）：

| # | step | model | 摘要 |
|---|---|---|---|
| 1 | planner | mock | `{"title": "猫接鱼", "hint": "方向键控制猫，接到 3 条鱼获胜", "mechanics": "方向键左右移动猫，30 秒倒计时", "win_condition": "接到 3 条鱼", "asset_usage": "猫作为玩家角色，接住下落的鱼"}` |
| 2 | implementer | mock | 完整 `index.html`（6 070 字节，Canvas + 方向键/指针 + 倒计时 + `postMessage`） |
| 3 | validator | — | `PASS` |
| 4 | packer | — | `uploaded …/assets/player.png, …/index.html, …/manifest.json` + `game_version=7bf778e2… (draft)` |

planner 的输入摘要：`Creator idea:\n用我的猫图做主角，30 秒内接到 3 条鱼就赢`（中文完整，无乱码）。

### 1.4 产物地址与可访问性

```
http://localhost:9000/arcade-games/games/c0ab57e3-218f-435e-8536-304a39319135/7bf778e2-2a26-42da-8d45-4062d30989d6/
  manifest.json   200，200 B
  index.html      200，6 070 B
  assets/player.png 200，50 724 B
```

同一张猫 PNG 的原始上传路径 `assets/7f7b0a7a-….png` 匿名访问返回 **403**（私有素材），证明 bucket 策略只放行 `games/*`。

manifest 内容：`protocol_version=1`、`entry=index.html`、`hint=方向键控制猫，接到 3 条鱼获胜`、`assets=["assets/player.png"]`、`postMessage=true`。

### 1.5 发布

```sh
curl -sS -b cookies.txt -X POST \
  http://localhost:8000/api/games/c0ab57e3-218f-435e-8536-304a39319135/publish
# → 200 {"id":"7bf778e2-…","status":"published","manifest_key":"games/c0ab57e3-…/7bf778e2-…/manifest.json"}
```

发布后 `GET /api/games` 恰好三张卡片：点击消色、猫接鱼（作者 `demo@arcade.studio`）、方块接球。页面「已发布」按钮禁用、版本编号仍是 `7bf778e2…`，与发布前预览的是同一个版本。

### 1.6 浏览器验证（Play 页面）

- `docs/verification/ticket-07-play-before.png`：Play 页从 MinIO 加载 `…/index.html`，画面里是上传的猫（底部中央），两条鱼下落，HUD 显示「接到 0 / 3 条」「28 秒」。
- `docs/verification/ticket-07-play-gameover.png`：用真实指针输入扫过场地，接到第 3 条鱼后游戏结束，宿主浮层显示「游戏结束 / 得分：3 / 重玩 / 返回首页」。iframe 尺寸 1345×677（修复了「只有 150px 高」的布局缺陷，见第 7 节）。
- 任务页截图 `ticket-07-task-published.png`：状态「已完成」、预览、已发布按钮禁用、版本编号、四步执行记录。

### 1.7 规则可变（S3 第二段）

提交同一个素材、创意改为 `用我的猫图做主角，30 秒内接到 5 条鱼就赢`：

- 任务 `5e82d986-a396-47e8-b9b0-144feffe0445`，游戏 `b8b166a0-213a-467f-ac3a-c53942ce4bd3`，版本 `a552ef21-ff24-4ac2-b287-87ed4c3475b7`（**保持 draft**，不发布）。
- 产物里 `var TARGET = 5; var LIMIT = 30;`，manifest 的 `hint` 为「接到 5 条鱼获胜」。
- `ticket-07-five-target-mid.png`：接到 **3 / 5**、剩余 24 秒，游戏**没有**结束——第 3 条时继续。
- `ticket-07-preview-five-gameover.png`：第 5 条时结束，浮层「得分：5」。
- 该草稿不出现在首页（首页仍是 3 张卡片），即 S4「发布前无痕窗口找不到草稿」的证据。

## 2. 种子数据整合

`backend/app/seed.py` 重写后：

- 三款游戏：`game-a 方块接球`、`game-b 点击消色`、`game-c 猫接鱼`；封面分别指向 `assets/cover.svg`、`assets/cover.svg`、`assets/player.png`。
- **幂等**按标题判重（跨 owner）：数据库里已有同名游戏就跳过，不再产生第二张卡片；这也让"直播数据卷上已发布过的猫接鱼"不会被 seed 复制成两张。
- 只上传 bundle 扩展名（`.html/.json/.png/.svg/.js/.css`），目录里的 `PROVENANCE.md` 不会被当成游戏文件。
- `backend/static_games/game-c/` 是从 1.4 的三个对象原样下载的真实产物（`assets/player.png` 与 `seed_assets/cat.png` 哈希一致）；`PROVENANCE.md` 记录任务编号 `05fae5e5-…`、版本 `7bf778e2-…`、素材与重新导出命令。

新增 `backend/tests/test_seed.py`（隔离 schema + 隔离 bucket，4 个用例全绿）：

| 用例 | 验证点 |
|---|---|
| `test_seed_creates_three_published_games_with_playable_bundles` | 三款游戏都插入、各有一个 published 版本、manifest 与封面对象真实存在 |
| `test_game_c_is_the_bundle_produced_by_the_create_task` | game-c 的 entry 里含 `assets/player.png`、`var TARGET = 3;`、`window.parent.postMessage` |
| `test_seed_is_idempotent` | 跑两遍，游戏 id 集合不变、published 版本数仍为 3 |
| `test_existing_published_game_with_the_same_title_is_not_duplicated` | 已存在同名「猫接鱼」时只跳过该款，另外两款照常创建 |

在现有数据卷上重启 api 的实际日志：

```
INFO  [app.seed] Seed game '方块接球' already present, skipping
INFO  [app.seed] Seed game '点击消色' already present, skipping
INFO  [app.seed] Seed game '猫接鱼' already present, skipping
INFO  [app.seed] Seed complete: 0 new game(s), 3 total
```

## 3. 干净数据卷启动

为了**保留第 1 节的真实 Create 任务**（`docker compose down -v` 会连数据卷一起删掉），干净卷验证用独立 Compose 项目执行，Compose 文件、镜像与初始化路径完全相同，只有项目名与数据卷不同：

```sh
docker compose stop                                    # 主栈停但保留数据卷
docker compose -p arcade-t07-clean up --build -d --wait  # 全新 postgres-data / minio-data
```

启动日志（完整版 `docs/verification/ticket-07-clean-startup.log`）：

```
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_initial_schema
INFO  [alembic.runtime.migration] Running upgrade 0001_initial_schema -> 0002_task_inputs
INFO  [__main__] Database migrations complete
INFO  [__main__] Object storage bucket ready
INFO  [app.seed] Uploaded manifest.json → games/game-a/manifest.json
INFO  [app.seed] Seeded game '方块接球' (published)
INFO  [app.seed] Uploaded manifest.json → games/game-b/manifest.json
INFO  [app.seed] Seeded game '点击消色' (published)
INFO  [app.seed] Uploaded manifest.json → games/game-c/manifest.json
INFO  [app.seed] Seeded game '猫接鱼' (published)
INFO  [app.seed] Seed complete: 3 new game(s), 3 total
INFO:     Application startup complete.
```

五个服务全部 healthy（`api/db/minio/web/worker`），然后：

- `GET /api/games` → 3 条：点击消色、猫接鱼、方块接球，全部作者 `seed@arcade.example`；
- `games/game-c/manifest.json` 200，`index.html` 里 `var TARGET = 3;`、`var LIMIT = 30;`，`assets/player.png` 200；
- 浏览器首页截图 `docs/verification/ticket-07-clean-home.png`，三张卡片（猫的封面来自 seed 副本）。

验证完 `docker compose -p arcade-t07-clean down -v` 删除该独立项目，再 `docker compose start` 恢复主栈；主栈首页仍是 3 张卡片，第 1 节的 4 条 agent_steps、版本与对象都还在。

## 4. S1–S4 逐条验收

| 故事与场景 | 测试 / 操作 | 实际结果 | 证据 | 判定 |
|---|---|---|---|---|
| **S1 成功**：Home 展示已发布游戏（封面、标题、作者、简介、标签、时间），草稿不出现 | 干净卷启动后浏览器打开首页 | 三张卡片字段齐全；草稿（5 条鱼的任务）不在列表 | `ticket-07-home.png`、`ticket-07-clean-home.png`、第 1.7 节 | 通过 |
| **S1 成功**：点开即玩、有玩法提示、能重玩 | Play 页加载 generated 版本 | 提示在 manifest 与页头显示（「方向键控制猫，接到 3 条鱼获胜」），GAME_OVER 浮层有「重玩」「返回首页」 | `ticket-07-play-gameover.png` | 通过 |
| **S1 失败**：清单地址 404 | 插入一个 manifest_key 指向不存在对象的 published 探针游戏，打开 `/play/<id>` | 页面显示「加载失败：请求失败（HTTP 404）」并提供返回首页；测试后删除探针行 | `ticket-07-play-error.png` | 通过 |
| **S1 失败**：慢速网络先看到加载提示 | `GameFrame` 在 manifest 返回前渲染「正在加载游戏…」 | 新增用例把 fetch 挂起，断言加载提示可见且尚无 iframe；未做网络限速截图 | `GameFrame.test.tsx › shows a loading hint while the manifest is still in flight` | 通过 |
| **S2 成功**：注册 → 登录 → 进 Create → 刷新仍在 | 浏览器：`/login` 登录 `demo@arcade.studio`，然后打开 `/create`、刷新 | 登录后 `/create` 正常；刷新后 URL 仍是 `/create`（未跳登录） | 第 4 节命令输出 `signedInUrl/afterRefreshUrl` | 通过 |
| **S2 成功**：退出后从收藏链接访问 Create 要求登录 | 首页点「退出」，再直接访问 `/create` | 跳转到 `/login`；首页右上角变回「登录」 | `ticket-07-logout.png` | 通过 |
| **S2 失败**：重复注册、错误密码有提示 | `test_register_duplicate_email_returns_409`、`test_login_wrong_password_returns_401`、`test_login_unknown_email_returns_404` | 409 / 401 / 404 且前端展示 detail | `tests/test_auth.py` | 通过 |
| **S2 失败**：未登录直接请求创建任务被拒、无新增 | `curl -X POST /api/tasks`（不带 cookie） | `401 {"detail":"Not authenticated"}`；`test_unauthenticated_create_task_returns_401_and_writes_nothing` 断言库里没有新行 | 第 1 节命令输出、`tests/test_tasks.py` | 通过 |
| **S3 成功**：输入创意 + PNG → 任务编号 → 进度与步骤 | 第 1.3 节 | `pending → running(planner/implementer/validator/packer) → succeeded`，4 行步骤摘要可读 | 第 1.3 节、`ticket-07-task-published.png` | 通过 |
| **S3 成功**：自动预览、画面出现上传的猫、3 条获胜 | 浏览器 Play 与任务页预览 | 猫就是上传的 PNG；第 3 条结束时 GAME_OVER，得分 3 | `ticket-07-play-before.png`、`ticket-07-play-gameover.png` | 通过 |
| **S3 成功**：改成「5 条才赢」后第 3 条继续、第 5 条获胜 | 第 1.7 节 | 3/5 时游戏继续，5/5 结束 | `ticket-07-five-target-mid.png`、`ticket-07-preview-five-gameover.png` | 通过 |
| **S3 失败**：校验失败、修复耗尽 → failed、无版本、可重提 | `test_task_fails_after_two_repairs_without_draft_version`、`test_missing_uploaded_asset_fails_validation`、`test_game_that_never_references_the_uploaded_image_fails`、`test_model_failure_is_retried_once_then_task_fails` | 连续 3 次校验失败后 `failed`，`error_summary` 指出具体契约；无 draft 版本、无残留对象 | `tests/test_tasks.py` | 通过（自动化） |
| **S4 发布前**：草稿在首页不可见，作者可预览 | 第 1.7 节草稿 + `GET /api/games` | 首页 3 张卡片，不含 5 条鱼那款；作者任务页可预览 | 第 1.7 节、`ticket-07-task-draft-five.png` | 通过 |
| **S4 发布后**：任务页变已发布禁用态、版本编号不变，访客加载同一版本 | 第 1.5 节 → 任务页/首页/Play | 版本编号一致（`7bf778e2…`）；首页出现卡片；Play 的 iframe `src` 正是该版本的 `index.html` | `ticket-07-task-published.png`、第 1.6 节 | 通过 |
| **S4 失败**：新版本产物写入失败时旧版本仍可玩；重复发布只一张卡片 | `test_minio_check_failure_leaves_old_published_intact`、`test_repeat_publish_homepage_card_count_unchanged`、`test_no_such_key_on_manifest_returns_409` | 409 且旧 published 行不变；重复发布卡片数不变 | `tests/test_publish.py` | 通过（自动化） |

补充：任务页的「点发布 → 立即变已发布禁用态」本轮补了前端回归测试 `TaskDetail.test.tsx › publishes a draft and then locks the button on the published state`（发布请求 + 按钮禁用 + 版本编号仍在）。

## 5. 演示视频分镜（≤ 5 分钟）

按秒排，全程一条连续录屏即可，建议 1280×720 以上。

| 时间 | 画面 | 要说什么/做什么 |
|---|---|---|
| 0:00–0:12 | Home（`localhost:5173`） | 三张卡片：方块接球、猫接鱼、点击消色；指出猫接鱼来自 Create 流程 |
| 0:12–0:35 | `/login` → Home | 用 `demo@arcade.studio` 登录；回到首页右上角变成邮箱 + 退出 |
| 0:35–1:00 | `/create` | 输入「用我的猫图做主角，30 秒内接到 3 条鱼就赢」，选择 `seed_assets/cat.png`，点「开始生成」，拿到任务编号 |
| 1:00–1:40 | `/tasks/:id` | 状态从排队中到生成中，步骤流依次出现 planner → implementer → validator → packer；指出每步摘要与 `mock` 标记（说明本次模型边界） |
| 1:40–2:30 | 同一页预览 | 游戏自动加载；展示画面里的猫；操作接鱼，第 3 条时出现 GAME_OVER 与得分 3；点「重新开始」再来一局 |
| 2:30–2:45 | 同一页底部 | 点「发布」，按钮立刻变「已发布」禁用；版本编号保持不变 |
| 2:45–3:15 | Home → Play | 刷新首页出现猫接鱼卡片；点进去，Play 从 MinIO 加载同版本；可开 Network 面板展示 `manifest.json / index.html / assets/player.png` 三段远端请求 |
| 3:15–3:50 | 终端：`docker compose exec db psql` | 按任务编号查 `generation_tasks`、`agent_steps`、`game_versions`，说明"任务 → 步骤 → 版本 → 对象"的链路 |
| 3:50–4:20 | 终端：`docker compose logs -f api worker` | 展示 `task=… claimed` / `finished status=succeeded` 与 API 请求日志 |
| 4:20–4:45 | 终端：`docker compose -p arcade-t07-clean up`（或切到干净卷截图） | 说明首次启动自动迁移 + 建 bucket + seed 三款游戏；展示启动日志 |
| 4:45–5:00 | 浏览器打开 `docs/system-design.md` | 一句带过：架构图、数据模型、OAuth 设计、已知问题与 mock 边界都在文档里 |

录制提示：第 1 节里的 5 条鱼任务（`/tasks/5e82d986-…`）可以作为"规则跟着输入变化"的补充镜头，塞进 2:30 前后，超时就剪掉。

## 6. 自动化与静态检查

| 实际命令 | 结果 |
|---|---|
| `docker compose exec -T api python -m pytest -q` | **61 passed, 12 warnings in 131.70s**（真实 PostgreSQL + MinIO；含 4 个新的 seed 用例） |
| `cd web && npm test` | **10 passed（3 个文件）**：GameFrame（契约、协议版本、越界入口、加载态）、TaskDetail（轮询、发布回归）、Home（退出/访客） |
| `cd web && npm run typecheck` | 无输出（通过） |
| `docker compose exec -T api mypy` | `Success: no issues found in 18 source files`（`seed.py` 的两条历史告警已用 `TypedDict` 消除） |
| `docker compose exec -T api ruff check .` | `All checks passed!`（本轮从 38 项清零：unused import、import 排序、`datetime.UTC`、`raise … from None`、`Depends` 改 `Annotated`、长行） |
| `docker compose exec -T api ruff format --check .` | `30 files already formatted` |
| `docker compose exec -T api alembic check` | `No new upgrade operations detected.` |
| `docker compose exec -T api alembic current` | `0002_task_inputs (head)` |
| `docker compose ps` | api / db / minio / web / worker 全部 `healthy` |

warnings 仍是 Starlette TestClient 引用 anyio 废弃别名与 per-request cookie，与结果无关。

## 7. 本轮发现并修复的问题

| 编号 | 问题 | 处理 |
|---|---|---|
| P1 | Play 页 iframe 只有 150px 高（`h-full` 在 flex-1 容器里没有 definite 高度可解析；iframe 是 replaced element，`inset-0` 也不会拉伸它） | `Play.tsx` 改为 `absolute inset-0 h-full w-full`；浏览器实测 1345×677 |
| P2 | 前端没有任何退出入口，S2 的"退出后访问 Create 要求登录"无法演示 | Home 加账号栏（开始创作 / 邮箱 / 退出 / 登录），补 `Home.test.tsx` 两个用例 |
| P3 | 首次 Create 提交的创意被 GBK 编码污染成乱码 | 删除该任务、游戏、版本与对象后，改用 UTF-8 文件 `-F 'prompt=<prompt.txt'` 重新提交 |
| P4 | 前端没有发布按钮的回归测试 | 补 `TaskDetail.test.tsx` 发布用例 |
| P5 | `seed.py` 两条历史 mypy 告警；全仓 ruff 38 项 | `TypedDict` + 逐项修复 + `ruff format`，`ruff check` / `format --check` / `mypy` 全绿 |

## 8. 提交前核对（对照题面模板）

| 项 | 状态 | 说明 |
|---|---|---|
| 可访问的 GitHub 仓库链接（≥3 次有意义提交） | ❌ 待用户补 | 按要求未提交 Git；需要建仓并推入本目录 |
| Demo 地址或完整本地启动说明，从干净环境复现 | ✅ | `README.md` + 第 3 节日志 |
| 至少 3 款预置已发布游戏，≥1 款可追溯到 Create | ✅ | 第 1、2 节，`backend/static_games/game-c/PROVENANCE.md` |
| `.env.example` 完整、无真实密钥 | ✅ | 占位值；真实 key 只在被忽略的 `.env` |
| 系统设计文档（架构/接口/数据模型/编排/协议/安全/失败恢复/可观测性/已知问题） | ✅ | `docs/system-design.md` |
| 技术栈与取舍理由 | ✅ | 同文档第 10 节 |
| 5 分钟内演示视频 | ❌ 待录制 | 分镜见第 5 节 |
| 测试与验证记录 | ✅ | 本文 + `ticket-01.md` + `ticket-04.md` + 截图/日志 |
| 完成度说明（已完成/未完成/局部 Mock/再给一周） | ✅ | 系统设计第 11、12 节；README 提交清单 |
| AI 协作记录 | ✅ | `README.md` 末节（工具、关键 prompt、贡献估计、人工修复） |
| 另外需要的输入 | ⚠️ | 真实 `LLM_API_KEY` + `LLM_MODEL`（若要一段真实模型的生成录像）；GitHub 仓库地址 |

## 9. 环境记录与遗留

- 数据卷现状：首页 3 款已发布游戏（方块接球、点击消色来自 seed，猫接鱼来自 Create）。猫接鱼这款游戏有两个版本：已发布的 `7bf778e2…`（3 条鱼）与草稿 `a552ef21…`（5 条鱼，故意不发布）；两个生成任务均 succeeded；用户 `demo@arcade.studio`。演示账号：`demo@arcade.studio` / `arcade-demo-2026`。
- 临时 mock worker 已停止并自动移除；当前只运行默认 worker（无 `LLM_MOCK`）。
- 探针行（S1 失败场景）已删除，首页回到三张卡片。
- 模型边界见第 1.2 节与系统设计第 11 节；本次没有任何一次调用真实供应商。
- `LLM_MOCK` 生成出的 `index.html` 中的规则来自创意里的数字；若面试现场要输入全新创意并得到不同玩法，需要真实 provider key。
- 浏览器证据均来自 ego-browser（Chromium）实际操作，截图未做裁剪；脚本只存在于工作区之外的临时目录，仓库内保留截图与文字记录。
