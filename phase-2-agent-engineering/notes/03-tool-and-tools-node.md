# 03 · Tool 与 ToolsNode：工具定义、自动封装与统一执行器

> 记录阅读 Eino 官方文档 [ToolsNode & Tool 使用说明](https://www.cloudwego.io/zh/docs/eino/core_modules/components/tools_node_guide/) 与 Go Packages 文档（Eino v0.9.24）后的核心梳理，打通 `lab01/main.go` 中 `InferTool`、`NewToolNode`、`Invoke` 的设计逻辑。

---

## 一、Q1：为什么要拆分 Tool 接口？

### 官方接口定义（简化版）

```go
type BaseTool interface {
    Info(ctx context.Context) (*schema.ToolInfo, error)
}

type InvokableTool interface {
    BaseTool
    InvokableRun(
        ctx context.Context,
        argumentsInJSON string,
        opts ...Option,
    ) (string, error)
}

type StreamableTool interface {
    BaseTool
    StreamableRun(
        ctx context.Context,
        argumentsInJSON string,
        opts ...Option,
    ) (*schema.StreamReader[string], error)
}
```

```mermaid
flowchart TD
    Base["BaseTool（提供工具描述）"] --> Info["Info"]
    Base --> Inv["InvokableTool（支持完整结果返回）"]
    Base --> Str["StreamableTool（支持流式结果返回）"]
    Inv --> InvRun["InvokableRun"]
    Str --> StrRun["StreamableRun"]
```

### 为什么不合并成一个大接口？——接口隔离原则（ISP）

如果只设计一个包含 `Info`、`InvokableRun`、`StreamableRun` 的大接口，那么像简单加法计算器这样没有流式需求的工具也被迫实现 `StreamableRun`；反之实时日志流工具也可能只需要流式返回。拆分后，每个工具只需按需实现对应接口：

| 工具 | `BaseTool` | `InvokableTool` | `StreamableTool` |
| --- | :---: | :---: | :---: |
| 加法计算器 | ✅ | ✅ | 可选 |
| 天气查询 | ✅ | ✅ | 可选 |
| 实时日志读取 | ✅ | 可选 | ✅ |
| 长文本生成工具 | ✅ | 可选 | 可选 |

### 与 `ChatModel` 的设计一致性

| 组件 | 基础接口 | 扩展接口 |
| --- | --- | --- |
| `ChatModel` | `BaseChatModel` | `ToolCallingChatModel` |
| `Tool` | `BaseTool` | `InvokableTool`、`StreamableTool` |

所有 `ChatModel` 都有基础交互能力但并非都支持工具调用；所有 `Tool` 都需要提供工具描述信息，但具体执行方式（完整返回 / 流式返回）可以不同。

---

## 二、Q2：`Info` 与 `InvokableRun` 为什么由同一个工具对象提供？

在 Phase 1 手写 Python 时，业务函数 `get_weather(city)`、工具描述 `tools`、工具映射表 `tool_map` 三者分散维护；一旦函数参数名改成 `city_name` 而忘了改描述中的 `city`，就会出现参数不匹配。

Eino 将「获取工具描述」与「执行工具」收敛到同一个工具对象上：

```mermaid
flowchart TD
    WT["WeatherTool"] --> Info["Info()"]
    WT --> Run["InvokableRun()"]
    Info --> TI["ToolInfo"]
    TI --> CM["ChatModel.WithTools"]
    Run --> Exec["执行天气查询函数"]
    Exec --> Res["返回执行结果"]
```

| 对比维度 | `Info` | `InvokableRun` |
| --- | --- | --- |
| 目的 | 获取工具描述 | 执行工具 |
| 输入 | `Context` | `Context`、JSON 参数等 |
| 输出 | `*schema.ToolInfo` | 实际执行结果（`string`） |
| 是否执行业务逻辑 | 否 | 是 |
| 主要用途 | 工具注册、模型绑定 | Runtime 执行 |

> **细节**：`Info()` 的调用者通常是应用程序或框架，LLM 最终接收的是其中的工具描述信息。

---

## 三、Q3：`InferTool` 到底做了什么？（以及与 `InferEnhancedTool` 的区别）

参考 [Go Packages — Eino v0.9.24 · InferTool](https://pkg.go.dev/github.com/cloudwego/eino@v0.9.24/components/tool/utils#InferTool)：

```go
func InferTool[T, D any](
    toolName string,
    toolDesc string,
    i InvokeFunc[T, D],
    opts ...Option,
) (tool.InvokableTool, error)
```

以 `lab01` 中的 `lookup` 函数为例：普通的 Go 函数虽然能执行业务逻辑，但**不具备 `Info()` 和 `InvokableRun()` 方法**，无法满足 Eino 的组件接口规范。

```go
type Input struct {
    Word string `json:"word"`
}

dict, err := utils.InferTool(
    "lookup",   // 工具名称
    "查询术语",  // 工具描述
    lookup,     // 实际执行的 Go 函数
)
```

```mermaid
flowchart LR
    N["工具名称"] --> IT["InferTool"]
    D["工具描述"] --> IT
    F["普通 Go 函数 lookup"] --> IT
    IT --> Dict["InvokableTool 对象 dict"]
    Dict --> Info["Info（获取工具描述）"]
    Dict --> Run["InvokableRun（执行工具）"]
```

### `InferTool` 自动完成的三件事

1. **自动推导参数 Schema**：根据 `Input` 结构体的字段和 `json` 标签自动生成参数描述，无需像 Phase 1 那样手写完整 JSON Schema。
2. **提供统一的执行入口并完成参数反序列化**：自动把模型生成的 JSON 参数字符串（如 `{"word":"trace"}`）反序列化为 Go 结构体 `*Input`，对应 Phase 1 中手写的 `json.loads(...)` + `tool(**arguments)`：
   ```mermaid
   flowchart LR
       J["JSON 字符串"] --> R["InvokableRun"]
       R --> U["JSON 反序列化"]
       U --> S["Input 结构体"]
       S --> L["调用 lookup 函数"]
       L --> Res["返回执行结果"]
   ```
3. **适配为标准组件**：返回 `tool.InvokableTool`，使上层组件与 `ToolsNode` 可统一调用而无需关心 `lookup` 内部实现。

### `InferTool` vs `InferEnhancedTool`

中文文档目前主要展示 `InferEnhancedTool`，而 Eino v0.9.24 两种方式都支持：

| 对比项 | `InferTool` | `InferEnhancedTool` |
| --- | --- | --- |
| 返回接口 | `InvokableTool` | `EnhancedInvokableTool` |
| 自动推导参数 Schema | 支持 | 支持 |
| 普通文本结果 | 支持 | 支持 |
| 结构化多模态结果 | 标准执行接口返回字符串 | 支持 `ToolResult` |
| 典型场景 | 查询、计算、普通 API | 图片、音频、视频、文件等 |

---

## 四、Q4：已经有 `InvokableTool`，为什么还需要 `ToolsNode`？

对比两者的输入输出边界：

| 方法 | 输入 | 输出 |
| --- | --- | --- |
| `ChatModel.Generate` | `[]*schema.Message` | `*schema.Message` |
| `dict.InvokableRun` | JSON 参数字符串（`string`） | 结果字符串（`string`） |
| `node.Invoke`（`ToolsNode`） | Assistant Message（`*schema.Message`） | Tool Message 切片（`[]*schema.Message`） |

`ToolsNode` 的设计价值体现在三个层次：

### 1. 统一管理和执行多个工具（最核心职责）

替代 Phase 1 中手写的 `tool_map` 与 `for call in response.tool_calls` 循环：遍历 `ToolCalls` → 按名称查找工具 → 传入参数执行 → 关联 `ToolCall ID` → 构造并返回 Tool Messages。

```mermaid
flowchart TD
    Msg["Assistant Message"] --> TN["ToolsNode"]
    TN --> Read["读取 ToolCalls"]
    Read --> Find["根据名称查找工具"]
    Find --> T1["get_task"]
    Find --> T2["update_task"]
    Find --> T3["validate_task"]
    T1 --> Build["构造 Tool Messages"]
    T2 --> Build
    T3 --> Build
    Build --> Ret["返回结果消息列表"]
```

> 注意：选择调用哪个工具的决策由模型完成，`ToolsNode` 只负责按输入消息中的 `ToolCalls` 执行。

### 2. 提供统一的扩展能力（Middleware 与执行策略）

当工具数量增多时，耗时统计、参数校验、串行/并行执行控制、未知工具处理、前后置切面逻辑等公共能力可以通过 `ToolsNode` 与 Middleware 集中配置，避免散落在每个工具内部：

```mermaid
flowchart LR
    TC["Tool Calls"] --> TN["ToolsNode"]
    subgraph Pipeline["统一执行流程示意"]
        Pre["执行前 Middleware"] --> Args["参数处理"]
        Args --> Exec["工具执行"]
        Exec --> Post["执行后 Middleware"]
    end
    TN --> Pre
    Post --> TM["Tool Messages"]
```

### 3. 作为 Orchestration 中的 Node 衔接编排

`ChatModel.Generate` 输出 `*schema.Message`，`ToolsNode.Invoke` 恰好接收 `*schema.Message` 并输出 `[]*schema.Message`，可直接通过 `AddToolsNode` 接入 Chain / Graph 编排：

```mermaid
flowchart TD
    Hist["消息历史 []*schema.Message"] --> CM["ChatModel"]
    CM --> AM["Assistant Message *schema.Message"]
    AM --> Dec{"存在 ToolCalls？"}
    Dec -->|是| TN["ToolsNode"]
    TN --> TM["Tool Messages []*schema.Message"]
    TM --> Merge["合并消息历史"]
    Merge --> CM
    Dec -->|否| Final["最终回答"]
```

> **重要边界**：`ToolsNode` 只负责执行并返回 Tool Messages，**消息历史的维护仍需由外层程序或编排逻辑负责**（这也正是 `lab01` 要验证的核心问题）。

---

## 五、Q5：为什么 `ToolsNode.Invoke()` 输入是一条 Message，输出却是 Message 切片？

因为**一条 Assistant Message 中可以包含多个 `ToolCall`**。

例如用户同时询问「北京和上海今天的天气」，模型可能返回一条包含两个 `tool_calls`（`call_001`、`call_002`）的 Assistant Message：

```json
{
    "role": "assistant",
    "tool_calls": [
        {
            "id": "call_001",
            "function": { "name": "get_weather", "arguments": "{\"city\":\"北京\"}" }
        },
        {
            "id": "call_002",
            "function": { "name": "get_weather", "arguments": "{\"city\":\"上海\"}" }
        }
    ]
}
```

两个调用均正常完成时，`ToolsNode` 返回两条 Tool Message，各自通过 `tool_call_id` 与对应请求建立归属关系：

```json
[
    { "role": "tool", "tool_call_id": "call_001", "content": "北京天气查询结果" },
    { "role": "tool", "tool_call_id": "call_002", "content": "上海天气查询结果" }
]
```

> 这也解释了为什么即使两次调用的是**同一个工具**，仍然需要不同的 `ToolCall ID`。

---

## 六、知识总览卡片（Tool & ToolsNode）

```mermaid
flowchart TD
    TS["Tool System"] --> TI["Tool 接口"]
    TS --> IT["InferTool"]
    TS --> TN["ToolsNode"]

    TI --> Base["BaseTool（Info）"]
    TI --> Inv["InvokableTool（InvokableRun）"]
    TI --> Str["StreamableTool（StreamableRun）"]

    IT --> IT1["从普通 Go 函数创建工具"]
    IT --> IT2["自动推导参数 Schema"]
    IT --> IT3["封装参数转换与函数调用"]

    TN --> TN1["工具注册与查找"]
    TN --> TN2["执行多个 ToolCall"]
    TN --> TN3["构造 Tool Messages"]
    TN --> TN4["执行策略与 Middleware"]
    TN --> TN5["参与 Graph 编排"]
```

### 核心要点

- `BaseTool` 通过 `Info` 提供工具描述，`InvokableTool` 和 `StreamableTool` 分别扩展完整返回与流式返回执行能力。
- `InferTool` 将普通 Go 函数封装为 `InvokableTool`，自动推导参数 Schema 并处理 JSON 参数反序列化。
- `Tool` 提供具体业务能力，`ToolsNode` 负责统一管理与执行工具调用请求。
- `ToolsNode` 接收包含 `ToolCalls` 的 Assistant Message，按名查找执行并关联 `ToolCall ID`，返回 Tool Message 切片。
- `ToolsNode` 提供执行策略、Middleware 等扩展能力，并可作为节点直接参与 Chain / Graph 编排。

---

## 七、Phase 2.0 导读进度与下一步

| 学习内容 | 状态 |
| --- | --- |
| Eino 概述与核心模块 | ✅ 已完成导读 |
| Component 与 Orchestration | ✅ 已完成导读 |
| Streaming 与 ReAct 的区别 | ✅ 已完成导读 |
| ChatModel | ✅ 已完成导读 |
| Tool 与 ToolsNode | ✅ 已完成导读 |
| Chain / Graph 深入学习 | 后续结合实验 |
| **Lab 01** | **现在开始实践** |

> 阶段节奏：先建立必要的知识框架，再回到 `lab01/main.go` 通过真实运行验证理解、暴露偏差，随后有针对性地补充文档。
