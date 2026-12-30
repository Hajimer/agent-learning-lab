# Phase 2 · Go + Eino

[总路线图](../README.md) · [阶段指南](tutorial/PHASE2_GUIDE.md) · [实验进度](tutorial/PROGRESS.md) · [学习笔记](notes/)

从仓库根目录执行 `cd phase-2-agent-engineering` 后运行 Go 命令。使用 Go 1.24 或兼容版本，Eino v0.9.24。

| 实验 | 内容 | 模型连接 |
| --- | --- | --- |
| [Lab 01](lab01/main.go) | ToolsNode 与消息历史 | 本地实验 |
| [Lab 02](lab02/main.go) | ChatModel 与工具调用 | 真实模型 |
| [Lab 03](lab03/main.go) | 手写 Agent Loop | 真实模型 |
| [Lab 04](lab04/main.go) | Eino ReAct Agent 与[模型观测](lab04/observe.go) | 真实模型 |
| [Lab 05](lab05/main.go) | [Graph 编排与产物校验](lab05/graph.go) | 真实模型 |
| [Lab 06](lab06/main.go) | State、Context 与[请求观测](lab06/observe.go) | 真实模型 |
| [Lab 07](lab07/README.md) | [基线](lab07/main.go)与[盲故障诊断](lab07/round2/main.go) | 真实模型 |
| [Lab 08](lab08/main.go) | [工具重试与执行预算](lab08/policy.go) | 真实模型 |
| [Lab 09](lab09/README.md) | [基线](lab09/baseline/policy.go)与[校验重查](lab09/variant/policy.go) · 阶段验收通过 | 真实模型 |

Lab 02～09 从环境变量或本目录的 `.env` 读取模型配置，字段见 [.env.example](.env.example)。保留已有配置。真实请求可能产生费用，在独立预测后运行。

## Lab 01 · 工具节点执行后，下一轮能看到什么？
从 Phase 1 已掌握的工具循环出发。本次只观察工具节点与消息历史的边界。固定 Assistant 消息，真实调用 Eino 和本地只读字典。没有模型请求、密钥或模型费用。首次下载依赖需要联网。
1. 阅读 lab01/main.go，从 msg 的构造读到最后。先忽略初始化、错误处理和 Go 语法。executions 统计进入 lookup 函数的次数。
2. 先预测。默认运行时，node.Invoke 前、返回后、最后一次 append 后的 history 长度各是多少？如果在第二个位置把 history 发给模型，它能看到工具结果吗？
3. 记录回答，再在本目录运行 go run ./lab01 。对照实际输出，用代码行解释每次变化。
4. 第二轮先读 twice 分支，预测同名同参、不同 ID 时的执行次数及结果归属。然后运行 go run ./lab01 -twice 。只对本次观察作结论。
5. 局部审查。假设删掉最后追加结果的一行，下一轮输入缺失什么证据？哪些行为要接入真实模型才能确认？
若丢失会话，将 AGENTS.md 和本文件交给本地 Codex。参考 https://pkg.go.dev/github.com/cloudwego/eino@v0.9.24/compose#ToolsNode.Invoke
