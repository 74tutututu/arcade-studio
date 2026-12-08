# 06: Create 前端（Create 页 + 任务进度页）

**What to build:** `/create` 页面包含自然语言输入框和 PNG 上传控件，提交后跳转 `/tasks/:id`。`/tasks/:id` 页面每 2 秒轮询任务状态，展示 pending/running/succeeded/failed 状态变化和各 Agent 步骤摘要列表；succeeded 时显示"预览"按钮（复用 Play 的 iframe 加载器）和"发布"按钮；failed 时显示错误原因。发布成功后首页立即可见新卡片。

**Blocked by:** 03, 05

**Status:** ready-for-agent

- [ ] `/create` 页面：自然语言文本输入框（必填）、PNG 文件选择控件（≤5 MB，客户端校验）、提交按钮；未登录时已由路由守卫跳转登录
- [ ] 提交后以 `multipart/form-data` 调用 `POST /api/tasks`，成功后跳转 `/tasks/:id`
- [ ] `/tasks/:id` 页面：每 2 秒轮询 `GET /api/tasks/:id`，任务终态（succeeded/failed）后停止轮询
- [ ] 页面展示当前 status 和 current_step；agent_steps 列表按时间顺序展示 step_name 和 output_summary
- [ ] succeeded 时在任务页内自动加载预览（sandboxed iframe），无需再点按钮；先看步骤流再往下看预览
- [ ] succeeded 时展示"发布"按钮，点击调用 `POST /api/games/:id/publish`，成功后提示"已发布，可在首页查看"，并显示本次发布的版本编号
- [ ] 发布后刷新任务页仍显示同一版本的预览与"已发布"禁用态（`GET /api/tasks/:id` 的 `version_status` 区分 draft/published）
- [ ] failed 时展示 error_summary 和"返回修改创意"链接
- [ ] 预览加载的游戏文件来自 MinIO（Network 面板可验证），与 Play 页面复用同一加载逻辑
