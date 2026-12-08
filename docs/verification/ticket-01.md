# Ticket 01 · 基础设施与数据库 Schema 验证记录

日期：2026-12-08。范围：S1–S4 共用基础设施，对应 `.scratch/arcade-studio/issues/01-infra-schema.md`。

起始提交：`a564955eba7abb3b4433ea53fd5d6dd773c08c85`。已验收对象为当前工作区，按用户要求暂不提交 Git；实现文件快照见本目录 `ticket-01-source.sha256`。工作开始前已有的规格、术语表与 ADR 保留为需求来源。

## 故事 / ticket 验收

| 要求 | 实际结果 | 证据 |
|---|---|---|
| 一条命令启动五个服务 | 使用独立项目 `arcade-studio-ticket1-clean` 与全新 PostgreSQL、MinIO 数据卷，`docker compose -p arcade-studio-ticket1-clean up --build -d --wait --wait-timeout 180` 返回 0；web、api、worker、db、minio 全部 healthy | [启动日志](ticket-01-startup.log)、[服务状态](ticket-01-services.jsonl) |
| PostgreSQL 七张业务表及字段与规格一致 | 自动迁移至 `0001_initial_schema`；users、sessions、assets、games、game_versions、generation_tasks、agent_steps 全部存在，另有 Alembic 自身版本表；迁移测试逐表核对字段 | [数据库实查](ticket-01-schema.txt)、[测试日志](ticket-01-tests.log)、`backend/tests/test_schema.py` |
| 迁移可重复执行，保持已有数据 | 在独立随机 schema 迁移后写入用户，再次运行迁移仍可读取原记录；`alembic check` 无模型差异；外键、任务状态、单游戏单个已发布版本约束生效 | 同上 |
| MinIO bucket 自动创建并支持 CORS | `arcade-games` 自动创建；真实 S3 PUT 后，带 `Origin: http://localhost:5173` 的匿名 GET 返回预期 manifest JSON 和正确 `Access-Control-Allow-Origin`；OPTIONS 预检通过 | `backend/tests/test_storage.py`、[测试日志](ticket-01-tests.log) |
| 初始化幂等与访问边界 | 重复完整 bootstrap 后原对象仍存在；非允许来源无 CORS 授权头；匿名读取上传素材、列 bucket、覆盖游戏文件均返回 403 | 同上 |
| 健康接口 | API 8000 端口与 web 5173 代理均返回 200、`{"status":"ok"}`；实际数据库或 MinIO 地址不可达时，API 测试返回 503 | [HTTP 记录](ticket-01-http.json)、`backend/tests/test_health.py` |
| 配置和启动说明 | `.env.example` 提供数据库、MinIO、LLM、会话与浏览器域名变量及用途；README 说明依赖、启动、检查、持久化和当前范围 | `.env.example`、`README.md` |

首次运行复用了构建缓存，但数据卷和 Compose 网络均为新建，没有挂载宿主机源码、数据库或对象存储目录，也没有使用真实供应商密钥。此前已完整构建前端、后端与 MinIO 源码镜像。

## 自动化与静态检查

| 实际命令 | 结果 |
|---|---|
| `docker compose -p arcade-studio-ticket1-clean exec -T api python -m pytest -q` | **9 passed, 1 warning，19.22 秒**；真实 PostgreSQL 与 MinIO，无数据库 / 存储 Mock |
| `docker compose -p arcade-studio-ticket1-clean exec -T api mypy` | `Success: no issues found in 9 source files` |
| `docker compose -p arcade-studio-ticket1-clean exec -T api ruff check .` | `All checks passed!` |
| `docker compose -p arcade-studio-ticket1-clean exec -T api ruff format --check .` | `14 files already formatted` |
| `docker compose -p arcade-studio-ticket1-clean exec -T api alembic check` | `No new upgrade operations detected.` |
| `npm run build`（web 目录）及 `docker compose build web minio` | TypeScript 检查、Vite 生产构建、固定源码版本 MinIO 构建全部成功 |
| `docker compose config --quiet`、`git diff --check` | 均通过 |

唯一测试告警来自 Starlette TestClient 引用 anyio 的废弃别名，不影响九项测试结果。健康接口的初始 404，以及 bucket 尚未初始化时的失败，均在实现过程中实际跑出；补齐接口、依赖检查和 bootstrap 后，相同边界的测试转为通过。

## 代码验收

使用 code-review 技能按两个轴独立只读审查。由于用户要求保留未提交状态，对比范围采用起始提交到工作区，并显式纳入新建实现文件。

- **Standards：通过。** 未发现规范违反、具有实质影响的代码异味，或 ticket 01 范围内明确的基础设施正确性 / 安全缺陷。审查覆盖代码规范、故事验收与已接受 ADR；确认真实依赖测试、职责划分、凭据边界及 MinIO 源码校验。
- **Spec：通过，0 项发现。** 独立核对 ticket 01 六项验收要求，逐字段比对七张表、迁移与规格；确认 bucket 初始化、前端域名 CORS、健康接口响应、环境变量和启动说明均符合要求。复核全新数据卷启动、五服务健康状态、HTTP、真实对象存储 GET / OPTIONS 及九项测试证据，未发现需求遗漏、超范围业务或错误实现。

## 实现范围与环境记录

- web 为可构建、可访问的 React 骨架；worker 为真实运行、带依赖检查和心跳的进程骨架。登录、游戏列表 / 游玩、生成状态机、发布和示例游戏属于后续 ticket，S1–S4 完整业务故事仍待实现。
- 本轮未调用 LLM，也未把生成过程伪装为完成。数据库和对象存储均为真实服务。
- Docker Hub 认证请求在本机网络超时；MinIO 旧版官方镜像无法公开拉取、旧二进制地址返回 HTTP 410。改用 Amazon ECR Public 的 Docker 官方基础镜像，并从固定 MinIO RELEASE 源码构建，校验归档 SHA-256 与 Go 模块校验和。
- MinIO 的 CORS 使用服务端环境变量配置；没有依赖该版本未实现的 S3 bucket CORS 设置接口。
- 用户最新要求为代码完成后不提交并关机。收尾确认 HEAD 仍为起始提交、暂存区无改动，35 个实现文件的 SHA-256 与验收快照全部一致；本轮未执行 Git commit。
- 收尾执行 `docker compose -p arcade-studio-ticket1-clean down`，退出码为 0，五个验收容器和本次网络已移除；再次查询确认容器数为 0，PostgreSQL 与 MinIO 两个数据卷均保留。源码和验收日志已保存，再按用户要求安排正常关机。
