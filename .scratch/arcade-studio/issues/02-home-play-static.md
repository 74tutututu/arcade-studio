# 02: Home 页与 Play 页（手写游戏包）

**What to build:** 两款手写小游戏（方块接球、点击消色）打包为合规游戏包（含 `manifest.json`、`index.html`、`assets/`），上传 MinIO，seed.py 写入两条 `published` 状态的游戏记录。访客打开 Home 能看到两张游戏卡片（封面、标题、作者、简介、标签、发布时间），点击进入 Play 后用 sandboxed iframe 动态加载游戏文件。Play 有加载中、成功、失败（含错误原因与返回首页入口）和游戏结束（含分数、重玩、返回首页）四个状态。浏览器 Network 面板可见来自 MinIO HTTP 地址的 manifest 和游戏文件请求。

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] 游戏 A（方块接球）：键盘左右控制方块，接到 10 个球获胜，时间到失败；游戏结束时发 `postMessage({ type: 'GAME_OVER', score })`
- [ ] 游戏 B（点击消色）：鼠标点击消除同色格，消完一屏获胜；游戏结束时发 `postMessage({ type: 'GAME_OVER', score })`
- [ ] 两款游戏包均有合规 `manifest.json`（含 protocol_version、entry、title、hint、assets、postMessage 字段）
- [ ] 游戏包上传 MinIO，seed.py 写入 games + game_versions（status=published）记录，幂等执行
- [ ] `GET /api/games` 返回两条已发布游戏，草稿不出现
- [ ] Home 页（`/`）展示卡片列表，数据来自后端 API，非硬编码
- [ ] Play 页（`/play/:id`）用 `<iframe sandbox="allow-scripts">` 加载 MinIO 上的 `index.html`
- [ ] Play 展示加载中状态；配置失效 manifest 地址时展示错误提示而非白屏
- [ ] Play 接收 `GAME_OVER` postMessage 后展示结果浮层（分数、重玩、返回首页）
- [ ] Network 面板可见 manifest 和游戏文件来自 MinIO HTTP 地址（非本地路径）
