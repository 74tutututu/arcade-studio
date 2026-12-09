# Ticket 12 · Create 支持单张 PNG、JPEG 和静态 WebP

2026-12-09，按[故事 S3](../story-acceptance.md#s3--创作者生成并预览)和[代码验收规范](../CODING_STANDARDS.md)验证 [GitHub #5](https://github.com/74tutututu/arcade-studio/issues/5)。代码审查基线是 `7d5b2a4`。验收使用独立的 Docker Compose 数据卷和开启视觉的 MiniMax-M4。

## 正常场景

已登录创作者在 Create 分别上传三种格式的猫图，要求保留素材的方向、边缘和透明度并绘制到画布。三个任务均完成生成，草稿自动加载。每个草稿点击一次「接住星星」，父页面均收到来自游戏 iframe 的 `GAME_OVER`，其中 `score=1`、`won=true`。

| 素材 | 任务 / 草稿版本 | 游戏包核对 |
| --- | --- | --- |
| PNG | `8822d9d8-ac9c-463c-acb0-2e53627eab0b` / `0d85148e-4b46-43a4-936b-c12d6442a4d8` | 打包 PNG 与上传原件逐字节一致。 |
| EXIF Orientation 6 的 JPEG | `7afba089-37b7-4d15-be56-8d004acfc425` / `09c050ef-0087-4822-8e2b-2d6860c64358` | 横向预览为 256×192，像素与按 EXIF 转正的 192×256 原图一致。 |
| 带透明区域的静态 WebP | `175cef53-a444-484d-8e75-d7179a84001e` / `9033e084-43ec-4bd7-9c03-71137cfe378f` | Alpha 通道逐像素一致。画布底色可从透明区域看到。策划首次输出未通过 JSON 校验，重试后生成成功。 |

三个任务关联的私有 MinIO 原件与上传文件 SHA-256 一致。对象 MIME 分别为 `image/png`、`image/jpeg` 和 `image/webp`，匿名读取均返回 403。三个清单和 HTML 均引用 `assets/player.png`。历史 `game-c` 单图游戏包在新版 Play 页加载，素材请求返回 200，画面显示原有猫图和倒计时。

![PNG 素材的真实生成预览](ticket-12-png-preview.png)
![JPEG 素材按 EXIF 转正后显示在画布中](ticket-12-jpeg-preview.png)
![静态 WebP 的透明区域显示画布底色](ticket-12-webp-preview.png)
![接住星星后平台显示本局得分 1](ticket-12-game-over.png)

## 边界和回归

- 从 Create 提交损坏的 `corrupt.jpg`，页面提示文件名和允许的格式。换成合法文件后可提交。
- 通过实际 Nginx 入口上传恰好 5 MiB 的 JPEG，返回 201。多 1 字节时返回 400。两次请求合计只新增一条任务和一个原件对象。
- 后端集成测试验证损坏文件、伪装后缀、动态 WebP 等非法上传返回 400，且任务、素材对象均无新增。尺寸限制为单图 1600 万像素，APNG 按画布面积累加各帧，最多 6400 万像素。测试覆盖有效 APNG 和第二帧损坏的样例。
- 自动化覆盖已有单图视觉、模型侧缩图、原色保留、裁边、16 位 PNG 回退和显式改色。模型侧缩图长边最多 768 px，打包仍使用完整尺寸。裁边和改色的真实模型样例见 [Ticket 10](ticket-10.md) 和 [Ticket 11](ticket-11.md)。
- 后端 pytest 全量通过 87 项，最后一轮 APNG 和大图定向回归通过 5 项。Ruff 检查、格式检查及 mypy 通过。前端 Vitest 通过 10 项，TypeScript 检查和生产构建通过。Spec 和 Standards 双轴审查通过，`git diff --check` 通过。

![损坏 JPEG 的上传提示](ticket-12-invalid-jpeg.png)

第一次真实试跑的三项策划请求均在重试后仍返回 HTTP 502。网关恢复后，从 Create 重新上传并完成了上表中的三次真实生成和试玩。
