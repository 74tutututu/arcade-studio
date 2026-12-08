# 05: 发布端点与版本切换

**What to build:** `POST /api/games/:id/publish` 把该游戏最新 draft game_version 切为 published，同时确保同一游戏不出现两张首页卡片；对象存储写入失败时不切换已发布版本，旧版本保持可访问；`GET /api/games` 只返回有 published 版本的游戏。API 集成测试覆盖发布成功、重复发布和写入失败三条路径。

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] `POST /api/games/:id/publish`：需登录且必须是游戏所有者，把最新 draft 切为 published，返回版本信息
- [ ] 同一游戏重复发布两次后 `GET /api/games` 只返回一条该游戏记录
- [ ] 发布切换在数据库事务内完成：先确认 MinIO 中 manifest 和 entry 文件存在，再更新 status；若文件检查失败则事务回滚，已发布版本不受影响
- [ ] 其他用户尝试发布不属于自己的游戏返回 403
- [ ] API 集成测试：发布成功后 `GET /api/games` 返回该游戏；重复发布卡片数不变；模拟文件检查失败时旧 published 版本不变
