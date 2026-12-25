# 07 · Lab 04 实践笔记：Eino ReAct Agent、职责迁移与控制权边界

> 对应实验代码：[lab04/main.go](../lab04/main.go) ｜ [lab04/observe.go](../lab04/observe.go) ｜ 验收记录：[PROGRESS.md](../tutorial/PROGRESS.md)
> 本次实验保持与 Lab 03 相同的模型、问题、工具和随机 ID，只将手写的 `runLoop` 替换为 `react.NewAgent`，核心追问：**不再手写循环后，原本由 Runtime 承担的职责去了哪里？**

---

## 一、核心代码对照：手写 Runtime → 框架 Runtime

Lab 04 主程序仅需几十行配置即可完成原本手写循环的全部工作，同时新增了无状态的 `observedModel` 包装器，用于在不介入消息历史的前提下观测框架对底层模型的真实调用：

```go
agent, err := react.NewAgent(ctx, &react.AgentConfig{
    ToolCallingModel: observedModel{chat},
    ToolsConfig:      compose.ToolsNodeConfig{Tools: tools},
    MaxStep:          maxSteps, // 10
})

answer, err := agent.Generate(ctx, []*schema.Message{
    schema.UserMessage(question),
})
```

```mermaid
flowchart TB
    subgraph A["Lab 03 · 手写 Runtime"]
        A1["应用程序"] --> A2["手写 runLoop"]
        A2 --> A3["ChatModel.Generate"]
        A3 --> A4{"存在 ToolCalls？"}
        A4 -->|是| A5["ToolsNode.Invoke 并 append 历史"]
        A5 --> A3
        A4 -->|否| A6["返回结果"]
    end

    subgraph B["Lab 04 · 框架 Runtime"]
        B1["应用程序"] --> B2["agent.Generate（调用 1 次）"]
        B2 --> B3["框架接管：消息管理 / 调度 / 分支 / 预算"]
        B3 --> B4["返回最终结果"]
    end
```

### 职责迁移对照（概念纠偏：配置对象 ≠ 执行主体）

> **概念纠偏**：`compose.ToolsNodeConfig` 只是**配置数据**（描述如何构建组件），不是执行主体；真正读取配置、绑定工具并驱动循环的是框架的初始化与运行时逻辑。

| Lab 03 手写操作 | Lab 04 实际责任主体（Eino v0.9.24） |
| --- | --- |
| `Info()` 获取工具描述 | `react.NewAgent` 初始化逻辑读取工具描述 |
| `chat.WithTools()` 绑定工具 | Agent 初始化逻辑调用模型的工具绑定接口 |
| `compose.NewToolNode()` 创建工具节点 | Agent 初始化逻辑根据 `ToolsConfig` 创建 `ToolsNode` |
| `bound.Generate()` 调用模型 | 框架 Runtime 调度 `ChatModel` 执行 |
| 判断 `len(msg.ToolCalls) == 0` | 框架分支逻辑 |
| `node.Invoke()` 执行工具 | `ToolsNode` 执行工具请求 |
| 追加 Assistant / Tool Message | 框架的消息状态管理逻辑 |
| `for` 循环与 `maxModelCalls` 终止 | 框架 Runtime 循环与执行预算机制（`MaxStep`） |

**可迁移结论**：框架封装改变了职责的实现位置，原有运行职责一个都没有消失。面对任何新 Agent 框架，都可以沿着上述职责表快速定位对应组件，而无需从头学习底层机制。

---

## 二、真实运行证据与两层 `Generate` 的抽象边界

运行命令：`go run -mod=readonly ./lab04`
固定输入：`帮我查询项目 demo-app 最近一次构建生成的产物名称。`

### 1. 实测运行轨迹

- 工具注册阶段：`WithTools` 注册了 `get_latest_build` 和 `get_build_artifact`。
- 模型输入长度依次为：`1 → 3 → 5`。
- 第 3 次模型输入的角色顺序：`user → assistant → tool → assistant → tool`。

| 模型调用 | 模型输出 | 工具执行与后续 Observation |
| ---: | --- | --- |
| 1 | `get_latest_build`，参数 `{"project_name": "demo-app"}`，调用 ID `…7q9b` | `get_latest_build` 执行 1 次；下一次输入的 Tool 消息带相同 ID，内容 `build_id=DSS76BMT42OMIHBNTEGDVG3552` |
| 2 | `get_build_artifact`，参数 `{"build_id": "DSS76BMT42OMIHBNTEGDVG3552"}`，调用 ID `…n514` | `get_build_artifact` 执行 1 次；下一次输入的 Tool 消息带相同 ID，内容 `artifact_name=demo-app-linux-arm64.tar.gz` |
| 3 | 无 `ToolCalls`，直接回答 `demo-app-linux-arm64.tar.gz` | `agent.Generate` 返回相同内容，程序正常退出 |

### 2. 核心纠偏：`agent.Generate()` vs `model.Generate()`

本次预测中曾将应用层 `agent.Generate()` 误判为调用 3 次；实际上两个同名方法处于完全不同的抽象层级：

```mermaid
sequenceDiagram
    participant App as 应用程序
    participant Agent as ReAct Agent
    participant LLM as ChatModel
    participant Tools as ToolsNode

    App->>Agent: agent.Generate()（第 1 次，也是唯一 1 次）
    Agent->>LLM: model.Generate() 第 1 次（messages=1）
    LLM-->>Agent: ToolCall: get_latest_build
    Agent->>Tools: 执行 get_latest_build
    Tools-->>Agent: build_id=DSS76BMT42...
    Agent->>LLM: model.Generate() 第 2 次（messages=3）
    LLM-->>Agent: ToolCall: get_build_artifact
    Agent->>Tools: 执行 get_build_artifact
    Tools-->>Agent: artifact_name=demo-app-linux-arm64.tar.gz
    Agent->>LLM: model.Generate() 第 3 次（messages=5）
    LLM-->>Agent: Final Answer（无 ToolCalls）
    Agent-->>App: 返回最终回答
```

| 抽象层级 | 本次实际次数 | 语义 |
| --- | ---: | --- |
| **Agent Run**（`agent.Generate`） | **1** | 发起一次完整的 Agent 任务 |
| **Model Call**（`model.Generate`） | **3** | 发起一次模型推理请求 |
| **Tool Execution** | **2** | 执行一次本地工具函数 |

> **为什么这个区分对评测至关重要**：若未来评测 100 个任务，每个任务独立跑 5 次，平均每次调用模型 8 次，实际发生的是 **100 Tasks / 500 Agent Runs / 4000 Model Calls**。成本、延迟、成功率必须按不同抽象层级分别统计。

---

## 三、核心机制补全：Observation 数据流与消息关联

### 1. Observation 如何成为下一次调用的 Arguments？

```mermaid
flowchart TD
    A["程序内部随机生成 build_id"] --> B["get_latest_build 返回普通字符串"]
    B --> C["Tool Message.Content：build_id=DSS76BMT42..."]
    C --> D["Runtime 将消息纳入上下文"]
    D --> E["模型读取上下文 + 工具 Schema"]
    E --> F["模型推理生成新的 ToolCall.Arguments"]
    F --> G["ToolsNode 反序列化 JSON 为 BuildInput"]
    G --> H["调用 get_build_artifact"]
```

- **Schema（定义期）**：`InferTool` 仅从 `BuildInput` 推导出 `build_id: string` 的结构定义，**不可能**知道运行时随机生成的 ID。
- **Observation（工具输出）**：第一个工具返回的是纯字符串 `build_id=DSS76BMT42OMIHBNTEGDVG3552`。
- **Arguments（模型推理生成）**：下一次调用的 `{"build_id": "DSS76BMT42OMIHBNTEGDVG3552"}` **不是 Runtime 写代码复制过去的，而是模型读取上下文后推理生成的**。

| 数据传递方式 | 示例 | 工程特征 |
| --- | --- | --- |
| **确定性程序传递** | `input.BuildID = result.BuildID` | 映射关系由代码强制保证 |
| **模型生成参数** | 模型阅读 Observation 生成 JSON Arguments | 存在幻觉、截断或抄错字符的风险 |

> **可靠性视角**：即使工具返回完全正确、JSON 格式合法、Schema 准确，只要模型在复制长随机 ID 时漏掉一个字符，整个查询就会失败（**Argument Propagation Error**）。单次运行成功不代表参数传递始终可靠。

### 2. Assistant Message 与 Tool Message 的关联机制

| 消息与字段 | 本次真实实例 | 作用 |
| --- | --- | --- |
| `Assistant.ToolCalls[0].ID` | `call_00_ynjyvve8igu2zj4wia827q9b` | 标记本次工具调用请求的唯一 ID |
| `Assistant.ToolCalls[0].Function` | `name=get_latest_build`, `args={"project_name":"demo-app"}` | 记录模型请求调用了什么、传了什么参数 |
| `Tool.ToolCallID` | `call_00_ynjyvve8igu2zj4wia827q9b` | 与对应请求的 `ToolCall.ID` 建立一对一关联 |
| `Tool.Content` | `"build_id=DSS76BMT42OMIHBNTEGDVG3552"` | 工具实际返回的 Observation 文本 |

- **关联规则**：`assistant.ToolCalls[i].ID == toolMessage.ToolCallID`。
- **区分两类 ID**：`ToolCall ID` 属于工具调用协议层的请求-响应关联；`Build ID` 属于业务数据。
- **为什么空 `Content` 的 Assistant Message 必须保留**：它承载了模型发起请求的完整记录（调用了哪个工具、传了什么参数、调用 ID 是什么）。删掉它会丢失 `Decision → Action → Observation` 链路，也会破坏 OpenAI 兼容协议的消息结构要求。

---

## 四、执行预算语义与开发者控制权边界

### 1. `maxModelCalls`（Lab 03）vs `MaxStep`（Lab 04）

| 配置项 | 计量单位 | 在本例串行 ReAct 路径下的含义 |
| --- | --- | --- |
| `maxModelCalls = 5` | 模型调用次数 | 最多调用模型 5 次 |
| `MaxStep = 10` | 框架运行步数（Model 节点和 Tools 节点各占 1 步） | 最多容纳 **5 次模型调用**：若第 9 步返回最终回答，正常结束（最多 4 次工具节点执行）；若第 9 步仍请求工具，第 10 步可执行工具，随后因无预算进入第 6 次模型调用而超限 |

- 本次真实运行实际消耗 **5 步**（Model → Tools → Model → Tools → Model）。
- **统计注意**：一次 `ToolsNode` 执行可能包含多个 `ToolCall`，因此「工具节点执行次数」与「工具函数调用次数」也需区分统计。
- **科研警示**：设置评测预算时，不能望文生义地把 `MaxStep: 10` 当作“最多 10 次模型调用”，否则会导致实验条件失真。

### 2. 控制权边界：模型决策 vs 程序控制

正常终止条件为「模型响应无 `ToolCall`」，但**最终控制权仍在程序侧**（受预算、超时、取消信号、错误处理约束）。使用框架后，开发者的控制程度分层如下：

| 控制层级 | 具体范围 |
| --- | --- |
| **直接控制** | 模型选型、注册的工具集合、工具函数实现、权限与数据访问范围、参数校验逻辑 |
| **配置约束** | 最大执行步数（`MaxStep`）、超时时间（`context.WithTimeout`） |
| **非确定性（模型主导）** | 模型具体选择哪个工具、生成的具体参数值、最终业务结论是否正确（需额外程序校验） |

> **核心工程原则**：开发者能定义模型允许采取的行动空间并对结果施加约束，但无法仅靠 Prompt 或框架配置保证开放式模型决策 100% 正确。

---

## 五、知识分层与后续学习方法论调整

本次实验复盘同时明确了 Phase 2 后续的学习策略：**以可跨框架迁移的通用原理（L2）和系统设计（L3）为主线，Eino 作为工程载体（L1）按需使用，不默认深入框架源码（L4）**。

| 知识层次 | 内容范围 | 学习要求 |
| --- | --- | --- |
| **L1 框架使用** | Eino API、配置、初始化与调用方式 | 能读懂、理解配置语义、指导 AI 实现并审查正确性 |
| **L2 通用原理** | Agent Loop、Tool Calling、Context、State、Graph | **深入掌握**（跨框架高度可迁移） |
| **L3 系统设计** | 执行控制、Execution Trace、失败恢复、评测与成本分析 | **独立设计与验证** |
| **L4 框架实现** | Eino 内部源码与调度细节 | 仅在执行语义不明、实验有效性存疑或排障时按需查阅 |

- **人机分工**：AI 负责 API 查询、Go 编码实现、工程适配与测试运行；学习者聚焦 **系统设计、行为预测、结果验证、失败诊断与实验结论判断**。
- **知识深度判断标准**：*“假如明天 Eino 停止维护，这项知识是否仍然能帮助我设计、分析、评测和改进一个 Agent 系统？”*

### 面向未来评测与可靠性的候选研究问题

1. **Evaluation**：如何联合衡量任务成功率、模型调用次数、工具执行次数与 Token 成本？
2. **Reliability**：模型在多步调用中传递长随机字符串参数的准确率如何？上下文变长后是否退化？
3. **Failure Analysis**：相同调用预算下，如何区分「参数传错」「预算耗尽」与「正常退出但业务答案错误」？
4. **System Design**：哪些数据传递适合交给模型自主推理，哪些必须用确定性程序接管？

---

## 六、掌握度记录与下一步衔接

### Lab 04 掌握情况（与 `PROGRESS.md` 一致）

| 验收项 | 状态 | 备注 |
| --- | :---: | --- |
| 模型调用次数、工具执行次数、输入长度与角色顺序预测 | ✅ 独立掌握 | 实测全部命中 |
| Schema 无法提供随机值、ID 来自前一次工具结果 | ✅ 独立掌握 | 正确判断 `build_id` 类型与来源 |
| `MaxStep` 计数语义区分（自主查阅文档） | ✅ 独立掌握 | 正确推断 `MaxStep=10` 最多 5 次模型调用 |
| `agent.Generate` 与 `model.Generate` 的层级区分 | 🔵 讲解纠正 | 首次预测误判应用层调用 3 次 |
| Observation → Arguments 完整数据流 | 🔵 讲解补充 | 需在后续实验中继续迁移验证 |
| Assistant 与 Tool Message 关联机制 | 🔵 讲解补充 | `ToolCall.ID == ToolCallID` |
| 配置对象 vs 执行主体、开发者控制权边界 | 🔵 讲解补充 | 区分直接控制、配置约束与模型不确定性 |

### 下一步：Lab 05 · Graph 编排

Lab 04 留下了一个直指可靠性的系统设计问题：**如果产物名称必须经过一次程序校验，如何保证模型无法跳过这一步？**
Lab 05 将引入 Graph 编排，学习如何用确定性的节点、边和条件分支，在开放式模型决策之外建立程序强制执行的控制路径。
