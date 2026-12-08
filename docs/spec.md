# Arcade Studio · 产品规格

> 验收依据：`docs/story-acceptance.md` 四个故事（S1–S4）；实现规范见 `CODING_STANDARDS.md`；术语见 `GLOSSARY.md`；关键架构决策见 `docs/adr/`。

---

## Problem Statement

普通玩家无法在一处找到由社区创作的 AI 生成互动游戏并直接试玩；互动内容创作者缺乏一个工具，能将自然语言创意和上传素材端到端转化为可发布、可游玩的游戏。

---

## Solution

Arcade Studio 是一个 Web 平台：

- **玩家**打开首页即可浏览所有已发布游戏，点击即玩，游戏文件从对象存储动态加载，不需要安装任何客户端。
- **创作者**登录后进入 Create 页面，输入自然语言创意并上传 PNG 素材，后端 Multi-Agent 状态机自动完成策划、实现、校验和打包，创作者确认预览后一键发布，访客首页立即可见。

---

## User Stories

### S1 · 访客发现并试玩

1. 作为访客，我想看到首页展示所有已发布游戏的封面、标题、作者、简介、标签和发布时间，以便决定玩哪一款。
2. 作为访客，我想点击游戏卡片进入 Play 页面，以便开始游玩。
3. 作为访客，我想在游戏加载期间看到加载提示，以便知道系统正在工作而非卡死。
4. 作为访客，我想在游戏加载失败时看到错误原因并能返回首页，以便不陷入白屏。
5. 作为访客，我想在游玩中看到玩法提示，以便知道如何操作。
6. 作为访客，我想在游戏结束后看到结果（胜/负/分数）以及重玩和返回首页入口，以便决定下一步。
7. 作为访客，我想确认游戏文件确实来自对象存储的远端地址（可在 Network 面板验证），以便信任平台不是本地硬编码。

### S2 · 创作者登录

8. 作为新用户，我想用邮箱和密码注册账号，以便成为创作者。
9. 作为新用户，我想在注册失败（邮箱已存在/密码不合规）时看到明确提示，以便纠正输入。
10. 作为已注册用户，我想用邮箱和密码登录，以便访问 Create。
11. 作为已登录用户，我想刷新页面后仍保持登录态，以便继续创作。
12. 作为已登录用户，我想退出登录，以便在公共设备上保护账号。
13. 作为已退出用户，我想访问 Create 或任务接口时被拒并跳转登录，以便权限得到正确保护。
14. 作为已登录用户，我想在登录失败时（密码错误）看到明确提示，以便区分账号不存在与密码错误两种情形。

### S3 · 创作者生成并预览

15. 作为已登录创作者，我想在 Create 页面输入自然语言创意描述（玩法、风格、胜负条件），以便表达游戏想法。
16. 作为已登录创作者，我想上传一张 PNG 图片（≤5 MB）作为游戏素材，以便素材真实出现在生成的游戏中。
17. 作为已登录创作者，我想提交创意后获得任务编号，以便追踪生成进度。
18. 作为已登录创作者，我想在任务详情页看到 pending → running → succeeded/failed 的状态变化（2 秒轮询），以便了解生成是否完成。
19. 作为已登录创作者，我想看到各 Agent 步骤（策划、实现、校验、修复）的摘要，以便判断不是单次黑盒调用。
20. 作为已登录创作者，我想在任务 succeeded 后预览游戏，以便在发布前验证玩法符合创意。
21. 作为已登录创作者，我想在校验失败且修复次数耗尽后看到失败原因和失败步骤，以便修改创意重新提交。
22. 作为已登录创作者，我想在上传素材不合规（类型非 PNG 或超过 5 MB）时看到提示，以便纠正。

### S4 · 创作者发布，访客游玩

23. 作为已登录创作者，我想在预览确认后点击"发布"将草稿版本变为首页可见，以便玩家发现并游玩。
24. 作为已登录创作者，我想在发布前确认无痕窗口首页找不到草稿，以便验证权限隔离。
25. 作为已登录创作者，我想在发布后刷新首页看到刚发布的游戏卡片，以便确认发布生效。
26. 作为访客，我想访客在首页点开已发布游戏后，Play 加载的是创作者预览确认的同一版本，以便玩法与创作意图一致。
27. 作为平台，我希望写入对象存储失败时不切换已发布版本，仍指向上一个完整版本，以便访客不加载到损坏的游戏包。
28. 作为平台，我希望对同一版本重复发布操作时首页只出现一张卡片，以便避免重复数据。

---

## Implementation Decisions

### 技术栈

- **前端**：Vite + React + Tailwind CSS。不引入 UI 组件库，不用 Next.js。
- **后端**：FastAPI（Python）。API 进程与 Worker 进程共享同一套 Python 代码库。
- **数据库**：PostgreSQL。
- **对象存储**：MinIO（S3 兼容）。开启 CORS 供前端和 iframe 直接拉取文件。
- **容器编排**：Docker Compose，五个服务：`web`、`api`、`worker`、`db`、`minio`。
- **模型服务**：OpenAI API，model ID 由环境变量 `LLM_MODEL` 配置，调用统一走 `LLMClient` 接口，更换供应商只改配置。

### 认证与会话

- 邮箱 + argon2 密码哈希 (argon2-cffi)。
- 服务端 `sessions` 表 + HttpOnly Cookie，退出即删行。
- 受保护路由（`/create`、`/tasks/:id`）和受保护 API（`POST /api/tasks`、`POST /api/games/:id/publish`）均校验会话，未登录返回 401 并跳转登录。
- Google / GitHub OAuth：在 `docs/system-design.md` 中给出数据模型和接入设计；代码里保留 stub 路由（`GET /api/auth/google`、`/callback` 等），返回 `501 Not Implemented`，注释说明接入步骤。

### 数据模型

```
users(id, email, hashed_password, created_at)
sessions(id, user_id, expires_at)
assets(id, user_id, storage_key, mime_type, size_bytes, created_at)
games(id, owner_id, title, description, tags[], cover_key, created_at)
game_versions(id, game_id, manifest_key, status[draft/published], created_at)
generation_tasks(id, game_id, creator_id, prompt, input_asset_key,
                 status[pending/running/succeeded/failed],
                 current_step, error_summary, created_at, updated_at)
agent_steps(id, task_id, step_name, model, input_summary, output_summary, created_at)
```

`generation_tasks.prompt` 与 `input_asset_key` 保存创建时的创意文本和上传素材的存储键；`games` 行只保存生成后的元信息（打包步骤成功才写入），任务与游戏因此互不复用字段语义。

`agent_steps.input_summary` 和 `output_summary` 截取前 2000 字符，不存原始 token 流。

### 游戏包与远端产物协议（Game Bundle / Runtime Contract）

每个游戏版本上传到 MinIO 路径 `games/{game_id}/{version_id}/`，包含：

```
manifest.json
index.html
assets/
  player.png   （文件名由生成代码决定，必须与 index.html 里引用的路径完全一致）
```

`manifest.json` 结构：

```json
{
  "protocol_version": "1",
  "entry": "index.html",
  "title": "猫接鱼",
  "hint": "方向键控制猫，接到 3 条鱼获胜",
  "assets": ["assets/cat.png"],
  "postMessage": true
}
```

Play 页面加载流程：`GET /api/games/:id` 取 `manifest_key` → 从 MinIO 拉 `manifest.json` → 用 `<iframe sandbox="allow-scripts" src="{MinIO base}/{entry}">` 加载游戏。游戏通过 `window.parent.postMessage({ type: 'GAME_OVER', score }, '*')` 通知宿主，Play 页面展示结果浮层。

校验器（validator Agent Step，确定性代码非 LLM）检查：entry 文件存在、assets 列表文件全部存在、HTML 可解析、`postMessage` 契约满足（`window.parent.postMessage` 调用出现在代码中）。

### Multi-Agent 状态机

Worker 轮询 `generation_tasks` 表中 `status=pending` 的任务，按以下步骤推进：

```
planner      → 产出玩法规格 JSON（LLM）
implementer  → 产出完整游戏代码（LLM，gpt-4o 或配置模型）
validator    → 检查 runtime contract（确定性代码）
  不通过 →
repair       → 把校验错误喂回 implementer 重新生成（LLM，最多 2 次）
  耗尽 → status=failed，保留全部 agent_steps
  通过 →
packer       → 确定性代码：组装 manifest + assets，上传 MinIO，写 game_versions(status=draft)，task status=succeeded
```

每步执行后写一行 `agent_steps`；若 LLM 调用失败后重试，每次尝试各写一行（同一步骤最多 2 行）。`generation_tasks.current_step` 更新为当前步骤名。

### API 接口

```
POST   /api/auth/register          body: {email, password}
POST   /api/auth/login             body: {email, password}
POST   /api/auth/logout
GET    /api/auth/me

GET    /api/games                  公开，列出 status=published 的版本对应游戏
GET    /api/games/:id              公开，单个游戏元信息

POST   /api/tasks                  需登录，multipart/form-data: {prompt, file}
GET    /api/tasks/:id              需登录，返回任务 + agent_steps

POST   /api/games/:id/publish      需登录，把该游戏最新 draft version 切为 published

GET    /api/auth/google             stub 501
GET    /api/auth/google/callback    stub 501
GET    /api/auth/github             stub 501
GET    /api/auth/github/callback    stub 501
```

### 前端路由

```
/              Home（未登录可访问）
/play/:id      Play（未登录可访问）
/login
/register
/create        需登录，包含聊天输入框、素材上传、任务提交
/tasks/:id     需登录，任务进度 + agent_steps 列表
```

Create 提交成功后跳转 `/tasks/:id`。

### 种子数据

`seed.py` 在 `api` 或 `worker` 容器首次启动时幂等执行：

- **游戏 A（手写）**：方块接球，键盘左右控制，接到 10 个获胜。
- **游戏 B（手写）**：点击消色，消完一屏获胜。
- **游戏 C（Create 生成）**：猫接鱼，`README.md` 验收用例，来自真实 Create 流程，保留任务编号和版本记录。

游戏 A、B 的封面用纯色 SVG 占位图；游戏 C 封面为上传的猫 PNG。

### Docker Compose

```
web     Vite 开发服务器（或 nginx 托管 build 产物）
api     FastAPI，端口 8000
worker  Python worker，轮询任务表
db      PostgreSQL 15
minio   MinIO，端口 9000（API）和 9001（Console）
```

启动命令：`docker compose up --build`。首次启动完成后 seed.py 自动写入示例数据。

---

## Testing Decisions

**好测试的标准**：测外部可见行为（HTTP 状态码、响应体、数据库终态），不测内部实现（具体函数调用、SQL 查询细节）。测试用例的预期值来自 `story-acceptance.md` 中的具体例子。

### API / 集成测试（优先）

覆盖以下路径，连接测试数据库和 MinIO 实例：

- 注册成功、重复注册失败、登录成功、密码错误、退出后 `/api/auth/me` 返回 401。
- 未登录 `POST /api/tasks` 返回 401，数据库无新任务行。
- `GET /api/games` 只返回 `published` 版本对应游戏，草稿不出现。
- 任务状态机：给定 mock LLMClient 返回合法游戏代码，任务从 pending 推进到 succeeded，`game_versions` 写入 draft 记录，MinIO 中存在 manifest 和 entry 文件。
- 任务失败路径：mock LLMClient 返回缺少 entry 的代码，校验失败 2 次后任务终态 failed，无 draft version 产生。
- 发布：`POST /api/games/:id/publish` 把 draft 切为 published；重复发布首页卡片数不变；模拟 MinIO 写入失败时旧 published 版本不受影响。

### 浏览器端验收（人工 + 1 条 E2E）

保留一条完整路径：注册登录 → 输入创意上传猫图 → 等待 succeeded → 预览验证猫出现 → 发布 → 无痕窗口首页找到卡片 → Play 动态加载同一版本。

人工核对：上传图片在游戏画面中可辨认；操作提示可读；胜负条件符合创意输入。

### 建议的测试 seam

单一最高 seam：**HTTP API 层**（`/api/*`）。所有业务逻辑测试从这里入，不单独测状态机内部函数。LLM 调用在测试中通过 `LLMClient` 接口注入 mock，确保测试可重复且不消耗 API 配额。

---

## Out of Scope

- Google / GitHub OAuth 真实接入（给出设计文档和 stub 路由，不跑通）。
- 搜索、标签筛选、点赞、收藏、游玩次数统计。
- 游戏详情页（点击卡片直接进 Play）。
- 生成任务历史列表（只有单任务详情页）。
- 版本管理 / Remix 派生。
- 内容审核、资源限额、生成成本统计。
- SSE / WebSocket 实时推送（2 秒轮询已满足演示需求）。
- 线上部署（Vercel / Cloudflare / 阿里云 OSS），只交付本地 Docker Compose。
- 视频/音频素材上传（文档说明扩展方式，MVP 只支持 PNG）。
- 图像生成 API（封面用上传素材，不调 DALL-E）。

---

## Further Notes

- **局部 Mock 说明**：如面试当天 OpenAI key 不可用，`LLMClient` 切换为返回固定游戏代码的 mock 实现，提交时在 AI 协作记录中标明 mock 边界和真实接入方式。
- **安全隔离**：生成的游戏代码运行在 `sandbox="allow-scripts"` iframe 中，无 `allow-same-origin`，无法访问宿主 DOM 和 Cookie；游戏与 MinIO 同域，不需要额外 CORS 策略给游戏代码。
- **发布原子性**：packer 步骤先上传所有文件，确认 MinIO 写入成功后再将 `game_versions.status` 切为 draft，再由发布操作切为 published，任何中断均不影响当前 published 版本。
- **系统设计文档**：`docs/system-design.md` 额外包含架构图、OAuth 设计、可观测性说明和已知问题，作为面试提交材料的一部分，与本 spec 互补。
- **ADR**：`docs/adr/0001` 记录 iframe + postMessage 决策；`docs/adr/0002` 记录自研状态机替代 Agent 框架的决策。
