# Agent Learning Lab

从手写 Python Agent 循环出发，逐步学习 Go + Eino 框架、Agent 评测与可靠性，最终开展独立研究。

**当前进度 · Phase 2**　Lab 01～03 已完成。下一步是 Lab 04，沿用构建产物查询场景，对照手写的 [runLoop](phase-2-agent-engineering/lab03/main.go) 和 Eino ReAct Agent，追踪框架如何管理消息、工具调用和终止条件。

[Phase 2 学习指南](phase-2-agent-engineering/tutorial/PHASE2_GUIDE.md) · [实验与验收记录](phase-2-agent-engineering/tutorial/PROGRESS.md) · [学习笔记](phase-2-agent-engineering/notes/)

## 学习路线

| 阶段 | 核心问题 | 进度与资料 |
| --- | --- | --- |
| Phase 1 · Agent Fundamentals | 工具调用、循环和执行保护如何工作？ | Lab 01～08 已验收 · [Python 实验](phase-1-agent-fundamentals/) · [学习记录](phase-1-agent-fundamentals/LEARNING_PROGRESS.md) |
| Phase 1.5 · Knowledge Transfer | 能否把运行机制用于新的技术设计？ | 已在设计评审后结束 · [设计归档](phase-1.5-knowledge-transfer/DESIGN.md) |
| Phase 2 · Agent Engineering | 如何理解、观测与控制框架化 Agent？ | 进行中 · [Go + Eino 实验](phase-2-agent-engineering/README.md) |
| Phase 3 · Agent Evaluation | 如何建立可重复的评测实验？ | 规划中 |
| Phase 4 · Agent Reliability | 如何研究失败机制与恢复策略？ | 规划中 |
| Phase 5 · Independent Research | 如何独立开展研究并发表论文？ | 规划中 |

![Agent 学习路线图](roadmap/agent-learning-roadmap.png)

## 目录与使用方式

总规划放在 [roadmap/](roadmap/)。每个阶段独立管理代码、依赖、教程和实验记录。阶段目录按 `phase-编号-英文主题` 命名，与路线图一致。后续阶段开始时再创建 `phase-3-agent-evaluation/`、`phase-4-agent-reliability/` 和 `phase-5-independent-research/`。

- **Python**　从仓库根目录进入 `phase-1-agent-fundamentals/`，参阅 [阶段指南](phase-1-agent-fundamentals/tutorial/guide.md) 和 [依赖清单](phase-1-agent-fundamentals/requirements.txt)。
- **知识迁移**　[Phase 1.5 归档](phase-1.5-knowledge-transfer/) 保留需求分析与技术设计评审材料。
- **Go + Eino**　从仓库根目录进入 `phase-2-agent-engineering/`，这里是 Go 模块根目录。参阅 [实验说明](phase-2-agent-engineering/README.md) 和 [教学约定](phase-2-agent-engineering/AGENTS.md)。
- **本地配置**　各阶段使用各自的 `.env`，配置字段见阶段目录下的 `.env.example`。不要提交密钥。
