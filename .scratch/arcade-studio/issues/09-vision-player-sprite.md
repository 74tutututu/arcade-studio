# 09 · 生成游戏时将上传的 PNG 画成玩家主角

**交付**　创作者上传一张猫图并要求用它当主角时，生成任务让视觉模型读取原图，并在游戏预览的画布上显示这张图作为玩家角色。

**依赖**　S3 的单图生成链路已可用，MiniMax M4 已通过单图实测。

**状态**　done · [验收记录](../../../docs/verification/ticket-09.md)

- [x] 视觉开关默认关闭。开启后，worker 从 MinIO 读取原 PNG，通过 Chat Completions 的 `image_url` 传送 `data:image/png;base64,…`。实现和修复都收到相同原图，关闭开关时保持文本请求。
- [x] 当玩法指定上传图为玩家主角时，实现系统提示包含以下指令：`You MUST load and display the player image from 'assets/player.png' in the game canvas, as the main character sprite`。
- [x] 实现与修复提示明确传入策划输出的 `asset_usage` 原文，并指明运行时加载打包后的相对路径。
- [x] 通过现有生成任务测试边界观察模型请求，覆盖上述提示与图像输入。用当前 MiniMax M4 配置提交一条真实猫接鱼任务，验证游戏包中的 PNG 与上传内容一致，并在预览画布上确认猫是玩家主角。
