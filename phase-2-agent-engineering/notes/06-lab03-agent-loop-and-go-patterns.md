# 06 · Lab 03 复盘：手写完整 Agent Loop、职责边界与 Go 核心语法对照

> 记录 Lab 03（使用 Eino 基础组件手写完整 Agent Loop）的实验复盘、核心职责边界纠偏，以及结合 `lab03/main.go` 梳理的 Go 核心语法（前端 TypeScript 视角对照），为 Lab 04 框架接管 Agent Loop 做好铺垫。

---

## 一、Lab 03 核心代码与职责视角

整个 Lab 03 最值得记住的核心逻辑，是 `lab03/main.go` 中 `runLoop` 的十几行循环（省略日志与错误处理）：

```go
for round := 1; round <= maxModelCalls; round++ {
    msg, err := bound.Generate(ctx, history)
    history = append(history, msg)
    if len(msg.ToolCalls) == 0 {
        return nil
    }
    results, err := node.Invoke(ctx, msg)
    history = append(history, results...)
}
```

按职责展开，这段代码完整呈现了一个基础工具调用型 Agent 的运行闭环：

```mermaid
flowchart TD
    A["Runtime：准备 History"] --> B["ChatModel.Generate：发起模型请求"]
    B --> C["LLM：决定行动并生成参数"]
    C --> D["Runtime：保存 Assistant Message"]
    D --> E{"Runtime：是否存在 ToolCalls？"}
    E -->|否| F["返回最终回答（正常终止）"]
    E -->|是| G["ToolsNode.Invoke：路由并调度工具"]
    G --> H["Tool：执行业务函数"]
    H --> I["Runtime：保存 Tool Messages"]
    I --> J{"Runtime：是否还有执行预算？"}
    J -->|是| A
    J -->|否| K["强制终止（max_model_calls）"]
```

> **阅读任何 Agent 框架时的三个核心问题**（比记住具体 API 更重要）：
> 1. **Decision**：谁负责决策？
> 2. **Execution**：谁负责执行？
> 3. **Control**：谁负责控制整个运行过程？

---

## 二、Observation 如何驱动下一步行动（`id := rand.Text()` 的设计价值）

`lab03/main.go` 中每次运行都会随机生成构建 ID：

```go
id := rand.Text()
```

实际运行过程中：
- 第 1 轮工具返回 Observation：`build_id=NGMA2MVPXMK3SGPC5HRZKEMCMF`
- 第 2 轮模型自主生成调用参数：`{"build_id": "NGMA2MVPXMK3SGPC5HRZKEMCMF"}`

关键观察在于：`runLoop` 中**没有任何业务提取或顺序控制代码**（既没有 `extractBuildID(results)`，也没有 `if round == 1 { getLatestBuild() }`）。

```mermaid
sequenceDiagram
    participant Runtime
    participant LLM
    participant GL as get_latest_build
    participant GA as get_build_artifact

    Runtime->>LLM: 用户需求（查询 demo-app 最新产物）
    LLM-->>Runtime: 请求调用 get_latest_build（demo-app）
    Runtime->>GL: 执行查询（demo-app）
    GL-->>Runtime: 返回随机生成的 build_id
    Runtime->>LLM: 发送包含 build_id 的历史消息
    LLM-->>Runtime: 自主生成携带该 build_id 的新 ToolCall
    Runtime->>GA: 执行查询（build_id）
    GA-->>Runtime: 返回 artifact_name
    Runtime->>LLM: 发送包含产物名称的历史消息
    LLM-->>Runtime: 返回最终回答
```

> **核心能力**：模型能够阅读历史消息中的 **Observation**，自主决定下一步调用哪个工具并生成具体参数；而 **Runtime 根本不需要理解 `build_id` 的业务含义**，只需要忠实地维护 `history` 与执行循环。

---

## 三、Lab 03 暴露的理解偏差与重点纠偏

以下 4 项在 Lab 03 中经过讲解补充，需在 Lab 04 中通过知识迁移继续验证巩固。

### 1. Schema（`InferTool`） vs Arguments（LLM）

- **曾出现的偏差**：把「生成工具调用参数」归因给 `InferTool`。
- **准确区分**：

| 概念 | 由谁产生 | 具体是什么 | 示例 |
| --- | --- | --- | --- |
| **参数 Schema（`ToolInfo`）** | `utils.InferTool`（代码定义阶段） | 工具的“空表格/说明书”，描述需要哪些字段和类型 | `{"project_name": {"type": "string"}}` |
| **具体 Arguments（`ToolCall.Function.Arguments`）** | **LLM**（运行时推理阶段） | 模型根据上下文和 Observation 填好的“具体参数值” | `{"project_name": "demo-app"}` |

### 2. 维护 `history` 的是 Runtime，而不是 `Message`

- **曾出现的偏差**：把「维护 `history`」归因给 `Message`。
- **准确区分**：
  - `schema.Message` 只是**数据结构**（一条消息记录本身，不会自己往数组里追加）。
  - 真正负责创建切片、追加 Assistant Message、回填 Tool Messages、并在下一轮传给模型的，是 **Runtime（即 `runLoop` 中的 `history = append(...)`）**。

### 3. Assistant Message 与 Tool Message 的语义

| 消息角色 | 由谁产生 | 代表的语义 | 在循环中的作用 |
| --- | --- | --- | --- |
| **Assistant Message** | LLM（经 `ChatModel.Generate` 返回） | 模型的**决策与请求**（要么是最终回答，要么携带 `ToolCalls` 列表） | 必须先追加到 `history`，记录“模型提过哪些请求” |
| **Tool Message** | ToolsNode 执行工具后构造 | 工具执行产生的 **Observation（事实结果）**，通过 `ToolCallID` 与请求一一对应 | 回填到 `history`，成为下一轮模型推理的新证据 |

### 4. 模型、Runtime 与 Eino 组件的职责边界速查

| 环节 | 归属角色 | 在 Lab 03 中的具体落点 |
| --- | --- | --- |
| 决定调什么工具、填什么具体参数 | **LLM（Decision）** | `bound.Generate(ctx, history)` 的返回结果 |
| 把工具说明书发给模型、接收响应 | **ChatModel 组件** | `chat.WithTools(infos)` + `bound.Generate(...)` |
| 推导 Schema、把 Go 函数适配为标准工具 | **Tool 封装工具** | `utils.InferTool(...)` |
| 按名称路由、反序列化参数、执行工具并构造 Tool Messages | **ToolsNode（Execution）** | `node.Invoke(ctx, msg)` |
| 维护 `history`、判断终止条件、控制循环与预算上限 | **Runtime（Control）** | `runLoop` 中的 `for` 循环、`if len(msg.ToolCalls) == 0`、`append`、`maxModelCalls` |

---

## 四、Go 核心语法对照（前端 TS 视角，基于 `lab03/main.go`）

### 1. 内联匿名函数与闭包（最初的 `buildTools` 写法）

最初 `buildTools()` 将两个工具的执行函数直接内联写在 `utils.InferTool` 的第三个参数中：
- **原因**：`InferTool` 规定第三个参数的签名必须是 `func(ctx, in) (string, error)`，无法多传参数把局部变量 `latest` / `artifacts` 传进去；写成内联匿名函数，可以直接利用**闭包**捕获外层局部变量，避免污染全局变量。
- **等价 TS**：就是把箭头函数 `(_ctx, input) => { ... }` 直接作为回调函数传给 `inferTool("name", "desc", fn)`。

### 2. 提取为 `struct` + 方法（`buildStore` 重构）

为了提升可读性，将 `buildTools` 中的共享数据与两个工具函数重构为 `buildStore`：

```go
type buildStore struct {
    latest    map[string]string
    artifacts map[string]string
}

func (s *buildStore) getLatestBuild(_ context.Context, in *ProjectInput) (string, error) {
    ...
}

func (s *buildStore) getBuildArtifact(_ context.Context, in *BuildInput) (string, error) {
    ...
}
```

- **为什么 Go 没有 `class { ... }`？**
  - Go 将数据（`struct`）和方法拆开写，本质上非常像 **ES5 的 `prototype` 挂载**：
    ```js
    function BuildStore(latest, artifacts) {
      this.latest = latest
      this.artifacts = artifacts
    }
    BuildStore.prototype.getLatestBuild = function (_ctx, input) { ... }
    ```
  - 方法名左边的 `(s *buildStore)` 称为 **Receiver（接收者）**，等价于 TS 的 `this`（或 Python 的 `self`）；`store.getLatestBuild(ctx, in)` 底层等价于 `getLatestBuild(store, ctx, in)`。
- **方法值自动绑定 `this`**：
  - 将 `store.getLatestBuild` 传给 `utils.InferTool` 时，Go 会**自动绑定接收者 `store`**，不像 JS 那样需要 `store.getLatestBuild.bind(store)` 防止 `this` 丢失。

### 3. 为什么 Go 的函数/方法可以跨文件且不用 `import`？

这是阅读公司真实 Go 项目时与 JS/TS 差异最大的模块机制：

| 对比维度 | JS / TS（ES Module） | Go（Package） |
| --- | --- | --- |
| **最小模块单位** | **单个文件**（1 file = 1 module） | **单个文件夹**（1 folder = 1 package） |
| **同目录文件互调** | 必须 `export` + `import` | **无需 `import`**，直接互相访问 |
| **私有权限边界** | 文件/类内部 | **包（文件夹）内部**（小写字母开头的字段/方法同包共享） |
| **一个类型拆到多文件** | `class {}` 很难拆 | **天生支持**（如 `store.go` 定义 struct，`store_query.go` 挂查询方法） |

> **读公司 Go 项目的一键心智转换**：同一个文件夹下 `package xxx` 相同的多个 `.go` 文件，在编译器眼里就是**拼在一起的一个大文件**；拆文件只是为了按职责方便人类阅读，只有跨文件夹（跨 package）才需要 `import` 且只能访问首字母大写的公开符号。

### 4. 结构体实例化与 Map 的两个易错细节

```go
id := rand.Text()
store := &buildStore{
    latest:    map[string]string{"demo-app": id},
    artifacts: map[string]string{id: "demo-app-linux-arm64.tar.gz"},
}
```

1. **实例化与共享变量**：
   - `&buildStore{...}` 相当于 TS 的 `new BuildStore(...)`（`&` 表示取新实例的指针/引用）。
   - 先用 `id := rand.Text()` 生成一次并保存，确保 `latest` 和 `artifacts` 两张表使用的是**同一个**随机 `id`。
2. **Go Map 的变量 Key vs JS 计算属性**：
   - Go 字符串必须带双引号，不带引号的 `id` 自动被视为变量，因此 `map[string]string{id: "..."}` 等价于 JS 的 `{ [id]: "..." }`（不需要加方括号）。
3. **Map 的 `comma ok` 查存在性**：
   - `buildID, ok := s.latest[in.ProjectName]`
   - Go 查不存在的 map key 不会报错，而是静默返回空串 `""`；用双返回值接收 `ok`（布尔值）可以准确区分「key 不存在」与「值为空串」（等价于 JS/Python 的 `key in obj`）。

---

## 五、Lab 03 掌握度记录与 Lab 04 预习清单

### Lab 03 掌握情况

| 知识点 | 当前评价 |
| --- | :---: |
| 预测完整 Agent Loop 执行过程 | ✅ 独立掌握 |
| 预测消息历史长度变化 | ✅ 独立掌握 |
| 理解多次 `Generate` 的必要性 | ✅ 独立掌握 |
| 理解正常终止与预算强制终止 | ✅ 独立掌握 |
| Assistant 与 Tool Message 的语义 | 🟡 基本掌握（待巩固） |
| Observation 如何转化为下一次调用参数 | 🟡 经讲解（待巩固） |
| Schema 与 Arguments 的区别 | 🟡 经讲解（待巩固） |
| 模型、Runtime、组件的职责划分 | 🟡 经讲解（待巩固） |

### 下一步：Lab 04（框架如何接管 Agent Loop）

Lab 04 将保留 Lab 03 完全相同的业务场景、工具与用户请求，只改变一个条件：**将手写的 `runLoop` 替换为框架提供的 Agent**。重点对照以下 7 项映射关系：

| Lab 03 手写逻辑 | Lab 04 需要寻找的对应机制 |
| --- | --- |
| `for` 循环 | 框架在哪里控制循环？ |
| `bound.Generate` | 谁负责发起模型请求？ |
| `node.Invoke` | 谁负责执行工具？ |
| `append(history, msg)` | 谁负责保存模型消息？ |
| `append(history, results...)` | 谁负责回填 Observation？ |
| `len(msg.ToolCalls) == 0` | 框架如何判断结束？ |
| `maxModelCalls` | 框架如何限制执行？ |

> **Lab 04 前置文档导读方向**（先明确二者在 Eino 架构中的定位，再决定 Lab 04 选用哪一个）：
> - [ReAct Agent 使用手册](https://www.cloudwego.io/zh/docs/eino/core_modules/flow_integration_components/react_agent_manual/)
> - [ADK · ChatModelAgent](https://www.cloudwego.io/zh/docs/eino/core_modules/eino_adk/agent_implementation/chat_model/)
