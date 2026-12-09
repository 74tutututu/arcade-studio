# Arcade Studio · 系统设计

本文描述**当前代码实际实现的系统**。未实现的部分写在[已知问题与局部 Mock 边界](#11-已知问题与局部-mock-边界)与[Out of Scope](spec.md#out-of-scope)，不在这里画饼。

- 验收口径：`docs/story-acceptance.md`（S1–S4）、`CODING_STANDARDS.md`
- 术语：`GLOSSARY.md`
- 决策记录：[ADR-0001](adr/0001-sandboxed-iframe-game-runtime.md)、[ADR-0002](adr/0002-hand-rolled-state-machine.md)
- 运行证据：`docs/verification/`（最新一份是 `ticket-07.md`）

---

## 1. 总体架构

```mermaid
flowchart LR
    subgraph Browser["浏览器"]
        UI["React SPA<br/>Home / Play / Create / Task"]
        IF["sandbox iframe<br/>（游戏版本 index.html）"]
        UI -. "postMessage(GAME_OVER)" .- IF
    end

    subgraph Compose["docker compose 网络"]
        WEB["web<br/>nginx + 静态构建产物<br/>:5173"]
        API["api<br/>FastAPI / uvicorn<br/>:8000"]
        WORKER["worker<br/>轮询任务表 + 状态机"]
        DB[("PostgreSQL 15<br/>七张业务表")]
        MINIO[("MinIO<br/>arcade-games bucket")]
    end

    UI -->|"HTTP /api/*"| WEB
    WEB -->|"proxy_pass /api"| API
    API -->|"SQLAlchemy"| DB
    API -->|"S3 API（上传素材、校验产物）"| MINIO
    WORKER -->|"认领任务、写状态/版本"| DB
    WORKER -->|"读素材、写游戏包"| MINIO
    WORKER -->|"LLMClient.generate()"| MODEL["模型服务<br/>（OpenAI 兼容）"]
    IF -->|"GET manifest.json / index.html / assets/*"| MINIO
```

**为什么 web、api、worker 分成三个容器**

| 容器 | 职责 | 拆开的原因 |
|---|---|---|
| `web` | 构建后的 SPA，nginx 托管，`/api` 反向代理到 api | 前端是静态产物，与 Python 运行时无关；单独构建、单独缓存，改 UI 不必重装依赖 |
| `api` | 所有同步 HTTP 请求：认证、首页、任务查询、发布 | 请求-响应延迟敏感，必须是短任务；生成要跑几十秒，混在一起会拖住健康检查与所有请求 |
| `worker` | 轮询 `generation_tasks`，跑 planner→packer 状态机 | 崩溃隔离：模型超时、生成代码异常只影响 worker；可以独立重启/扩容；健康检查用独立心跳文件，与 API 的 `/api/health` 互不牵连 |

`api` 与 `worker` 共用同一个镜像（`arcade-studio-backend:local`），只是 `command` 不同，代码库只有一份。`worker` 通过 `depends_on: api healthy` 启动，保证表结构与种子数据就绪后再认领任务。

启动顺序：`db`、`minio` 健康 → `api` 执行 `python -m app.bootstrap`（`alembic upgrade head` → 创建 bucket 与匿名读策略 → 幂等 seed）→ uvicorn 起来 → `worker`、`web` 启动。

---

## 2. 数据模型

七张业务表由 `backend/migrations/versions/0001_initial_schema.py` 建立，`0002_task_inputs.py` 给任务表补上 `prompt`、`input_asset_key`，`0003_task_assets.py` 记录每个任务的素材编号、原文件名和原件关联。

```mermaid
erDiagram
    users ||--o{ sessions : "登录会话"
    users ||--o{ assets : "上传素材"
    users ||--o{ games : "拥有"
    users ||--o{ generation_tasks : "发起"
    games ||--o{ game_versions : "版本"
    games ||--o{ generation_tasks : "生成于"
    generation_tasks ||--o{ agent_steps : "步骤日志"
    generation_tasks ||--o{ generation_task_assets : "素材编号"
    assets ||--o{ generation_task_assets : "私有原件"
```

| 表 | 字段（用途） |
|---|---|
| `users` | `id` UUID 主键、`email` 唯一（小写归一）、`hashed_password`（argon2id）、`created_at` |
| `sessions` | `id` UUID 即 cookie 值、`user_id`（级联删除）、`expires_at`（7 天，带时区，索引） |
| `assets` | `id`、`user_id`、`storage_key` 唯一（`assets/<uuid>.<png或jpg或webp>`）、`mime_type`、`size_bytes`（CHECK ≥ 0）、`created_at` |
| `games` | `id`、`owner_id`、`title`、`description`、`tags text[]`、`cover_key`（封面对象键）、`created_at` |
| `game_versions` | `id`、`game_id`、`manifest_key`、`status ∈ {draft, published}`、`created_at`；**部分唯一索引** `ux_game_versions_published_game (game_id) WHERE status = 'published'` |
| `generation_tasks` | `id`、`game_id`、`creator_id`、`prompt`、`input_asset_key`、`status ∈ {pending, running, succeeded, failed}`、`current_step`、`error_summary`、`created_at`、`updated_at`（同时充当租约时间戳） |
| `generation_task_assets` | `task_id`、`asset_number`（1–5，与 `task_id` 一起作为主键）、`asset_id`、`filename` |
| `agent_steps` | `id`、`task_id`、`step_name`、`model`、`input_summary` / `output_summary`（各截断到 2000 字符）、`created_at` |

**`games` / `game_versions` / `generation_tasks` 的关系**

- `games` 是"这个游戏是什么"：标题、简介、标签、封面。一个游戏有多行版本，但只有一行的 `status='published'`。
- `game_versions` 是"一次具体产物"：`manifest_key` 指向对象存储里那一版的 `manifest.json`。预览和 Play 加载的都是版本，不是游戏抽象。
- `generation_tasks` 是"这次生成做了什么"：创意和有序的素材关联都属于任务，历史单图通过 `input_asset_key` 查找原件；`games` 行在创建任务时只是占位（`title='生成中'`），packer 成功后才写入生成的元信息。
- 关系是 `games 1—N game_versions`、`games 1—N generation_tasks`、`generation_tasks 1—N agent_steps`。一个游戏可以有多轮生成（S3 里"改成 5 条鱼再生成一次"就是同一个创作者的第二款游戏/第二次任务）。
- 部分唯一索引让"一游戏仅一个 published 版本"由数据库保证，而不是靠应用层自觉；发布时先删旧 published 行再提升新行，顺序上永不撞索引。

---

## 3. 核心接口

所有接口在 `/api` 下，鉴权依靠 `session_id` cookie（HttpOnly）。错误码语义：`400` 输入非法、`401` 未登录/会话过期、`403` 非所有者、`404` 不存在或不可见、`409` 状态冲突（无可发布草稿、产物缺失）、`422` 请求体校验、`501` 未实现的 OAuth。

| 方法 | 路径 | 鉴权 | 说明与关键错误码 |
|---|---|---|---|
| GET | `/api/health` | 无 | DB `SELECT 1` + bucket 存在；任一失败 `503` |
| POST | `/api/auth/register` | 无 | `201`；邮箱非法/密码 <6 → `422`；邮箱已存在 → `409` |
| POST | `/api/auth/login` | 无 | 设置 `session_id` cookie；账号不存在 `404`，密码错误 `401` |
| POST | `/api/auth/logout` | cookie 可选 | 删除会话行并清 cookie，未知/畸形 cookie 也返回 `200` |
| GET | `/api/auth/me` | 必须 | 返回 `{id, email}`；未登录 `401` |
| GET | `/api/auth/google`、`/google/callback`、`/github`、`/github/callback` | 无 | 目前一律 `501`，注释写明接入步骤（设计见第 9 节） |
| GET | `/api/games` | 无 | 只返回有 `published` 版本的游戏；卡片含标题、简介、标签、封面、作者邮箱、发布时间（取 `game_versions.created_at`） |
| GET | `/api/games/:game_id` | 无 | 额外返回 `manifest_url`；无 published 版本或不存在 → `404` |
| GET | `/api/games/:game_id/versions/:version_id` | 必须 + 所有者 | 所有者预览草稿；非所有者或不匹配一律 `404`（不泄露存在性） |
| POST | `/api/tasks` | 必须 | `multipart/form-data` 传 `prompt`，重复 `file` 字段提交 1–5 张 PNG、JPEG 或静态 WebP，可重复 `asset_numbers` 指定对应的递增编号。整批验证成功返回 `201 {task_id}`；无效批次返回 `400`。 |
| GET | `/api/tasks/:id` | 必须 + 创建者 | 返回状态、`current_step`、`error_summary`、全部 `steps`、按编号排序的 `assets`、`version_id/version_status`、`preview_manifest_url`；他人任务 `404` |
| POST | `/api/games/:game_id/publish` | 必须 + 所有者 | 提升最新草稿为 published；无草稿 `409`、产物对象缺失 `409`、非所有者 `403` |

注意：任务详情里的版本信息取该游戏"最新创建的版本（无论状态）"，所以发布之后 Create 页面仍能拿着同一个版本编号继续预览（S4 的要求）。

---

## 4. Agent 工作流

```mermaid
stateDiagram-v2
    [*] --> pending: POST /api/tasks
    pending --> running: claim_next_task()
    running --> planner: 写 agent_steps（每次尝试一行）
    planner --> implementer: 规格 JSON
    implementer --> validator: index.html
    validator --> packer: PASS
    validator --> repair: 失败且修复 < 2
    repair --> validator: 修复后的完整 HTML
    validator --> failed: 失败且修复 = 2
    planner --> failed: 模型/解析失败（各步骤一次重试）
    implementer --> failed: 同上
    packer --> succeeded: 上传完成 + 写 draft 版本
    packer --> failed: 上传异常（不写版本行）
    failed --> [*]
    succeeded --> [*]
```

| 步骤 | 谁执行 | 输入 | 输出 | 失败处理 |
|---|---|---|---|---|
| `planner` | `LLMClient` | `Creator idea:\n<prompt>` | 五个字段的 JSON：`title/hint/mechanics/win_condition/asset_usage` | 模型异常或 JSON 缺字段 → 本步重试一次，每次尝试各写一行 `agent_steps`；仍失败 → 任务 `failed` |
| `implementer` | `LLMClient` | 规格 JSON + 素材 URL + "从相对路径 `assets/player.png` 加载" 约束 | 完整 `index.html`（内联 CSS/JS） | 同上；去掉 ``` 代码围栏后入库 |
| `validator` | 确定性代码 | `index.html`、声明的素材路径、存储中的素材对象 | `PASS` 或 `FAIL` + 每条原因 | 不通过则进入 `repair` |
| `repair` | `LLMClient` | 规格 + 上一轮的校验错误 | 修好的 `index.html` | 最多 2 次（`MAX_REPAIRS`）；耗尽后任务 `failed` |
| `packer` | 确定性代码 | 通过校验的 HTML、素材对象、规格 | MinIO 三个对象 + `game_versions(draft)` + 游戏元信息 + 任务 `succeeded` | 任一上传异常 → 不写版本行，记一行 `FAILED:` 的 packer 步骤 |

校验器检查四件事：入口非空且可被 `HTMLParser` 解析、含 `<html>`、出现 `parent.postMessage` 调用（运行时契约）、HTML 里引用了每个声明的素材路径且该素材在存储中存在。它**不执行** JS，也不判断游戏好不好玩——这是有意的边界：静态校验便宜且确定，玩法正确性由创作者预览与人工验收兜底。

**为什么自研状态机而不是 LangGraph**（ADR-0002 摘要）：步骤少且严格顺序，不需要图路由、并行或检查点；每一步直接落 `generation_tasks.current_step` 与 `agent_steps`，面试现场可以按任务编号直接查库验证，没有框架黑盒。代价是失去框架的恢复与并行能力，已在 ADR 里写明。

`LLMClient` 是一个只有 `generate(system, prompt) -> str` 的 Protocol，`OpenAIClient` 是真实实现（`timeout=60`、`max_retries=0`，重试归状态机管），`MockLLMClient` 是确定性替身（见第 11 节）。

---

## 5. 远端产物协议

一次生成（或 seed）的每个版本是对象存储里独立目录：

```
arcade-games/
  games/<game_id>/<version_id>/        # Create 产出的版本
    manifest.json
    index.html
    assets/player.png
  games/game-a|game-b|game-c/          # seed 的三款示例（固定 slug）
    manifest.json
    index.html
    assets/cover.svg | assets/player.png
  assets/<asset_id>.<png|jpg|webp>     # 创作者上传的原始素材（私有）
```

`manifest.json`（由后端确定性生成，不交给模型）：

```json
{
  "protocol_version": "1",
  "entry": "index.html",
  "title": "猫接鱼",
  "hint": "方向键控制猫，接到 3 条鱼获胜",
  "assets": ["assets/player.png"],
  "postMessage": true
}
```

**Play 如何加载**（`web/src/components/GameFrame.tsx`，预览与正式游玩共用同一个组件）：

1. `GET /api/games/:id` 得到 `manifest_url`（`MINIO_PUBLIC_ENDPOINT` + bucket + key），前端 `fetch` 这个跨域地址；
2. 校验 `protocol_version === "1"`，否则显示"不支持的协议版本"；
3. `resolveEntryUrl()` 把 `entry` 解析为 manifest 同目录下的相对地址，拒绝绝对地址、协议相对地址（`//`）和含 `..` 的越界路径，最后再断言解析结果以清单目录为前缀；
4. 渲染 `<iframe sandbox="allow-scripts" src={entryUrl}>`，等 `load` 后游戏自行运行；
5. 游戏结束时 `window.parent.postMessage({ type: 'GAME_OVER', score }, '*')`；宿主只接受 `event.origin === 'null'`（沙箱 iframe 是 opaque origin）且 `event.source === iframe.contentWindow` 的消息，然后显示结果浮层与"重玩/返回首页"。

**为什么是 sandboxed iframe**（ADR-0001）：生成的代码不可信，`sandbox="allow-scripts"`（没有 `allow-same-origin`）把它放进 opaque origin，拿不到宿主 DOM、cookie、localStorage；浏览器 Network 面板能直接看到 manifest / index.html / 素材都来自 MinIO 的 HTTP 地址，正好满足题面对"远端产物"的验收；跨域通信只剩 postMessage，契约简单。代价是每个包自带样式、体积略大，且宿主无法读 iframe 内部状态（重玩靠重新挂载 iframe）。

---

## 6. 安全方案

| 面 | 当前做法 | 边界/局限 |
|---|---|---|
| 生成代码执行 | `sandbox="allow-scripts"` iframe，无 `allow-same-origin`、无 `allow-top-navigation`；宿主校验消息来源 | 沙箱隔离的是宿主权限，**不隔离网络**：游戏代码理论上可以发起跨域请求。目前靠运行时契约（自包含、无外部请求）+ 校验器 + 人工预览约束，未加 CSP |
| 上传素材 | 每任务允许 1–5 张 PNG、JPEG 或静态 WebP，每张限制 5 MB 和 1600 万像素。服务端解码、核对实际格式与后缀，使用 UUID 和实际格式存储原件。APNG 逐帧解码，按画布面积累计最多校验 6400 万像素。 | 模型和游戏包使用 PNG。单图模型预览长边最多 768 像素、PNG 字节数最多 250 万。多图使用最长边 768 像素的编号拼图，打包时只写入被选中的独立游戏素材。JPEG 转换时校正方向，WebP 转换时保留透明度。当前没有图片病毒扫描。 |
| Prompt injection | 创作者文本只作为 user message 的**数据**进入 planner；模型没有任何工具、文件系统或网络访问，拿不到 API key、数据库或对象存储凭据；它的输出还要过确定性校验器，最后在沙箱里运行 | 模型仍可能把"忽略上面的规则"之类的话写进 HTML 或玩法里；产物层没有内容审核，见第 11 节 |
| 密钥 | provider key、MinIO 密钥、session secret 只在后端进程的 `Settings` 里；前端只拿到 `minio_public_endpoint` 拼出的公开 URL；仓库只有 `.env.example` 占位符 | Compose 默认值就是占位值，真实 key 放被忽略的 `.env` |
| 对象存储 | bucket 策略只放行 `games/*` 的匿名 `s3:GetObject`；`assets/*`（原始素材）与 bucket 列表保持私有；写入只有后端凭据能做 | 策略是全量覆盖式设置，`initialize_bucket` 每次启动重写；没有按目录拒绝写入的显式 Deny（匿名写本来就无权限） |
| CORS | MinIO 的 `MINIO_API_CORS_ALLOW_ORIGIN = WEB_ORIGIN`，浏览器可跨域拉游戏文件 | 只允许一个来源；不同端口部署要改 `WEB_ORIGIN` |
| 会话 | 服务端 `sessions` 行 + HttpOnly cookie（`SameSite=Lax`、`Path=/`、7 天、`Secure` 在 `debug=false` 时开启）；退出删除行；`get_current_user` 先做 UUID 格式校验再查库 | 无 CSRF token（依赖 SameSite=Lax + JSON/携带 cookie 的接口形态）；本地用 http://localhost，浏览器把 localhost 视为可信来源才收 Secure cookie |
| 资源归属 | 任务详情、草稿预览、发布都校验 `owner_id`；别人的资源统一返回 `404` 而不是 `403` | — |

---

## 7. 失败恢复

| 失败点 | 系统行为 | 数据后果 |
|---|---|---|
| 模型调用异常/超时 | `call_llm` 在本步重试一次；两次都失败 → 任务 `failed`，`error_summary` 写明步骤与原因 | 无版本行、无对象；两行失败摘要可查 |
| 模型输出不是合法 JSON / 缺字段 | 同一路径：记录拒绝原因和原文摘要，重试一次，仍失败则 `failed` | 同上 |
| 校验失败 | 进 `repair`，最多 2 次（实现 1 次 + 修复 2 次 = 最多 3 次校验） | 任务 `failed`，每次 validator 都有 `FAIL` 摘要 |
| 上传（packer）失败 | 捕获 S3/网络/IO 异常 → `TaskFailed`；`manifest.json` **最后**上传，它的存在即代表包完整 | 不写 `game_versions`，任务 `failed`；已上传的零散对象成为孤儿（不影响任何已发布版本，也无人引用） |
| 发布失败 | 发布前先 `stat` manifest 与 entry 两个对象；缺失 → `409` 并保持旧 published 版本；DB 写入在 `get_session` 的单个事务里，异常整体回滚 | 首页仍指向旧版本；对象存储不可变，旧文件不受影响 |
| 重复发布 | 第二次请求找不到 draft → `409`；或同一版本重复提交时唯一索引 + 先删旧行保证"一个游戏一张卡片" | 首页卡片数不变，`test_publish` 覆盖 |
| Play 加载失败 | `GameFrame` 在 manifest 拉取失败、协议版本不符、入口非法时显示"加载失败：<原因>"；Play 页面另提供"返回首页" | 无服务端状态变化 |
| Worker 崩溃 | 任务行停在 `running`；`claim_next_task` 用 `FOR UPDATE SKIP LOCKED` 同时认领 `pending` 与 `updated_at` 超过 5 分钟租约的 `running`，认领时刷新 `updated_at` | 任务被另一轮重新执行；`process_task` 幂等（终态直接返回） |
| 数据库/对象存储短暂不可用 | `/api/health` 返回 `503`，Compose 健康检查据此判定；worker 每 5 秒探测依赖，不可用时暂停认领并删除心跳文件 | 已提交数据不受影响 |

---

## 8. 可观测性

一条任务编号（`generation_tasks.id`）能串起整条链路：

```
POST /api/tasks → task_id（页面"任务编号"、日志 task=…、数据库主键）
      ├─ agent_steps(task_id)            每步的输入/输出摘要，按 created_at 排序
      ├─ generation_tasks.current_step   当前/最后一步
      ├─ packer 输出                      games/<game_id>/<version_id>/ 三个对象
      ├─ game_versions(task_id → game_id) 版本编号 manifest_key、status
      └─ GET /api/games/:id              前台最终加载的 manifest_url
```

现场怎么查：

```sh
# 前端/API 日志
docker compose logs -f api
# worker 日志：每个任务两行，claim 与 finish，失败时带步骤与原因
docker compose logs -f worker
# 按任务编号查步骤
docker compose exec db psql -U arcade -d arcade -c \
  "SELECT step_name, model, left(output_summary, 80) FROM agent_steps WHERE task_id='<task-id>' ORDER BY created_at;"
# 查版本与发布状态
docker compose exec db psql -U arcade -d arcade -c \
  "SELECT id, status, manifest_key FROM game_versions WHERE game_id='<game-id>';"
```

日志一律带 `task=<uuid> step=<name>`；`agent_steps.model` 记录本次实际使用的模型名（mock 时为 `mock`），所以"这次到底是不是真模型"在数据库里就能看出来。对象存储侧可以用 MinIO Console（`:9001`）按 key 看到每个版本的三个文件。

`docs/verification/` 是逐票留证目录：`ticket-01.md`（基础设施）、`ticket-04.md`（任务与状态机）、`ticket-07.md`（种子、系统设计、S1–S4 整体验收），每个用例都能对上具体的命令、截图或数据库查询。

---

## 9. Google / GitHub OAuth 完整接入设计

当前状态：`backend/app/routers/auth.py` 末尾有四个 stub 路由（`GET /api/auth/google`、`/google/callback`、`/github`、`/github/callback`），返回 `501`，注释写了每一步。前端登录页**没有** OAuth 按钮。

**数据模型**：新增一张表，而不是给 `users` 加列——一个人可以有多个第三方身份，而邮箱登录的用户也可能后来绑定 Google。

```sql
CREATE TABLE oauth_accounts (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider     text NOT NULL CHECK (provider IN ('google', 'github')),
    provider_uid text NOT NULL,              -- OIDC sub / GitHub 数字 id
    email        text,                       -- 提供方返回的邮箱快照，仅供排查
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, provider_uid)          -- 一个第三方身份只能绑一个账号
);
CREATE INDEX ix_oauth_accounts_user ON oauth_accounts (user_id);
```

`users.hashed_password` 对纯 OAuth 用户存哨兵值 `!oauth`（argon2 无法验证通过），这样"设密码"可以留作后续动作，也不会被密码登录绕过。

**回调流程**（Google 与 GitHub 同构，差异只在端点）：

1. `GET /api/auth/google`：生成 `state`（随机 32 字节）与 PKCE `code_verifier`，把两者写进短时签名 cookie（`oauth_state`，`Max-Age=600`，HttpOnly），302 到 `https://accounts.google.com/o/oauth2/v2/auth?response_type=code&scope=openid email&...`。GitHub 只带 `state`（不支持 PKCE），scope 用 `read:user user:email`。
2. `GET /api/auth/google/callback?code&state`：校验 `state` 与 cookie 完全一致（CSRF）；用 code + verifier 换 token；只取 `sub`、`email`、`email_verified`（GitHub 取 `/user` 的 `id` 与 `/user/emails` 里的 primary+verified 邮箱）。不保存 access token——我们不需要调第三方 API。
3. 查找/绑定账号（见下），创建 `sessions` 行，设置与 `/login` 完全相同的 cookie，302 到 `/`。

**账号绑定策略**：

| 情况 | 行为 |
|---|---|
| `(provider, provider_uid)` 已存在 | 直接登录对应 `users` 行 |
| 身份不存在，但提供方返回**已验证**邮箱且 `users.email` 命中 | 把身份插到该用户下（自动绑定），并记一条日志；这是"同邮箱合并" |
| 身份不存在，邮箱未验证或没有邮箱 | 不按邮箱合并（防止邮箱抢注），创建新用户（`hashed_password='!oauth'`）+ 身份行 |
| 同一邮箱已有两个第三方身份 | 各自绑定到同一 `users` 行，互不冲突 |

**替换 stub 的步骤**（大约半天）：

1. `backend/requirements.lock` 加 `authlib`，`Settings` 加 `google_client_id/secret`、`github_client_id/secret`、`oauth_redirect_base`；
2. 新增 migration `0003_oauth_accounts` 与 `OAuthAccount` 模型；
3. 把四个 stub 的注释逐条实现成上面三步；`state` cookie 复用 `SESSION_SECRET` 签名；
4. 前端 Login/Register 页加"用 Google/GitHub 登录"按钮（`<a href="/api/auth/google">`），回调后与密码登录一样靠 `/api/auth/me` 恢复会话。

---

## 10. 技术栈选型理由

| 层 | 选择 | 理由 |
|---|---|---|
| 前端 | Vite + React 19 + TypeScript + Tailwind CSS 4，不引 UI 组件库 | 两天内要交付五个页面，React 的组件复用足够；Tailwind 让"游戏广场/预览"这类视觉优先页面不写额外 CSS；不引组件库是为了避免为几个按钮对抗别人定的样式 |
| 后端 | FastAPI（Python 3.12）+ Pydantic v2 + SQLAlchemy 2.0 + Alembic | 类型驱动的请求校验和自动 OpenAPI；与 worker 同一语言，状态机代码与 API 共享模型；SQLAlchemy 2.0 的 typed ORM 让 mypy 严格模式可用；Alembic 让 schema 变更可复查 |
| 数据库 | PostgreSQL 15 | 需要 `text[]` 标签、`gen_random_uuid()`、带时区时间、以及"每游戏一个 published 版本"的**部分唯一索引**——这是核心不变量，交给数据库比交给应用层可靠；`FOR UPDATE SKIP LOCKED` 让任务认领天然支持多 worker |
| 对象存储 | MinIO（S3 兼容） | 游戏产物必须是"浏览器可直接 GET 的远端地址"（题面验收），S3 的 key 语义天然对应"每版本一个目录"；本地 Docker 一键起，且接口与线上 S3/OSS 一致，换供应商只改 endpoint |
| Agent 编排 | 自研顺序状态机（ADR-0002） | 五个步骤严格顺序、单机 worker，框架带来的图路由/检查点在这里是净成本；每步落库让"生成过程可解释"成为默认行为 |
| 模型服务 | OpenAI 兼容接口，`LLM_MODEL` 配置 | `LLMClient` Protocol 隔离供应商；换模型只改环境变量；测试与本地演示注入 `MockLLMClient`，不消耗配额且可重复 |
| 认证 | 邮箱 + argon2 + 服务端 session 表 | 比 JWT 更容易"退出即失效"（删行），符合 S2 的"退出后受保护接口拒绝"；OAuth 设计见第 9 节 |
| 部署 | Docker Compose 五服务 | 题面交付物是本地 Demo，`docker compose up --build` 一条命令就要能起全套并自举数据；不引入 k8s/Terraform 是范围取舍 |

---

## 11. 已知问题与局部 Mock 边界

**模型 Mock 的边界（最重要的一条）**

- 第三款预置游戏「猫接鱼」来自 ticket 07 的 `LLM_MOCK=1` 演示。随后以 DeepSeek 官方 API 完成一次独立的真实生成验证，任务编号和产物检查见[真实生成记录](verification/deepseek-live.md)。
- `MockLLMClient` 只做两件事：从创意文本里抓"多少条鱼""多少秒"两个数字，然后用固定模板渲染一个真实可玩的接鱼游戏（Canvas、方向键/指针移动、倒计时、`GAME_OVER` 契约）。它**不懂**自由创意——换成"太空射击"或"解谜"，产物仍是接鱼模板。
- 两种模式共用 HTTP 上传、图片校验、任务表、状态机、确定性校验器、MinIO 打包、版本行、发布和 Play 加载。真实模式在 worker 中配置供应商的 `LLM_API_KEY`、`LLM_MODEL` 和 `LLM_BASE_URL`，关闭 `LLM_MOCK`。
- 数据库里 `agent_steps.model = 'mock'`，任何一条生成记录都能看出走的是哪条路径。

**其它已知问题**

| 问题 | 现状 | 影响 |
|---|---|---|
| 进度靠 2 秒轮询，不是 SSE/WebSocket | 前端 `setInterval` 拉 `/api/tasks/:id`，有请求序号防乱序 | 进度有几秒延迟；多一次请求/2 秒 |
| 无内容审核、无生成成本统计、无速率限制 | 未实现（spec 的 Out of Scope） | 恶意创意或超量提交只能靠人 |
| 无多版本并存 UI | 发布时旧 published 行被删除（对象仍在存储里） | 不能一键回滚到上一版；回滚要手工改库或重新发布 |
| 校验器只做静态检查 | 不执行 JS、不测可玩性 | "代码合法但游戏坏掉"要靠人工预览发现 |
| 沙箱不隔离网络 | 见第 6 节 | 生成代码可发跨域请求 |
| 孤儿对象 | packer 中途失败、或发布替换旧版本后旧对象仍留 | 存储只增不减；没有清理任务 |
| seed 按标题判重 | 同名游戏存在即跳过 | 用户自建同名游戏会阻止对应种子插入（已在 `seed.py` 注释说明） |
| 测试共用 Compose 的 MinIO | 迁移测试用随机 schema，存储测试用随机前缀并清理 | 不应在共享环境跑 pytest（会占用真实 bucket） |
| 无 CI | 全部命令手动跑，记录在 `docs/verification/` | 回归靠自觉 |
| 前端无 E2E 自动化 | Vitest + jsdom 覆盖组件逻辑，跨系统路径靠人工浏览器验收 | 布局类问题（如 iframe 高度）只能靠截图发现 |
| OAuth 未实现 | 四个 501 stub + 第 9 节设计 | 只能邮箱密码登录 |

---

## 12. 如果再给一周

第一优先级是把"生成"从演示级做成产品级：接真实模型并加**多候选 + 自动试玩验证**（用无头 Chromium 真的把生成的游戏跑 10 秒，看 `GAME_OVER` 是否触发、素材是否绘制），让校验器从静态检查升级为行为验证；同时把进度改成 SSE、给任务加重试/取消、按 token 记成本与限额。第二优先级是内容可信与运营：多版本并存 + 一键回滚、生成历史列表、举报/下架与内容审核接口、对象清理任务。第三优先级是工程化：GitHub Actions 跑 pytest/ruff/mypy/前端测试 + 一条 Playwright E2E（登录→生成→发布→匿名游玩），结构化日志 + trace id + 基础指标（任务时长、失败率、每步耗时），以及 OAuth 落地和部署到一台真实服务器（反向代理 + HTTPS + 独立 bucket）。如果只剩两天，我会先做"真实模型 + 行为验证 + E2E"这三件，因为它们直接决定生成的游戏是不是真的能玩。
