# 03: 认证（注册 / 登录 / 退出）

**What to build:** 邮箱 + 密码注册登录全链路：后端 API（`/api/auth/register`、`/login`、`/logout`、`/me`），session 表 + HttpOnly Cookie，前端 `/login` 和 `/register` 页面，`/create` 未登录时跳转 `/login`。Google / GitHub OAuth stub 路由（返回 501）就位，代码注释说明真实接入步骤。API 集成测试覆盖核心认证路径。

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] `POST /api/auth/register`：新邮箱注册成功，重复邮箱返回 409 含明确提示
- [ ] `POST /api/auth/login`：凭据正确时设置 HttpOnly Cookie 并返回用户信息；密码错误返回 401
- [ ] `POST /api/auth/logout`：删除 session 行，Cookie 失效
- [ ] `GET /api/auth/me`：已登录返回用户信息，未登录返回 401
- [ ] 前端 `/login` 和 `/register` 页面：失败时内联错误提示，成功后跳首页
- [ ] `/create` 路由守卫：未登录时跳转 `/login`
- [ ] 刷新页面后登录态仍可识别（session 表中有效行存在）
- [ ] OAuth stub：`GET /api/auth/google`、`/api/auth/google/callback`、`/api/auth/github`、`/api/auth/github/callback` 均返回 501，注释包含接入步骤说明
- [ ] API 集成测试：未登录访问受保护端点返回 401；退出后重访返回 401
