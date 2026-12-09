# Arcade Studio · AI 互动游戏平台

创作者描述玩法并上传 1–5 张图片。后台多 Agent 生成可玩的小游戏，创作者确认预览后可发布。访客从首页点开卡片，浏览器从对象存储动态加载游戏。

当前状态：S1–S4 四个故事全部实现并通过验收，五服务 Compose 一条命令起全套，首次启动自动建表、建 bucket、写入三款已发布示例游戏（其中「猫接鱼」来自一次真实 Create 流程）。

- 系统设计（架构、数据模型、接口、状态机、产物协议、安全、失败恢复、OAuth 设计、已知问题）：[docs/system-design.md](docs/system-design.md)
- 产品规格与范围：[docs/spec.md](docs/spec.md)
- 故事验收口径：[docs/story-acceptance.md](docs/story-acceptance.md)，代码验收规范：[CODING_STANDARDS.md](CODING_STANDARDS.md)，术语：[GLOSSARY.md](GLOSSARY.md)
- 实际运行证据：[docs/verification/](docs/verification/)（最新一份 [ticket-15.md](docs/verification/ticket-15.md)，完整流程见 [ticket-07.md](docs/verification/ticket-07.md)）
- 关键决策：[ADR-0001 沙箱 iframe](docs/adr/0001-sandboxed-iframe-game-runtime.md)、[ADR-0002 自研状态机](docs/adr/0002-hand-rolled-state-machine.md)

## 本地启动

需要启用 Linux 容器的 Docker Desktop，或带 Compose 和 BuildKit 的 Docker Engine。运行项目只需 Docker，不需要在宿主机安装 Python、Node.js、PostgreSQL 或 MinIO。在仓库根目录执行：

```sh
docker compose up --build
```

首次启动会构建镜像、创建 PostgreSQL 与 MinIO 数据卷。`api` 等到数据库和 bucket 健康后自动执行 `alembic upgrade head` → 创建 `arcade-games` bucket 并写入 `games/*` 匿名只读策略 → 幂等 seed（三款已发布游戏），就绪后 `worker` 与 `web` 才启动。首页此时就有三款可玩的游戏。后续启动保留已有数据，seed 按标题判重，不会重复插入。

后台启动并等五个服务健康：

```sh
docker compose up --build -d --wait
docker compose ps          # 五个服务都应显示 healthy
```

停止：`docker compose down`（保留数据卷）；`docker compose down -v`（连同数据卷一起删掉，下次启动回到"空数据卷首次启动"）。

### 服务端口

| 服务 | 地址 / 用途 |
|---|---|
| web | <http://localhost:5173>，React 构建产物由 nginx 托管，`/api` 反向代理到 api |
| api | <http://localhost:8000/api/health>，就绪返回 `{"status":"ok"}`；数据库或 bucket 不可用返回 503。接口文档在 `/docs` |
| worker | 无端口；轮询任务表执行状态机，健康检查读容器内心跳文件 |
| db | PostgreSQL 15，只有 Compose 网络内可达（映射端口不对外） |
| minio | S3 API <http://localhost:9000>，Console <http://localhost:9001>（用 `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` 登录） |

演示账号（仅本地数据卷存在）：`demo@arcade.studio` / `arcade-demo-2026`；也可以直接注册新账号。

### 没有模型 key 时怎么跑生成

默认配置不调用模型服务：`.env.example` 与 Compose 里的 `LLM_API_KEY`、`LLM_MODEL` 都是占位符，只有在你提交任务时才会走到模型调用。两种做法：

```sh
# A. 配置 .env 中的 LLM_API_KEY、LLM_MODEL 和供应商 LLM_BASE_URL，再启动 worker
cp .env.example .env    # 然后填入真实值

# B. 没有 key：停掉默认 worker，用 mock 模型起一个临时 worker（本次交付就是这样跑的）
docker compose stop worker
docker compose run -d --rm --name worker-mock -e LLM_MOCK=1 worker
# 演示结束后恢复
docker stop worker-mock && docker compose start worker
```

mock 模型只从创意里读出"几条鱼/多少秒"，然后返回固定的接鱼游戏模板——它是一个确定性替身，不是真模型。边界写在 [docs/system-design.md 第 11 节](docs/system-design.md#11-已知问题与局部-mock-边界)，生成记录里 `agent_steps.model` 会是 `mock`。

Create 支持一次混合上传 1–5 张 PNG、JPEG（`.jpg` 或 `.jpeg`）和静态 WebP，每张最多 5 MB、1600 万像素。APNG 会逐帧校验，所有帧按画布面积累计最多 6400 万像素。可在创意里写「图 1 做主角、图 2 做背景、图 3 做道具」。移除一张图时其他编号保持不变，任务页可查看提交时的编号。

每张原件独立保存在 MinIO 私有路径。JPEG 会按照片方向转换为 PNG，静态 WebP 转换时保留透明度。视觉开启时，模型通过一张编号拼图规划多图用途，游戏包使用各自的 PNG；单张图沿用 `assets/player.png`。

使用支持图片输入的模型时，在 `.env` 设置 `LLM_VISION=true` 并重新创建 worker。worker 以 PNG 内联图片到模型请求，本地 MinIO 无需对公网开放。模型预览长边最多 768 像素、PNG 字节数最多 250 万。游戏使用打包后的素材及其相对路径。纯文本模型保持 `LLM_VISION=false`。

### `.env.example` 各项含义

| 变量 | 用途 |
|---|---|
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | PostgreSQL 初始化用的库名、用户、密码 |
| `DATABASE_URL` | API/worker 的连接串，用户名密码库名必须与上面一致；特殊字符要 URL 编码 |
| `MINIO_ENDPOINT` | API/worker 访问 MinIO 的容器内地址（`http://minio:9000`） |
| `MINIO_PUBLIC_ENDPOINT` | 浏览器访问 MinIO 的地址（`http://localhost:9000`），拼进 manifest / 封面 URL |
| `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` | MinIO root 凭据，同时是后端写对象用的凭据 |
| `MINIO_BUCKET` | 存放游戏包与素材的 bucket，默认 `arcade-games` |
| `WEB_ORIGIN` | 允许跨域读取游戏文件的前端来源（无尾斜杠），也决定 `Secure` cookie 之外的开发假设 |
| `LLM_MODEL` | 真实模型 ID；接 OpenAI 兼容接口时用它切换模型 |
| `LLM_API_KEY` | 模型服务的 key，只在后端进程里使用 |
| `LLM_BASE_URL` | 模型服务的 Chat Completions 兼容接口地址 |
| `LLM_VISION` | 是否在模型请求中内联素材的 PNG 版本，默认关闭 |
| `SESSION_SECRET` | 会话/签名用途的随机串，分享 Demo 前务必替换 |

`.env` 已被 `.gitignore` 忽略，仓库里只有 `.env.example` 的占位值。

## 目录结构

```
arcade-studio/
├── compose.yaml                # web / api / worker / db / minio
├── backend/
│   ├── app/
│   │   ├── main.py             # FastAPI 应用与 /api/health
│   │   ├── bootstrap.py        # 迁移 → bucket → seed，容器启动入口
│   │   ├── models.py           # 七张表的 SQLAlchemy 模型
│   │   ├── seed.py             # 幂等种子：三款已发布游戏
│   │   ├── worker.py           # 状态机 planner→implementer→validator→repair→packer
│   │   ├── llm/client.py       # LLMClient 协议、OpenAI 实现、mock 替身
│   │   ├── routers/            # auth / games / tasks / publish
│   │   └── storage.py          # MinIO 客户端、公开 URL、bucket 策略
│   ├── migrations/versions/    # 0001_initial_schema、0002_task_inputs
│   ├── static_games/           # 三个 seed 游戏包（game-c 附 PROVENANCE.md）
│   └── tests/                  # pytest（真实 PostgreSQL + MinIO）
├── web/
│   └── src/
│       ├── pages/              # Home / Play / Login / Register / Create / TaskDetail
│       ├── components/         # GameFrame（清单→沙箱 iframe→GAME_OVER）、ProtectedRoute
│       └── lib/api.ts          # fetch 封装与响应类型
├── seed_assets/                # 上传用的猫图与生成脚本（generate_cat.py）
├── infra/minio/                # 固定版本的 MinIO 源码构建
└── docs/                       # spec、system-design、adr、story-acceptance、verification
```

## 测试与静态检查

后端测试连真实的 PostgreSQL 与 MinIO（每个用例建独立 schema / 随机对象前缀并清理），模型层在测试里注入 `MockLLMClient`：

```sh
docker compose exec api python -m pytest -q          # 后端全部用例
docker compose exec api mypy                         # 严格模式，app/ 全量
docker compose exec api ruff check .                 # 规则：E,F,I,UP,B
docker compose exec api ruff format --check .        # 格式
docker compose exec api alembic check                # 模型与迁移是否漂移
```

前端（宿主机需要 Node.js 22.12+ 与 `npm ci`，或直接用容器构建）：

```sh
cd web && npm test        # Vitest + Testing Library
cd web && npm run typecheck
cd web && npm run build   # 等价于 typecheck + vite build，nginx 镜像就是这样构建的
```

浏览器验收（S1–S4 的跨系统路径）按 [docs/verification/ticket-07.md](docs/verification/ticket-07.md) 的步骤手动走，那里有每一步的截图与浏览器操作记录。

需要前端热更新时：先停掉占用 5173 的 `web` 容器（`docker compose stop web`），在 `web/` 下 `npm ci && npm run dev`。开发服务器与 nginx 都把 `/api` 转发给 FastAPI。

## 三款示例游戏

| 游戏 | 来源 | 版本产物 |
|---|---|---|
| 方块接球 | 手写游戏包 `backend/static_games/game-a/` | `games/game-a/manifest.json` |
| 点击消色 | 手写游戏包 `backend/static_games/game-b/` | `games/game-b/manifest.json` |
| 猫接鱼 | **Create 流程生成并发布**，任务 `05fae5e5-…`、版本 `7bf778e2-…`；产物复制到 `backend/static_games/game-c/` 供 seed 使用 | `games/game-c/manifest.json` |

`backend/static_games/game-c/PROVENANCE.md` 记录了任务编号、版本编号、上传素材与对象存储路径；当前这套数据卷上还能直接打开 `/tasks/05fae5e5-7a48-4733-87fe-2618043d55a3` 看到当时的步骤流与预览。

## 提交前逐项核对

状态截至本次交付（逐条结论与证据见 [docs/verification/ticket-07.md](docs/verification/ticket-07.md) 第 8 节）。

- [x] Demo 启动说明：README 提供 `docker compose up --build` 一键启动、依赖与初始化说明；已从干净数据卷复现（`ticket-07.md` 记录了启动日志与首页三款游戏的结果）。
- [x] 至少 3 款预置已发布游戏，其中「猫接鱼」可追溯到 Create 生成与发布；种子数据与对应版本产物都保留在仓库里（`backend/static_games/`）。
- [x] `.env.example` 列出必需变量及用途，示例值全部是占位符，无真实密钥。
- [x] 系统设计文档：[docs/system-design.md](docs/system-design.md)，含架构图、接口、数据模型、Agent 编排、产物协议、安全、失败恢复、可观测性、OAuth 设计、技术栈取舍与已知问题。
- [x] 技术栈取舍理由：同文档第 10 节。
- [x] 测试与验证记录：后端 pytest、前端 Vitest、mypy、ruff、alembic 的实际命令与结果，以及浏览器操作与截图，均在 `docs/verification/`。
- [x] 完成度说明：已完成 / 未完成 / 局部 Mock / 再给一周的迭代安排写在 [docs/system-design.md 第 11、12 节](docs/system-design.md#11-已知问题与局部-mock-边界)。
- [x] AI 协作记录：见下节。
- [x] GitHub 仓库链接：<https://github.com/74tutututu/arcade-studio>，按层分批提交，提交记录见仓库提交页。
- [x] 5 分钟以内的演示视频：[arcade-studio-demo-2026-12-10.mp4](https://github.com/74tutututu/arcade-studio/releases/download/demo-video-2026-12-10/arcade-studio-demo-2026-12-10.mp4)（3 分 39 秒），覆盖登录/Create/生成进度/预览/发布/Home/Play/数据库/服务日志；分镜脚本见 [ticket-07.md 第 5 节](docs/verification/ticket-07.md)。
- [x] 已通过 Create 使用 DeepSeek 官方 `deepseek-flash` 完成一次真实生成。见[任务和产物验证记录](docs/verification/deepseek-live.md)。首页预置的「猫接鱼」仍来自 ticket 07 的 Mock 演示。
- [x] 已通过 Create 使用 `MiniMax-M4`（`LLM_VISION=true`）完成一次真实生成并在浏览器试玩，见 [ticket-08.md](docs/verification/ticket-08.md)。

## AI 协作记录

- **工具**：Claude Code 作为主开发环境，按票据（`.scratch/arcade-studio/issues/01–07`）逐张推进；每张票据的实现、验证记录都留在 `docs/verification/`。
- **关键 prompt**：用 `docs/spec.md` + `docs/story-acceptance.md` + `CODING_STANDARDS.md` 约束实现口径；每个 ticket 明确"写测试 → 实现 → 用真实服务验证 → 留证"。
- **AI 贡献估计**：代码与文档约九成由 AI 起草，人工负责选题边界、验收口径、以及下面这些返工判断。
- **人工 review 与典型修复**（都留有记录）：
  - ticket 04：任务输入原本寄生在 `games.description` 上，人工指出后拆成 `generation_tasks.prompt / input_asset_key` + 迁移 0002；
  - ticket 07：Play 页 iframe 在 Chrome 里只有 150px 高（`h-full` 在 flex 子项里无 definite 高度可解析，iframe 又是 replaced element），靠浏览器截图发现后改为 `absolute inset-0 h-full w-full`；
  - ticket 07：首次 Create 提交用了带 GBK 编码的 curl 表单，创意文本在库里变成乱码，删除重来并改用 UTF-8 文件作为表单值；
  - 静态检查：把全仓 ruff 从 38 项清零、`seed.py` 的两条历史 mypy 告警用 `TypedDict` 消除。
- **测试方法**：后端 API/集成测试连真实 PostgreSQL 与 MinIO（不是替身），模型层注入确定性替身；前端组件测试用 Vitest；跨系统路径用真实浏览器走一遍并截图。

## 参考产品（题面要求）

1. [Astrocade 首页](https://www.astrocade.com/)：选一张愿意点的游戏封面，记下促使你点击的信息。
2. 试玩 [Cyber Block Pop](https://www.astrocade.com/games/cyber-block-pop/01KS3WQ1TENSVVHXSS3447XVYS)：把紫色方块拖到高亮位置，观察第一次操作提示与得分反馈，再找重玩与切换游戏的入口。
3. [Create 入口](https://www.astrocade.com/create)：为自己的 Demo 写一句创意，写清玩家做什么、何时结束、上传的素材用在哪里。

本项目的验收样例就是："上传一张猫的 PNG，用方向键控制它在 30 秒内接到 3 条鱼；接够获胜，超时失败"。把目标改成 5 条再生成一次，可以看到玩法规则确实跟着输入变化（截图在 `docs/verification/ticket-07-five-target-mid.png`）。
