# 01 · Eino 整体设计：Components、Orchestration 与核心概念辨析

> 记录阅读 Eino 官方文档第一部分（Components and Orchestration）后的梳理与概念纠偏。
> 重点区分两组容易混淆的概念：**编排（Orchestration）与流式处理（Streaming）**、**大语言模型（LLM）与 ReAct 范式**。

---

## 一、Eino 希望解决哪些问题？

核心总结：

- 编排封装了大语言模型（LLM）应用的常见模式。
- 编排解决了处理大语言模型流式响应这一难题。
- 编排处理类型安全、并发管理、切面注入以及选项赋值等工程问题。

### 为什么需要 Eino？（联系 Phase 1 手写 Runtime）

在 Phase 1 中，手写的 Agent Runtime 核心循环大致如下：

```python
while True:
    response = llm.chat(messages)
    messages.append(response)
    if not response.tool_calls:
        break
    for call in response.tool_calls:
        tool = tools[call.name]
        result = tool(**call.arguments)
        messages.append(create_tool_message(call.id, result))
```

这段代码可以运行，但随着需求演进，会陆续引入大量通用工程问题：

- 工具执行异常处理、自动重试
- 执行预算、Execution Trace
- Context Engineering、Guardrails
- 并行工具调用、流式输出、模型切换、执行状态管理

这些问题在大多数 Agent 应用中都会重复出现。因此可以再向上提炼一层：

> **Eino 通过标准化的组件抽象和编排机制，降低构建复杂大模型应用时的工程复杂度。**

---

## 二、Component 与 Orchestration 的关系

需要明确区分三个概念：

1. **组件抽象（Component Abstraction）**：规定组件应当提供什么能力，以及它的输入输出是什么。
2. **组件实现（Component Implementation）**：负责具体调用某个模型或外部服务。
3. **编排（Orchestration）**：负责组织多个组件及其数据传递关系，完成任务。

以 `ChatModel` 为例：

```mermaid
flowchart TD
    A["ChatModel（组件抽象）"]
    B1["OpenAI 实现"]
    B2["Ark 火山方舟实现"]
    B3["其他模型实现"]
    C["Chain / Graph 编排"]

    A --> B1
    A --> B2
    A --> B3
    A -->|统一的模型调用方式| C
```

### 类比前端开发

| 概念 | 类比前端开发 |
| --- | --- |
| 组件抽象 | TypeScript Interface |
| 组件实现 | 实现接口的具体组件 |
| 编排 | 组织多个组件及其数据传递关系 |
| 框架运行机制 | 负责调度执行和处理公共逻辑 |

> **关键结论**：组件可以脱离编排独立使用。

---

## 三、概念辨析 1：编排 ≠ 流式编程

### 3.1 编排（Orchestration）

编排解决的是：**多个组件按照什么顺序执行，以及数据如何在组件之间传递。**

在 Python 中用 `while`、`if`、`for` 和函数调用来表达执行关系；在 Eino Graph 中，则通过 **Node（节点）**、**Edge（边）**、**Branch（分支）** 描述执行关系，并交由框架调度。

例如，Agent Loop 用 Graph 表达如下：

```mermaid
flowchart TD
    StartNode([START]) --> ChatModel[ChatModel]
    ChatModel --> Decision{"是否存在 Tool Calls？"}
    Decision -->|是| ToolsNode[ToolsNode]
    ToolsNode --> UpdateHistory[更新消息历史]
    UpdateHistory --> ChatModel
    Decision -->|否| EndNode([END])
```

### 3.2 流式处理（Streaming）

流式处理关注的是：**一次调用产生的数据，是完整返回，还是逐步返回？**

- **非流式**：等待模型生成完整回答后一次性返回。
- **流式**：逐步接收模型生成的片段。

此外，Eino 的流式处理能力还涵盖组件之间流式数据的传递、合并与转换——例如上游产生流式输出、下游只接受完整输入时，Eino 在满足条件的情况下可自动完成数据合并（参考：[Eino 流式编程要点](https://www.cloudwego.io/zh/docs/eino/core_modules/chain_and_graph_orchestration/stream_programming_essentials/)）。

### 3.3 两者相互独立

| 场景 | 使用编排 | 使用流式处理 |
| --- | :---: | :---: |
| 直接调用模型，等待完整回答 | 否 | 否 |
| 直接调用模型，逐字显示回答 | 否 | 是 |
| Graph 控制工具循环，每次等待完整响应 | 是 | 否 |
| Graph 控制工具循环，同时处理流式响应 | 是 | 是 |

> **小结**：Orchestration 决定**执行流程**，Streaming 决定**数据的传递方式**。Eino 同时提供这两种能力。

---

## 四、概念辨析 2：LLM 并非天然在持续 ReAct

**ReAct 是一种 Agent 设计范式，而不是大语言模型天然具备的持续运行机制。**

假设调用一次模型：

```python
response = llm.chat(messages)
```

模型返回：

```json
{
  "tool_calls": [
    {
      "name": "get_task",
      "arguments": { "task_id": "T001" }
    }
  ]
}
```

如果程序此时直接结束，`get_task` 不会被执行，模型不会收到工具结果，也不会继续下一轮决策——因为模型这一轮推理请求已经结束了。必须由 **Runtime** 执行工具、构造 Observation、更新上下文，再发起下一次模型请求：

```mermaid
sequenceDiagram
    participant User
    participant Runtime
    participant LLM
    participant Tool

    User->>Runtime: 查询任务 T001
    Runtime->>LLM: 第一次模型请求
    LLM-->>Runtime: Tool Call
    Runtime->>Tool: 执行 get_task
    Tool-->>Runtime: Observation
    Runtime->>LLM: 第二次模型请求
    LLM-->>Runtime: Final Answer
    Runtime-->>User: 返回最终回答
```

### 职责划分

| 对象 | 职责 |
| --- | --- |
| LLM | 根据当前上下文进行推理和决策 |
| Tool | 执行具体操作 |
| Runtime | 控制执行、传递结果、管理循环 |
| ReAct | 组织推理、行动与观察的设计范式 |

Eino 官方的 `ChatModelAgent` 同样是通过 `ChatModel`、`Tools` 和 ReAct Loop 实现该过程；未配置工具时可退化为单次模型调用（参考：[Eino ChatModelAgent 文档](https://www.cloudwego.io/zh/docs/eino/core_modules/eino_adk/agent_implementation/chat_model/)）。

> **更准确的表述**：Eino 的 Graph 编排能够自然地表达 ReAct 这类具有动态分支和循环执行特征的 Agent 流程，这与模型是否使用流式响应没有必然联系。

---

## 五、只使用一个组件可以开发 Agent 吗？

**完全可以。** 例如仅使用 Eino 的 `ChatModel` 组件，其余决策判断、工具执行、消息历史管理全部自己实现（下图中仅绿色部分使用 Eino）：

```mermaid
flowchart TD
    subgraph CustomRuntime["自己实现的 Agent Runtime"]
        ChatModel["Eino ChatModel"]
        Decision{"自己实现的决策判断"}
        Executor["自己实现的工具执行器"]
        Messages["自己管理的 Messages"]
        EndNode([END])

        ChatModel --> Decision
        Decision -->|调用工具| Executor
        Executor --> Messages
        Messages --> ChatModel
        Decision -->|最终回答| EndNode
    end

    style ChatModel fill:#d4edda,stroke:#28a745
```

只调用一次 `ChatModel` 不会自动构成 Agent，其余 Agent 行为由自己的 Runtime 承担。

### Phase 2 学习线索：抽象层次演进

| 实现方式 | 自己负责的内容 | Eino 负责的内容 |
| --- | --- | --- |
| Phase 1 手写 Runtime | 几乎全部 | 无 |
| 仅使用 `ChatModel` | 循环、工具、上下文管理 | 模型交互 |
| `ChatModel` + `ToolsNode` | 循环、上下文管理 | 模型交互、工具执行 |
| 使用 `Graph` | 节点逻辑、执行关系设计 | 组件执行与流程调度 |
| 使用现成 `Agent` | 工具、配置、业务策略 | Agent 循环及相应运行机制 |

随着学习深入，逐步把过去手写的部分交给框架，观察每增加一层抽象**解决了什么问题**、**隐藏了哪些执行细节**。

---

## 六、知识总览卡片

```mermaid
flowchart TD
    Eino[Eino] --> Comp["Components（组件）"]
    Eino --> Orch["Orchestration（编排）"]
    Eino --> Agent["Agent（智能体）"]

    Comp --> C1["统一的能力抽象"]
    Comp --> C2["可替换的具体实现"]
    Comp --> C3["支持独立调用"]

    Orch --> O1["Chain / Graph / Workflow"]
    Orch --> O2["执行顺序与数据传递"]
    Orch --> O3["类型检查与并发调度"]
    Orch --> O4["流式数据处理"]

    Agent --> A1["模型决策"]
    Agent --> A2["工具执行"]
    Agent --> A3["上下文与循环控制"]
```

### 核心要点

- Eino 是面向 Go 语言的大模型应用开发框架，通过统一的组件抽象、可复用的组件实现和编排能力，降低复杂大模型应用的工程开发成本。
- **Component** 定义可以独立使用的能力（如 `ChatModel`、`Tool`、`Retriever`）。
- **Orchestration** 负责组织多个组件间的执行关系和数据传递，提供类型检查、并发调度、流式处理等公共能力。
- **Streaming** 关注数据如何逐步产生和传递，可独立于编排存在。
- **ReAct** 是通过推理、行动与观察循环推进任务的 Agent 设计范式，需要模型、工具和运行机制共同实现。
- 开发者可按需选择抽象层次：独立使用组件、使用编排框架，或使用现成 Agent 实现。

---

## 七、概念自测复盘（固定顺序翻译应用）

```mermaid
flowchart LR
    Input["用户输入英文文章"] --> A["ChatModel A（翻译成中文）"]
    A --> B["ChatModel B（校对翻译质量）"]
    B --> C["ChatModel C（润色中文表达）"]
    C --> Output["逐字输出最终结果"]
```

三个模型按照**固定顺序**执行，无论前一个模型返回什么内容，都会进入下一个模型。

1. **是否使用了编排？** — **是**。
   三个 `ChatModel` 按预先设定的顺序执行，并将上一个模型的输出作为下一个模型的输入，这是典型的线性编排，可用 Eino 的 `Chain` 实现。
2. **是否使用了流式处理？** — **不确定（取决于底层实现）**。
   仅凭「逐字输出」的用户视觉效果，无法判断底层是否采用了流式响应，存在两种可能：
   - **情况 A（真正的流式响应）**：模型边生成边返回，程序逐块接收并展示：
     ```python
     for chunk in llm.stream(messages):
         print(chunk)
     ```
   - **情况 B（模拟逐字输出）**：模型先返回完整响应，前端/程序再逐字延迟打印：
     ```python
     response = llm.chat(messages)
     for char in response:
         print(char)
         time.sleep(0.05)
     ```
3. **是否采用了 ReAct 范式？** — **否**。
   虽然下游模型会读取上游模型的输出，但系统并没有根据执行结果自主决定下一步行动。需要区分：**根据上一步结果生成新内容** vs **根据上一步结果决定下一步行动**。
4. **是否属于一个 Agent？** — **不属于（更接近 Workflow），但判断依据不能仅看是否调用工具**（详见第八节）。

---

## 八、深入辨析：Workflow 与 Agent 的边界

### 8.1 工具调用既不是 Agent 的充分条件，也不是必要条件

#### 案例 A：调用了工具，但属于 LLM Workflow

```mermaid
flowchart TD
    A["用户输入城市"] --> B["调用天气查询工具"]
    B --> C["将天气数据发送给 LLM"]
    C --> D["生成穿衣建议"]
    D --> E["返回结果"]
```

具备 LLM、Tool、Tool Result 和编排，但工具由程序固定调用，模型既无权决定是否调用工具，也无权决定下一步行动。

#### 案例 B：未调用外部工具，但具有明显 Agentic 特征

```mermaid
flowchart TD
    A["用户提出写作目标"] --> B["LLM 生成初稿"]
    B --> C["LLM 审查当前文章"]
    C --> D{"LLM 决定下一步行动"}
    D -->|论据不足| E["补充论据"]
    D -->|结构不合理| F["重新组织结构"]
    D -->|表达不准确| G["修改措辞"]
    E --> C
    F --> C
    G --> C
    D -->|达到目标| H["提交最终文章"]
```

全程不访问数据库或外部工具，但模型能根据目标评估当前状态、自主选择下一步行动、基于行动结果重新决策并自主判断何时结束，可视为受限的自主写作 Agent。

### 8.2 Workflow 与 Agent 对比

| 对比维度 | Workflow | Agent |
| --- | --- | --- |
| 执行路径 | 开发者预先定义 | 模型能够动态选择 |
| 下一步行动 | 程序决定 | 模型参与决策 |
| 工具调用 | 可有可无 | 可有可无 |
| 是否存在循环 | 可有可无 | 可有可无 |
| 是否使用 LLM | 可有可无 | LLM Agent 需要 |
| 自主决策能力 | 较弱 | 相对较强 |
| 执行约束 | 程序控制 | Runtime 仍然可以强制控制 |

> **注意**：Agent 具备自主决策能力，并不意味着 Runtime 放弃控制权。回顾 Phase 1：Runtime 依然可以限制重试次数、拒绝工具调用、通过 Budget 强制终止、验证实际业务状态。

### 8.3 边界案例：Routing Workflow vs ReAct Agent

考虑如下意图路由系统（模型只能返回三种预设分类之一，分支和后续流程均由开发者写死，无重试与循环）：

```mermaid
flowchart TD
    A["用户提出问题"] --> B["LLM 分析用户意图"]
    B --> C{"LLM 返回分类结果"}
    C -->|天气问题| D["天气查询工具"]
    C -->|股票问题| E["股票查询工具"]
    C -->|其他问题| F["直接回答"]
    D --> G["LLM 总结"]
    E --> G
    G --> H["结束"]
    F --> H
```

按工程分类，它属于 **Routing Workflow（路由型工作流）**，带有一定的 Agentic 特征，但不属于 ReAct Agent。

#### 1）意图分类 ≠ 自主推进任务

```python
intent = llm.classify(user_input)
if intent == "weather":
    result = get_weather()
elif intent == "stock":
    result = get_stock()
else:
    return llm.answer(user_input)

return llm.summarize(result)
```

如果用户问「帮我查询北京今天的天气，以及百度今天的股价」，模型即使完全理解两个需求，也无法自主决定先后调用两个工具——因为后续推进策略已经由程序固定。

#### 2）获得 Observation ≠ 构成 ReAct

关键区别在于：**模型获得 Observation 后，是否有机会重新决定下一步行动？**

**Routing Workflow：**

```mermaid
flowchart LR
    R1["用户请求"] --> R2["LLM 意图分类"]
    R2 --> R3["执行对应工具"]
    R3 --> R4["获得 Observation"]
    R4 --> R5["LLM 总结"]
    R5 --> R6["结束"]
```

**ReAct Agent：**

```mermaid
flowchart TD
    U["用户请求"] --> LLM["LLM 推理与决策"]
    LLM --> Act{"下一步行动"}
    Act -->|查询天气| W["天气工具"]
    Act -->|查询股票| S["股票工具"]
    Act -->|完成任务| Final["最终回答"]
    W --> Obs["获得 Observation"]
    S --> Obs
    Obs --> LLM
```

例如当天气工具返回 `{ "success": false, "error": "Missing city" }` 时：

| Routing Workflow | ReAct Agent |
| --- | --- |
| 进入总结阶段 | 重新进行决策 |
| 告知用户查询失败 | 可能向用户询问城市 |
| 无权再次调用工具 | 可能修正参数后再次调用 |
| 按预定流程结束 | 根据当前情况决定是否结束 |

#### 3）联系 Phase 1 · Lab 03（Tool Execution Failure）

```mermaid
flowchart LR
    L1["LLM 请求 update_task"] --> L2["工具执行失败"]
    L2 --> L3["Runtime 返回错误 Observation"]
    L3 --> L4["LLM 重新决策"]
    L4 --> L5["再次请求 update_task"]
    L5 --> L6["执行成功"]
    L6 --> L7["LLM 请求 validate_task"]
    L7 --> L8["最终回答"]
```

- **Runtime Retry**：开发者写死第一次失败后自动重试，属于预定义控制逻辑。
- **Model Retry**：Runtime 将失败 Observation 交回模型，由模型自行决定是否再次尝试，体现了 Agent 的自主决策能力。

### 8.4 修正后的判断标准：自主性是连续谱系

将初版标准「谁在决定下一步做什么？」进一步完善为：

> **模型在多大程度上能够根据目标和执行过程中获得的信息，自主决定后续任务的推进方式？**

| 系统 | 自主性 |
| --- | --- |
| 固定顺序执行的翻译工作流 | 很低 |
| LLM 意图分类与路由 | 较低 |
| 根据执行结果动态选择工具 | 较高 |
| 自主规划、执行、验证与恢复 | 更高 |

在未来的 Agent Evaluation 和 Reliability 实践中，比起简单贴「Agent / Workflow」标签，更重要的是**明确描述系统具备哪些决策权限**。

---

## 九、核心概念速查表

| 概念 | 主要回答的问题 |
| --- | --- |
| Component | 系统具备哪些能力？ |
| Orchestration | 这些能力如何组织和执行？ |
| Streaming | 数据如何产生和传递？ |
| Workflow | 如何按照预定义流程完成任务？ |
| Agent | 如何根据目标和当前状态自主决定行动？ |
| ReAct | 如何交替进行推理、行动和观察？ |
| Runtime | 如何执行、管理和约束整个过程？ |

---

## 十、下一步阅读计划（Phase 2.0 第二部分）

阅读文档：[ChatModel 使用说明](https://www.cloudwego.io/zh/docs/eino/core_modules/components/chat_model_guide/)（本轮先只读 `ChatModel`，不同时阅读 `ToolsNode`）。

带着以下问题阅读：

1. 为什么 Eino 要将 `ChatModel` 抽象成一个接口？
2. `Generate` 和 `Stream` 的输入输出分别是什么？有什么区别？
3. `BaseChatModel` 和 `ToolCallingChatModel` 有什么区别？
4. `WithTools` 究竟赋予了模型什么能力？
5. 当模型获得工具信息后，它是否已经具备了执行工具的能力？

> 重点关注第 4、5 题：它们将直接解释为什么有了 `ChatModel` 还需要 `Tool` 和 `ToolsNode`，也是回到 `lab01` 的关键铺垫。
