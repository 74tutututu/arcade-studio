# 04: 生成任务 API 与 Worker 状态机

**What to build:** `POST /api/tasks`（multipart，接收创意文本 + PNG 素材）创建 generation_task 并存 asset 记录；`GET /api/tasks/:id` 返回任务状态与所有 agent_steps；Worker 状态机完整实现 planner → implementer → validator → repair（上限 2 次）→ packer 五步，packer 把游戏包上传 MinIO 并写 game_versions（status=draft）；`LLMClient` 接口支持真实 OpenAI 调用与 mock 注入两种实现；API 集成测试覆盖成功路径和校验失败路径。

**Blocked by:** 01, 03

**Status:** ready-for-agent

- [ ] `POST /api/tasks`：需登录，接受 `multipart/form-data`（prompt 文本 + PNG 文件），PNG 类型校验（非 PNG 或超 5 MB 返回 400），写入 generation_tasks（status=pending）和 assets 行，返回 task id
- [ ] `GET /api/tasks/:id`：需登录，返回任务字段（status、current_step、error_summary）和 agent_steps 列表（step_name、input_summary、output_summary）
- [ ] Worker 轮询 pending 任务并推进状态机，每步执行后写 agent_steps 行并更新 current_step
- [ ] planner 步骤：LLM 产出玩法规格 JSON
- [ ] implementer 步骤：LLM 基于规格 + 素材描述产出完整游戏代码（HTML + JS）
- [ ] validator 步骤：确定性代码检查 entry 文件存在、assets 齐全、HTML 可解析、postMessage 契约出现
- [ ] repair 步骤：校验失败时把错误信息喂回 implementer 重新生成，最多 2 次；耗尽后 task status=failed
- [ ] packer 步骤：组装 manifest.json + index.html + assets/，全部上传 MinIO 成功后写 game_versions（status=draft），task status=succeeded
- [ ] `LLMClient` 接口：`generate(prompt) → str`，`OpenAIClient` 读取 `LLM_MODEL` 和 `LLM_API_KEY` 环境变量，`MockLLMClient` 返回固定合法游戏代码
- [ ] API 集成测试（使用 MockLLMClient）：成功路径从 pending 推进到 succeeded，MinIO 中存在 manifest 和 entry 文件，game_versions 写入 draft 记录
- [ ] API 集成测试：校验失败 2 次后 task status=failed，无 draft version 产生
- [ ] 未登录访问 `POST /api/tasks` 返回 401
