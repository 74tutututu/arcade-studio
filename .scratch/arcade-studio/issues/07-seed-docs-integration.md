# 07: 种子数据、系统设计文档与最终集成验收

**What to build:** 游戏 C（猫接鱼）通过真实 Create 流程生成并发布，保留任务编号和版本记录；seed.py 整合三款游戏幂等执行，从干净环境 `docker compose up --build` 后即有三款可玩游戏；`docs/system-design.md` 完成（架构图、OAuth 设计、可观测性、已知问题）；README 提交清单全部可打勾；演示视频素材就绪。

**Blocked by:** 02, 06

**Status:** ready-for-agent

- [ ] 通过 Create 流程生成并发布猫接鱼游戏（上传猫 PNG，创意："猫为主角，30 秒内接到 3 条鱼获胜"），保留任务编号、agent_steps 记录和 MinIO 产物路径
- [ ] seed.py 包含三款游戏（A、B、C）的数据初始化，幂等（已存在则跳过），`docker compose up --build` 后自动执行
- [ ] 从干净检出和空数据卷启动后，Home 展示至少 3 款已发布游戏，其中游戏 C 可追溯到 Create 任务记录
- [ ] `docs/system-design.md` 包含：总体架构图（前端、API、Worker、DB、MinIO 关系）、核心接口列表、数据模型 ER 图或表格、Agent 状态机流程图、远端产物协议说明、安全隔离方案（iframe sandbox、素材限制、密钥保护）、失败恢复说明、可观测性说明（如何用任务编号追溯全链路）、Google/GitHub OAuth 完整接入设计、已知问题与局部 Mock 边界
- [ ] `.env.example` 完整，无真实密钥
- [ ] README 提交清单各项均可打勾（仓库链接、Demo 启动方式、3 款示例游戏、环境变量、系统设计文档、技术栈说明、测试证据、完成度说明、AI 协作记录）
- [ ] 演示视频覆盖：登录、Create（输入创意 + 上传图片）、生成进度、预览、发布、Home 展示新卡片、Play 动态加载、数据库数据查看、前后端服务日志，全片不超过 5 分钟
