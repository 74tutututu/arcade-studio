# 01: 基础设施与数据库 Schema

**What to build:** `docker compose up --build` 能跑通五个服务（web、api、worker、db、minio）。PostgreSQL 完成所有表的 migration（users、sessions、assets、games、game_versions、generation_tasks、agent_steps）。MinIO 初始化 bucket 并开启 CORS。`GET /api/health` 返回 200。`.env.example` 列出所有必需变量及用途，示例值均为占位符。

**Blocked by:** None（可立即开始）

**Status:** done（已实现并验收；按用户要求未提交）

- [x] `docker compose up --build` 一条命令后五个服务全部健康
- [x] PostgreSQL 中所有七张表存在，字段与 `docs/spec.md` 数据模型一致
- [x] MinIO bucket 存在，CORS 配置允许前端域名读取对象
- [x] `GET /api/health` 返回 `{"status": "ok"}`
- [x] `.env.example` 包含：数据库连接串、MinIO endpoint/key/secret、LLM_MODEL、LLM_API_KEY、SESSION_SECRET，均为占位符
- [x] `README.md` 更新启动命令与依赖说明

**Verification:** [实际运行、测试与独立审查记录](../../../docs/verification/ticket-01.md)。S1–S4 完整业务故事由后续 ticket 实现。
