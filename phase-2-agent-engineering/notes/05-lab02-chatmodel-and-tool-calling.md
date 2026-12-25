# 05 · Lab 02 实践笔记：真实 ChatModel 接入与工具调用边界

> 对应实验代码：[lab02/main.go](../lab02/main.go) ｜ 验收记录：[PROGRESS.md](../tutorial/PROGRESS.md)
> 本次实验首次接入真实 `ChatModel`（OpenAI 兼容接口），观察 `WithTools`、`Generate`、`ToolsNode.Invoke` 三个阶段中工具描述与实际执行的职责边界。

---

## 一、核心代码与组件协作全景

`lab02/main.go` 中最核心的设计在于：用 `utils.InferTool` 创建出一个工具对象 `dict` 后，代码分出**两条路径**，分别服务 `ToolsNode` 和 `ChatModel`：

```go
dict, err := utils.InferTool("lookup", "从本地术语表查询英文术语的中文释义", lookup)

// 路径 1：交给 ToolsNode（持有可执行工具）
node, err := compose.NewToolNode(ctx, &compose.ToolsNodeConfig{
    Tools: []tool.BaseTool{dict},
})

// 路径 2：取出 ToolInfo 绑定给 ChatModel（只传工具描述）
info, err := dict.Info(ctx)
bound, err := chat.WithTools([]*schema.ToolInfo{info})

// 真实模型生成 ToolCall -> ToolsNode 执行本地工具
msg, err := bound.Generate(ctx, history)
results, err := node.Invoke(ctx, msg)
```

```mermaid
flowchart TD
    A["普通函数 lookup"] --> B["utils.InferTool"]
    B --> C["工具对象 dict"]

    C --> D["dict.Info"]
    D --> E["ToolInfo（名称、描述、参数定义）"]
    E --> F["ChatModel.WithTools"]

    C --> G["ToolsNode（持有可执行工具）"]

    F --> H["Generate"]
    H --> I["Assistant Message（包含 ToolCall）"]

    I --> J["ToolsNode.Invoke"]
    G --> J

    J --> K["执行 lookup"]
    K --> L["Tool Message"]

    style C fill:#fff3cd,stroke:#e0a800
    style F fill:#dbeafe,stroke:#2563eb
    style G fill:#dcfce7,stroke:#16a34a
```

---

## 二、真实运行证据与核心结论

运行命令：`go run -mod=readonly ./lab02`
固定输入：`请调用 lookup 查询本地术语表中 trace 的意思。`

| 观察点 | 预测 `executions` | 实测 `executions` | 本次观察 |
| --- | ---: | ---: | --- |
| `WithTools` 后 | 0 | 0 | 仅绑定工具描述，未进入 `lookup` |
| `Generate` 后 | 0 | 0 | Assistant 文本为空，返回 1 个 `lookup` 请求，参数 `{"word": "trace"}` |
| `Invoke` 后 | 1 | 1 | 实际执行 `lookup`，返回 1 条 Tool 消息（内容“执行轨迹”），`ToolCallID` 与请求 ID 一致 |

### 核心结论

1. **`WithTools` 与 `Generate` 都不会执行本地工具**：计数器位于 `lookup` 内部，前两步实测均为 `0`；模型生成的只是结构化的调用请求（`ToolCall`）。
2. **`ToolsNode.Invoke` 才是真正执行本地工具的环节**：执行后 `executions` 变为 `1`，并将返回值封装为带对应 `ToolCallID` 的 Tool Message。
3. **与 Phase 1 的底层机制完全一致**：`ToolCall` 的核心字段依然是 `ID`、`Name`、`Arguments`，只是换成了 Go + Eino 的 API 表达。

---

## 三、核心追问厘清：`InferTool` 与 `Info` 为什么分开？

> 疑问：如果 `dict.Info` 是在提取 Schema，那 `utils.InferTool` 是在做什么？为什么要分成两步？

### 1. 用 Python 类比理解分工

```python
class Tool:
    def __init__(self, name, description, func):
        self.func = func
        # 创建时推导并保存工具描述
        self.tool_info = {
            "name": name,
            "description": description,
            "parameters": infer_schema(func)
        }

    def info(self):
        return self.tool_info

    def invoke(self, arguments):
        args = json.loads(arguments)
        return self.func(**args)
```

| Eino 方法 | 职责 | 对应 Python |
| --- | --- | --- |
| `utils.InferTool` | **生成并保存**：创建工具对象、根据输入类型推导参数定义并封装执行逻辑 | `Tool(...)` |
| `dict.Info(ctx)` | **读取**：取出已保存的工具描述（`*schema.ToolInfo`） | `dict_tool.info()` |
| `dict.InvokableRun(...)` | **执行**：解析 JSON 参数并调用实际业务函数 | `dict_tool.invoke(...)` |

> **概念纠偏**：`*schema.ToolInfo` 只包含元数据（名称、描述、参数定义），**不包含**函数体和返回值结构，仅凭 `ToolInfo` 无法执行本地查询。

### 2. 为什么要将它们分开？

因为同一个工具对象需要服务于两个不同组件：

- **`ChatModel`** 只需要知道工具描述（`ToolInfo`），用来决定调用哪个工具、生成什么参数。
- **`ToolsNode`** 需要持有可执行对象（`tool.BaseTool`），用来在收到 `ToolCall` 时真正执行函数。

把「创建工具」「读取描述」「执行工具」拆开后，Phase 1 中分散维护的 `tools`（Schema）和 `tool_map`（函数映射）就可以统一来自同一个工具对象，避免定义漂移。

---

## 四、Lab 01 → Lab 02 → Lab 03 演进对照

### Lab 01（工具执行与回填边界）

```mermaid
flowchart LR
    A["手动构造 ToolCall"] --> B["ToolsNode"]
    B --> C["Tool Message"]
    C --> D["更新 History"]
```

### Lab 02（真实模型与单次工具调用）

```mermaid
flowchart LR
    A["用户输入"] --> B["真实 ChatModel"]
    B --> C["ToolCall"]
    C --> D["ToolsNode"]
    D --> E["Tool Message"]
```

> 注：Lab 02 在打印工具执行结果后即结束，尚未将 Assistant Message 和 Tool Message 追加回 `history`，也尚未发起下一轮 `Generate`。

### Lab 03（下一步：手写完整 Agent Loop）

```mermaid
flowchart TD
    A["用户输入"] --> B["History"]
    B --> C["ChatModel.Generate"]
    C --> D["保存 Assistant Message"]
    D --> E{"存在 ToolCalls？"}

    E -->|是| F["ToolsNode.Invoke"]
    F --> G["保存 Tool Messages"]
    G --> B

    E -->|否| H["Final Answer"]

    style G fill:#fff3cd,stroke:#e0a800
    style E fill:#fff3cd,stroke:#e0a800
```

Lab 03 的核心目标：在不引入 Eino ReAct Agent / Graph 的前提下，手写完整循环，明确**使用基础组件时，开发者自己的 Runtime 仍需承担哪些职责**，为 Lab 04 对照 Eino 封装的 ReAct Agent 做好铺垫。
