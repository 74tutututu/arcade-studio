# ADR-0002：Create 编排用自研 Python 状态机，不引入 Agent 框架

日期：2026-12-08 · 状态：已接受

## 背景

Create 流程需要多 Agent 步骤（策划、实现、校验、修复、打包）。候选：LangGraph 图编排、Celery 任务链、自研状态机。

## 决策

在 worker 进程内自研顺序状态机：planner → implementer → validator → repair（上限 2 次）→ packer。步骤名与状态存于 `generation_tasks.current_step`，每次执行的输入输出摘要存 `agent_steps` 表。manifest 由后端确定性代码生成，不交给模型。

## 后果

- 每一步在数据库中可按任务编号检索，面试现场可直接查证，无框架黑盒。
- 失去框架的图路由、并行、检查点恢复等能力；如未来需要并行 Agent 或人审插入点，需自行扩展或届时再引入框架。
- 修复上限 2 次：再次修复大概率重复失败，日志价值高于多一次尝试。
- 模型调用统一走 `LLMClient` 接口，具体 model ID 由环境变量配置，更换供应商不改状态机。
