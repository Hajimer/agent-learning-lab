建议将这个项目设计成一个渐进式 Agent 实验教程。

每一个实验保留独立的、可运行的代码，避免后续实验覆盖之前的学习成果。

```text
phase-1-agent-fundamentals/
├── .env
├── .env.example
├── .gitignore
├── requirements.txt
├── README.md
├── LEARNING_PROGRESS.md
│
├── lab01_single_tool_call.py
├── lab02_agent_loop.py
├── lab03_tool_failure.py
├── lab04_observation_design.py
├── lab05_runtime_control.py
├── lab06_tool_selection.py
├── lab07_context_engineering.py
└── lab08_guardrails.py
```

后续随着实验复杂度提高，再根据实际需要引入公共模块。

| 实验 | 逐步引入的代码结构 |
|---|---|
| Lab 01 | 顺序执行、直接调用 API |
| Lab 02 | while 循环、工具映射表 |
| Lab 03 | 异常捕获、错误反馈 |
| Lab 04 | 结构化 Observation |
| Lab 05 | 终止条件、执行状态、Trace |
| Lab 06 | 工具注册与管理 |
| Lab 07 | 上下文管理 |
| Lab 08 | 执行约束与权限控制 |

允许不同实验之间存在适量的重复代码。

对于教学项目而言，重复代码有时具有很高的学习价值。可以直接对比 Lab 01 和 Lab 02，清晰地看到一个普通的 Tool Calling 程序是如何演变为 Agent Loop 的。

重新考虑了之前规划的八个 Lab，认为应该让它们之间具有更加明确的演进关系。
![演进关系.png](%E6%BC%94%E8%BF%9B%E5%85%B3%E7%B3%BB.png)
每个 Lab 都应该解决前一个 Lab 暴露出来的一个真实问题。

例如，当在 Lab 01 中手动组织了两次模型请求之后，自然会产生一个疑问：
如果模型第二次仍然要求调用工具，难道还要再写一次 client.chat.completions.create() 吗？如果事先不知道它需要调用多少次工具呢？

此时引入 while 循环，就能真正理解 Agent Loop 的设计动机。

等到某次工具持续失败，模型又不停地重复调用时，自然会意识到为什么需要最大轮数、Timeout 和其他终止机制。

这也符合当年通过吃透一个 Vue + Node.js 博客项目学习前端的经历。

先理解最小的完整系统，再通过解决实际出现的问题，逐步理解系统为什么会变得复杂。 这应该成为接下来学习 Agent 的主要方式。