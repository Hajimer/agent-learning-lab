# 02 · ChatModel 与 Tool Calling：模型交互与工具执行的职责边界

> 记录阅读 Eino 官方文档 [ChatModel 使用说明](https://www.cloudwego.io/zh/docs/eino/core_modules/components/chat_model_guide/) 后的核心梳理，并建立 Phase 1 手写 Python Runtime 与 Phase 2 Eino 组件之间的映射关系。

---

## 一、为什么要抽象出 `BaseChatModel`？

### 接口定义（Eino v0.9.24）

```go
type BaseChatModel interface {
    Generate(
        ctx context.Context,
        input []*schema.Message,
        opts ...Option,
    ) (*schema.Message, error)

    Stream(
        ctx context.Context,
        input []*schema.Message,
        opts ...Option,
    ) (*schema.StreamReader[*schema.Message], error)
}
```

> **概念纠偏**：Go 的 `interface` 中**没有任何具体的方法实现**。`BaseChatModel` 并不是把 `Generate` 的实现抽出来复用，而是定义所有模型组件必须遵守的接口规范，具体的 `Generate` / `Stream` 仍由各模型组件各自实现。

类比 TypeScript Interface：

```typescript
interface BaseChatModel {
    generate(messages: Message[]): Promise<Message>
    stream(messages: Message[]): AsyncIterable<Message>
}
```

### 面向抽象编程的价值

```mermaid
flowchart BT
    A["OpenAI ChatModel"] -->|实现| D["BaseChatModel"]
    B["Ark ChatModel"] -->|实现| D
    C["DeepSeek ChatModel"] -->|实现| D

    D --> E["Agent Runtime"]
```

上层业务逻辑只需依赖 `model.BaseChatModel`：

```go
func runAgent(
    ctx context.Context,
    model model.BaseChatModel,
    messages []*schema.Message,
) {
    response, err := model.Generate(ctx, messages)
    // 后续处理
}
```

无论底层传入 OpenAI、Ark 还是 DeepSeek 实现，上层调用逻辑保持一致。

> **核心结论**：`BaseChatModel` 通过统一模型调用接口，使上层业务逻辑能够复用，并降低上层代码与具体模型服务之间的耦合。

---

## 二、`Generate` 与 `Stream`

两者均接收 `(ctx context.Context, input []*schema.Message, opts ...Option)`，且都额外返回 `error`（参考 [eino/components/model](https://pkg.go.dev/github.com/cloudwego/eino@v0.9.24/components/model)）。

| 对比项 | `Generate` | `Stream` |
| --- | --- | --- |
| 输入 | `[]*schema.Message` | `[]*schema.Message` |
| 输出 | `*schema.Message`（完整的响应消息） | `*schema.StreamReader[*schema.Message]`（流式读取器） |
| 接收方式 | 一次性获取完整响应 | 逐步读取响应片段 |
| 典型场景 | 分类、信息提取 | 实时对话、长文本生成 |

---

## 三、`BaseChatModel` 与 `ToolCallingChatModel`

```go
type ToolCallingChatModel interface {
    BaseChatModel

    WithTools(
        tools []*schema.ToolInfo,
    ) (ToolCallingChatModel, error)
}
```

通过 Go 的**接口嵌入（Interface Embedding）**，实现了 `ToolCallingChatModel` 的组件需具备三个方法：

```mermaid
flowchart TD
    A["ToolCallingChatModel"] --> B["BaseChatModel"]
    A --> C["WithTools"]
    B --> D["Generate"]
    B --> E["Stream"]
```

> **细节提示**：`WithTools` 会返回一个绑定了工具信息的新模型实例，**原实例保持不变**，有利于不同请求安全地使用各自的工具配置。

---

## 四、`WithTools` 究竟绑定了什么？

`WithTools` 接收的参数类型是 `[]*schema.ToolInfo`——它传递的是**工具描述信息（Info）**，而不是可执行代码。

例如 `get_weather` 的工具描述：

```json
{
    "name": "get_weather",
    "description": "查询指定城市的天气",
    "parameters": {
        "type": "object",
        "properties": {
            "city": {
                "type": "string",
                "description": "城市名称"
            }
        },
        "required": ["city"]
    }
}
```

模型据此知道工具名称、用途、参数名与类型，但这里面**没有**具体的业务执行代码：

```go
func getWeather(city string) string {
    // 请求天气服务 -> 解析数据 -> 返回结果
}
```

---

## 五、模型获得工具信息后，具备执行工具的能力吗？

> **结论**：对于本地自定义工具，仅通过 `WithTools` 绑定工具信息，模型**不具备**实际执行工具的能力；模型产生的只是一条**结构化的调用请求（`ToolCall`）**。

回顾 Phase 1 中的完整四步流程：

1. **提供工具描述**：调用模型时传入 `tools` 描述和用户问题（如「北京今天的天气怎么样？」）。
2. **模型生成调用请求**：模型返回带 `tool_calls` 的 Assistant Message：
   ```json
   {
       "role": "assistant",
       "content": null,
       "tool_calls": [
           {
               "id": "call_001",
               "type": "function",
               "function": {
                   "name": "get_weather",
                   "arguments": "{\"city\":\"北京\"}"
               }
           }
       ]
   }
   ```
   此时模型已完成本次响应，但天气服务**尚未收到任何请求**。
3. **Runtime 实际执行工具**：由程序查找工具、解析参数并真正调用函数（在 Eino 中由工具执行器 `ToolsNode` 承担）：
   ```python
   for call in response.tool_calls:
       name = call.function.name
       arguments = json.loads(call.function.arguments)
       tool = tool_map[name]
       result = tool(**arguments)
   ```
4. **回传执行结果并再次请求模型**：将结果构造为 Tool Message（带对应的 `tool_call_id`）追加到消息历史，再次请求模型生成最终回答。

---

## 六、Phase 1 到 Phase 2（Eino）的映射

```mermaid
sequenceDiagram
    participant R as Runtime
    participant M as ChatModel
    participant N as ToolsNode
    participant T as Tool

    R->>M: WithTools 绑定 ToolInfo
    R->>M: Generate 发送 Messages
    M-->>R: Assistant Message + ToolCalls

    R->>N: Invoke 执行工具调用请求
    N->>T: 调用具体函数
    T-->>N: 实际执行结果
    N-->>R: Tool Messages

    R->>R: 更新消息历史
    R->>M: Generate 再次请求模型
    M-->>R: Final Answer
```

| Phase 1 Python | Phase 2 Eino |
| --- | --- |
| `tools` 参数中的工具描述 | `schema.ToolInfo` |
| 向模型提供工具描述 | `WithTools` |
| `chat.completions.create()` | `Generate` |
| `response.tool_calls` | `msg.ToolCalls` |
| Python 工具函数 | `Tool` |
| 工具查找、参数解析、函数执行 | `ToolsNode.Invoke` |
| `role: tool` 消息 | Tool Message |
| `messages.append()` | `append(history, ...)` |

---

## 七、为什么这层职责边界对 Agent Reliability 至关重要？

以 `retry_build` 操作为例，模型决策与实际执行分离后，Runtime 可以在执行前插入各种控制逻辑：

```mermaid
flowchart TD
    A["模型生成 retry_build 请求"] --> B{"Runtime 权限检查"}
    B -->|拒绝| C["返回拒绝原因"]
    B -->|允许| D{"是否已经重试过？"}
    D -->|是| E["拒绝重复创建"]
    D -->|否| F["实际执行 retry_build"]

    style A fill:#fff3cd,stroke:#e0a800
    style F fill:#d4edda,stroke:#28a745
```

正是因为这层边界，才能落地：Guardrails、Permission Control、Retry Control、Human-in-the-loop、Execution Budget、Execution Trace、Failure Recovery。

> **核心认知**：**模型能够请求执行某个操作，不代表该操作获得了授权，更不代表该操作已经执行成功。** 这三个状态必须严格区分。

---

## 八、知识总览卡片（ChatModel）

```mermaid
flowchart TD
    A["ChatModel"] --> B["BaseChatModel"]
    A --> C["ToolCallingChatModel"]

    B --> D["Generate（完整响应）"]
    B --> E["Stream（流式响应）"]

    C --> F["嵌入 BaseChatModel"]
    C --> G["WithTools（绑定工具描述）"]

    G --> H["ToolInfo（名称、描述、参数）"]
    H --> I["模型生成 ToolCall"]
    I --> J["ToolsNode（实际执行工具）"]

    style J fill:#d4edda,stroke:#28a745
```

### 核心要点

- `BaseChatModel` 定义统一的模型交互接口，使上层应用能兼容不同模型实现。
- `Generate` 返回完整响应消息，`Stream` 返回流式读取器。
- `ToolCallingChatModel` 嵌入 `BaseChatModel` 并增加 `WithTools` 方法绑定工具描述。
- `ToolInfo` 描述工具名称、用途和参数结构，模型据此选择工具并生成 `ToolCall`。
- `ToolCall` 只是调用请求，实际执行由 Runtime 中的工具执行器（`ToolsNode`）负责。
- 模型决策、执行授权、实际执行与执行成功是需要独立判断的不同状态。

---

## 九、概念自测复盘：只有 `ToolInfo` 没有工具实现

场景：Go 项目中**没有实现 `getWeather` 函数**，仅传入 `weatherToolInfo`：

```go
modelWithTools, _ := chatModel.WithTools(
    []*schema.ToolInfo{weatherToolInfo},
)

response, _ := modelWithTools.Generate(
    ctx,
    messages,
)
```

### 复盘与纠偏

1. **模型是否依然可能成功生成 ToolCall？** — **是**。
   - **严谨表述**：模型可以仅凭工具描述生成 `ToolCall`，无须知道 Runtime 中是否存在对应的工具实现。
   - **纠偏**：`WithTools` 提供了工具信息，但**不能保证模型一定调用该工具**（也可能直接回答、追问参数、误选工具或填错参数，联系 Phase 1 `Lab 06 · Tool Selection`）。
2. **`Generate` 成功返回是否一定在此阶段报错？** — **不会**。
   - 本次模型请求已完成；是否报错取决于 Runtime 面对未知工具时的处理策略（联系 `Lab 03`、`Lab 04`）：

   | 处理策略 | 行为 |
   | --- | --- |
   | 直接抛出异常 | 终止当前执行 |
   | 返回错误 Observation | 允许模型重新决策 |
   | 忽略未知工具 | 由 Runtime 决定后续行为 |
   | 使用备用工具 | 尝试其他可用实现 |

3. **完成一次真实天气查询还缺少哪些环节？**
   - **① 实现工具并注册到执行器**：编写实际查询函数并注册到工具映射表 / `ToolsNode`。
   - **② 由 Runtime 执行工具并维护完整消息历史**：完成工具查找、参数解析和实际调用，并将 **Assistant Message** 与 **Tool Message** 都追加进消息历史，再发起下一轮模型请求。
   - （注：System Prompt 用于约束模型行为很有用，但并非完成工具调用的必要条件，也无法强制阻止模型编造。）

### 关键洞见：同一个工具面向两个对象

```mermaid
flowchart TD
    A["get_weather 工具"] --> B["ToolInfo（工具描述）"]
    A --> C["Tool Implementation（工具实现）"]

    B --> D["ChatModel"]
    C --> E["ToolsNode"]

    D --> F["生成 ToolCall"]
    F --> E
    E --> G["执行工具"]
    G --> H["生成 Tool Message"]

    style B fill:#dbeafe,stroke:#2563eb
    style C fill:#dcfce7,stroke:#16a34a
```

| 维度 | 面向模型 | 面向 Runtime |
| --- | --- | --- |
| 提供内容 | 工具描述 | 工具实现 |
| 主要目的 | 选择工具、生成参数 | 实际执行操作 |
| Python | `tools` | `tool_map` |
| Eino | `ToolInfo` | `Tool` |
| 使用者 | `ChatModel` | `ToolsNode` |

在 Eino 中，这两部分可以由同一个工具对象统一提供，无须手动维护两套独立定义。

---

## 十、下一步阅读计划：ToolsNode & Tool

阅读文档：[ToolsNode & Tool 使用说明](https://www.cloudwego.io/zh/docs/eino/core_modules/components/tools_node_guide/)

### 分章节阅读要求

| 章节 | 阅读要求 |
| --- | --- |
| 基本介绍 | 精读 |
| Tool 定义 | 精读标准工具接口 |
| Enhanced Tool | 暂时跳过 |
| Info 方法 | 精读 |
| InvokableRun 方法 | 精读 |
| StreamableRun 方法 | 了解 |
| ToolInfo 结构体 | 理解主要字段 |
| Tool Alias | 暂时跳过 |
| 工具创建示例 | 重点关注 `InferTool` |
| ToolsNode 创建与执行 | 精读 |
| 高级配置 | 暂时跳过 |

### 带着以下问题阅读

1. **Tool 的接口设计**：为什么 Eino 将工具接口拆分为 `BaseTool`、`InvokableTool` 和 `StreamableTool`？与 `BaseChatModel` / `ToolCallingChatModel` 有何相似之处？
2. **Info 与 InvokableRun**：为什么一个工具需同时具备 `Info()` 和 `InvokableRun()`？分别由谁使用？
3. **InferTool**：已经有可执行的 Go 函数，为什么还要通过 `InferTool` 封装？
4. **ToolsNode（核心）**：既然 `InvokableTool` 已能执行工具，为什么还需要 `ToolsNode`？
5. **Invoke（核心）**：`ToolsNode.Invoke()` 的输入和输出分别是什么？为什么输入是一条 `Message`，输出却是 `Message` 切片？

读完后即可回到 `lab01`，结合整体架构理解以下三段代码分别替代了 Phase 1 手写的哪些逻辑：

```go
dict, err := utils.InferTool(
    "lookup",
    "查询术语",
    lookup,
)

node, err := compose.NewToolNode(
    ctx,
    &compose.ToolsNodeConfig{
        Tools: []tool.BaseTool{dict},
    },
)

results, err := node.Invoke(ctx, msg)
```
