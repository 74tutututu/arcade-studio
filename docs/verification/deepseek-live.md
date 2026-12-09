# DeepSeek 真实生成验证 · 2026-12-08

本地 Create 接口使用临时账号上传猫图，要求生成方向键移动、20 秒内收集 3 颗星的小游戏。worker 使用 DeepSeek 官方 Chat Completions，模型为 `deepseek-flash`，Mock 关闭。

| 检查 | 实测结果 |
|---|---|
| 凭据对照 | 对同一官方 `GET /models`，工作区根目录旧凭据返回 401，仓库本地新凭据返回 200。后者可列出 `deepseek-flash`、`deepseek-v4-pro`。用新凭据请求 `deepseek-chat` 的短对话也返回 200，响应模型为 `deepseek-flash`。 |
| 真实任务 | `bbd3516f-3160-4e45-8156-9782e3a56780`。提交后约 63 秒观察到 succeeded。planner、implementer 的模型记录均为 `deepseek-flash`，随后完成 validator、packer。 |
| 草稿版本 | `ba32d535-bedc-4b69-8655-093bc4e8bf83`，状态为 draft。 |
| 对象存储 | 通过 HTTP 读取清单、入口 HTML 和 PNG，三者均为 200。清单指向 `index.html` 与 `assets/player.png`，PNG 与上传内容逐字节相同。 |
| HTML | 14,240 字节，含 GAME_OVER；SHA-256 为 `c136dae62ba1cc6a2a0b162f97b482579687425a1724d409130ac8e77b50c0c6`。 |

此次验证覆盖生成、静态校验及包文件读取。浏览器操作与胜负行为另行验收。测试结束后已清理临时账号、任务、草稿和对象；保留 ticket 07 演示数据。
