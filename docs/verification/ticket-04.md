# Ticket 04 · 生成任务 API 与 Worker 状态机验证记录

日期：2026-12-08。范围：S3 创作者生成并预览，对应 `.scratch/arcade-studio/issues/04-task-api-worker.md`，ADR-0002 自研状态机。

按用户要求未提交 Git；以下结果均来自当前工作区的实际运行。

## 故事 / ticket 验收

| 要求 | 实际结果 | 证据 |
|---|---|---|
| 登录后提交创意 + PNG 得到任务编号 | `POST /api/tasks` 返回 201 与 `task_id`；任务行保存 `prompt`、`input_asset_key`，游戏行只写占位值 `title=生成中 / description='' / cover_key=None` | `backend/tests/test_tasks.py::test_create_task_stores_inputs_on_the_task_row`、下文「真实 Worker 轮询演示」H1 前后对照 |
| 上传校验（类型、大小、签名） | 非 PNG、仅前 4 字节像 PNG、超 5 MB 均返回 400 且不写任何行；恰好 5 MB 通过 | `test_invalid_upload_returns_400_and_writes_nothing`（4 组参数）、`test_exactly_five_megabytes_is_accepted` |
| 只能查看自己的任务 | 他人任务 404、未登录 401、不存在的任务 404 | `test_other_user_cannot_view_task` |
| 状态机推进与每步留痕 | pending → running → succeeded；`agent_steps` 依次为 planner、implementer、validator、packer；`current_step` 同步更新 | `test_task_succeeds_with_draft_version_and_bundle_in_storage`、真实轮询日志 |
| 失败路径：校验失败 + 修复耗尽 | 缺 `postMessage` 的代码连续失败 3 次（实现 + 2 次修复）后 `failed`，`error_summary` 指出缺失契约，无 draft 版本、无对象残留 | `test_task_fails_after_two_repairs_without_draft_version` |
| 失败路径：素材缺失 / 未引用素材 | 声明素材但对象不存在、或代码从未引用素材路径，均判失败 | `test_missing_uploaded_asset_fails_validation`、`test_game_that_never_references_the_uploaded_image_fails` |
| 失败路径：模型调用异常 | 首次调用异常后重试一次，仍失败则任务 failed，记录两行 planner | `test_model_failure_is_retried_once_then_task_fails` |
| 失败路径：打包写入失败 | 上传异常时不写 GameVersion，packer 仍留一行 `FAILED:` 记录 | `test_packer_upload_failure_writes_no_version_but_records_the_step` |
| 打包产物与版本 | MinIO 路径 `games/{game_id}/{version_id}/` 下有 manifest.json、index.html、assets/player.png；manifest 字段符合规格；GameVersion 为 draft；游戏标题改为生成的「猫接鱼」 | 同上成功路径测试 + 真实轮询演示的对象清单 |
| 预览入口（ticket 06 依赖） | 任务成功时返回 `draft_version_id` 与 `preview_manifest_url`；`GET /api/games/:id/versions/:version_id` 仅所有者可读，他人 404、未登录 401 | `test_owner_can_preview_draft_version_but_strangers_cannot` |
| 摘要截断 | 模型输出超长时 `output_summary` 恰为 2000 字符 | `test_long_model_output_is_truncated_in_agent_steps` |
| Worker 崩溃回收 | 超过 5 分钟租约的 running 任务被重新认领，刚认领的任务不会被二次取走 | `test_stuck_running_task_is_reclaimed_after_its_lease_expires` + 真实轮询演示 M1 |

## 代码审查问题修复

| 编号 | 问题 | 处理 |
|---|---|---|
| H1 | 任务输入寄生在 `games.description` / `cover_key` | `GenerationTask` 新增 `prompt`、`input_asset_key`；迁移 `0002_task_inputs`；游戏行只做占位，packer 之后才写入生成元信息；`docs/spec.md` 数据模型同步 |
| H2 | `create_app` 覆盖模块级全局，测试互相污染 | 新增 `app/deps.py`，settings / session_factory / storage 移到 `app.state`；四个路由统一从依赖读取；`database.py` 只保留 engine 与 factory 构造函数 |
| H3 | 缺 draft 预览接口 | `TaskOut` 增加 `draft_version_id`、`preview_manifest_url`；新增 `GET /api/games/:id/versions/:version_id`（登录 + 所有者） |
| M1 | running 无租约回收 | `claim_next_task` 同时认领 `pending` 与租约过期的 `running`，认领时显式刷新 `updated_at` |
| M2 | 循环未捕获异常 | `process_task` 外层兜底并尽力写 failed，`main` 对认领与执行分别 try/except |
| M3 | 素材检查不完整 | 校验器新增「代码必须引用声明的素材路径」检查 |
| M4 | debug=True 掩盖 Cookie 属性 | `test_auth` 改回 `debug=False` + `base_url=https://testserver`，并断言 Set-Cookie 含 HttpOnly、SameSite=lax、Secure |
| M5 | packer 失败分支不写步骤 | 打包拆为 `pack` + `_pack_bundle`，成功/失败分支各写且仅写一行 packer 步骤 |
| M6 | 缺三条测试 | 补打包失败、超长截断、恰好 5 MB 三条用例 |
| L1–L5 | 签名、postMessage 正则、OpenAI 超时与重试、依赖清单、import 排序 | 均按建议落实；`openai==3.65.0`、`python-multipart==0.0.34` 同时写入 `requirements.lock` 与 `pyproject.toml` |

## 自动化与静态检查

| 实际命令 | 结果 |
|---|---|
| `docker compose exec -T api python -m pytest -q` | **56 passed, 12 warnings，118.38 秒**；真实 PostgreSQL 与 MinIO，模型层用 `MockLLMClient` |
| `docker compose exec -T api python -m pytest -q tests/test_tasks.py tests/test_auth.py` | **31 passed**（修复前为 7 failed，`UndefinedTable: relation "users" does not exist`） |
| `docker compose exec -T api ruff check app/deps.py app/worker.py app/llm app/routers/tasks.py app/main.py tests/test_tasks.py` | `All checks passed!` |
| `docker compose exec -T api ruff check .` | `Found 36 errors`，全部位于本 ticket 未改动的既有文件（auth.py 12、test_games_api.py 8、test_auth.py 7、publish.py 4、test_publish.py 3、games.py 2 处既有长行） |
| `docker compose exec -T api mypy` | `Found 2 errors in 1 file (checked 18 source files)`，均为既有的 `app/seed.py` 赋值类型告警 |
| `docker compose exec -T api alembic check` | `No new upgrade operations detected.` |
| `docker compose exec -T api alembic current` | `0002_task_inputs (head)` |

告警仍为 Starlette TestClient 引用 anyio 废弃别名，与测试结果无关。

## 真实 Worker 轮询演示

停掉默认 worker，用同一镜像以 `LLM_MOCK=1` 启动临时容器，经 HTTP 提交任务并轮询：

- 提交：`POST /api/tasks` → 201，`task_id=7943d3c7…`；运行前 `task.prompt='用我的猫图做主角，30 秒内接到 3 条鱼就赢'`、`task.input_asset_key='assets/60d2139c….png'`，`game.title='生成中'`、`game.description=''`、`game.cover_key=None`。
- 进度：`pending → running(planner) → running(packer) → succeeded`；步骤 `planner、implementer、validator、packer`。
- 成功后：`draft_version_id=e59d0dbd…`，`preview_manifest_url=http://localhost:9000/arcade-games/games/2afc2449…/e59d0dbd…/manifest.json`；`GET /api/games/{game_id}/versions/{version_id}` → 200 draft。
- 对象清单：`assets/player.png`(73B)、`index.html`(726B)、`manifest.json`(200B) 均在 `games/2afc2449…/e59d0dbd…/` 下；游戏行此时才变为 `猫接鱼` 并写入封面 key。
- M1：另一任务被手工置为 `running` 且 `updated_at` 回拨 6 分钟，worker 在下一轮认领（日志 `task=a47db2de… claimed`）并推进到 succeeded。
- worker 日志：两次 `claimed` → 两次 `finished status=succeeded`。

演示数据（用户、任务、游戏、版本、素材）随后删除，默认 worker 恢复运行。

## 环境记录与遗留

- 模型边界：演示与自动化测试均使用 `MockLLMClient`（固定规格 JSON + 固定合法 HTML），未调用真实供应商；真实接入为 `OpenAIClient`，model 由 `LLM_MODEL` 配置，`timeout=60`、`max_retries=0`，重试交给状态机。
- 本轮修正了两次自身操作失误并已复核：
  1. 通过 `docker compose exec` 执行的 `ruff --fix` 只改了容器内副本，已把 3 处 import 排序改动同步回宿主机并重新构建验证。
  2. 清理演示数据时按前缀误删了种子游戏 `games/game-a`、`games/game-b` 的对象；重启 api 触发幂等 seed 重新上传，已确认 `manifest.json` 与封面均返回 200，首页列表仍为两款已发布游戏。
- 清理后数据库中仅保留两款种子游戏（均 published），生成任务为 0，无孤立对象。
- `test_auth.py` 仍在主库注册 `test_*@example.com` 用户，属于该文件既有行为，本轮未改动；如需彻底隔离可另开票据改为 schema 隔离。
- S3 故事中「接到第 2 条继续、第 3 条获胜」等玩法判定需要浏览器实测，属 ticket 06 预览与人工验收范围；本 ticket 只保证产物、状态与隐私边界。
