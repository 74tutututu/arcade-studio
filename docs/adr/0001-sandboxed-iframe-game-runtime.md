# ADR-0001：游戏包以自包含 index.html 运行在沙箱 iframe 中

日期：2026-12-08 · 状态：已接受

## 背景

Play 页面需要动态加载对象存储中的远端游戏文件并在浏览器运行。候选形式：完整 `index.html` + iframe、ES Module 动态导入、srcdoc 注入。

## 决策

每个游戏版本是自包含的 `index.html`（含内联或同目录 JS/CSS），Play 用 `<iframe sandbox="allow-scripts" src="对象存储地址">` 加载。对象存储开启 CORS。游戏结束通过 `window.parent.postMessage({ type: 'GAME_OVER', score })` 上报，此约定写入运行时契约。

## 后果

- 浏览器 Network 面板可直接证明文件来自远端地址，满足题面验收。
- iframe 沙箱隔离了生成代码对宿主页面的访问；游戏无外部网络权限由 sandbox 属性与运行时契约共同保证。
- 跨域 iframe 通信只能走 postMessage，宿主需校验消息来源。
- 放弃了 ES Module 方案与宿主共享样式的能力；每个游戏包体积略大（需自带样式）。
