# 08 · Lab 05 实践笔记：Graph 编排、确定性控制与校验边界

> 对应实验代码：[lab05/main.go](../lab05/main.go) ｜ [lab05/graph.go](../lab05/graph.go) ｜ 验收记录：[PROGRESS.md](../tutorial/PROGRESS.md)
> 本次实验在 ReAct Agent 外层引入 Graph 编排与程序校验节点，核心追问：**如何通过程序结构，保证模型无法跳过必要的业务校验？**

---

## 一、架构转折：从“运行 Agent”到“控制包含 Agent 的系统”

Lab 03 → Lab 04 → Lab 05 体现了 Agent 系统设计的三个递进阶段：

| 实验 | 实现方式 | 解决的核心问题 |
| --- | --- | --- |
| Lab 03 | 手写 Agent Loop | Agent 是如何运行的？ |
| Lab 04 | 框架封装 Agent Loop | 如何利用框架运行 Agent？ |
| Lab 05 | Graph 编排 Agent | **如何控制 Agent 的行为与结果？** |

在 Lab 05 中，ReAct Agent 不再掌控整个程序入口，而是退居为外层 Graph 中 `query` 节点内部的一个组件——**一个 Agent 可以作为更大工作流中的普通节点使用**。

```mermaid
flowchart TD
    START(["START"]) --> Q

    subgraph Q["query · ReAct Agent（内层自主决策）"]
        M["ChatModel"] --> T{"是否调用工具？"}
        T -->|是| TOOL["ToolsNode"]
        TOOL --> M
        T -->|否| F["候选产物名"]
    end

    Q --> V["validate · 确定性校验"]
    V --> R{"route · OK？"}
    R -->|true| A["accept"]
    R -->|false| B["reject"]
    A --> END1(["END"])
    B --> END1

    style Q fill:#dbeafe,stroke:#2563eb,color:#172554
    style V fill:#fef3c7,stroke:#d97706,color:#78350f
    style A fill:#dcfce7,stroke:#16a34a,color:#14532d
    style B fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
```

### 双层控制逻辑对照

| 维度 | 内层 ReAct Agent（`query`） | 外层 Graph |
| --- | --- | --- |
| **决策依据** | 模型推理与 Observation | 开发者定义的确定性规则 |
| **执行路径** | 运行时动态选择 | 由图结构与分支条件固定控制 |
| **工具调用次数** | 模型按需发起（受 `MaxStep` 约束） | 不直接干预 |
| **最终业务状态** | 仅输出候选答案，无权宣告成功 | 依据 `validate` 结果决定 `accept` / `reject` |
| **核心价值** | 灵活性 | 可控性 |

> **核心架构思想**：一个系统可以在局部允许模型自主决策，同时在整体流程上保持确定性控制。

---

## 二、核心代码、Eino API 与真实运行证据

### 1. Graph 构建核心逻辑（`lab05/graph.go`）

```go
g := compose.NewGraph[string, result]()
g.AddLambdaNode("query", compose.InvokableLambda(query))
g.AddLambdaNode("validate", compose.InvokableLambda(validate))
g.AddLambdaNode("accept", compose.InvokableLambda(accept))
g.AddLambdaNode("reject", compose.InvokableLambda(reject))

g.AddEdge(compose.START, "query")
g.AddEdge("query", "validate")
branch := compose.NewGraphBranch(route, map[string]bool{"accept": true, "reject": true})
g.AddBranch("validate", branch)
g.AddEdge("accept", compose.END)
g.AddEdge("reject", compose.END)

flow, err := g.Compile(ctx)
result, err := flow.Invoke(ctx, question)
```

| Eino API | 职责（掌握到能读懂和审查即可） |
| --- | --- |
| `compose.NewGraph[In, Out]()` | 声明工作流的输入、输出类型 |
| `AddLambdaNode` / `InvokableLambda` | 将普通 Go 函数包装并注册为节点 |
| `AddEdge` | 定义节点间的固定执行路径 |
| `AddBranch` / `NewGraphBranch` | 定义基于条件的动态分支路由 |
| `Compile` / `Invoke` | 将图定义编译为可执行工作流并触发运行 |

### 2. 真实运行证据（成功分支）

运行命令：`go run -mod=readonly ./lab05`，程序退出码 `0`：

```text
execute get_latest_build project_name="demo-app"
execute get_build_artifact build_id="AYOHU6MFOIIJPMAMR5QJEZCVZE"
query candidate="demo-app-linux-arm64.tar.gz"
validate name="demo-app-linux-arm64.tar.gz" ok=true
node=accept
success=true artifact="demo-app-linux-arm64.tar.gz" reason=""
```

### 3. 失败分支推演与 Go 语法纠偏（代码推断，未实测）

针对假设的错误候选输出（`demo-app-linux-amd64.tar.gz`），观察 `reject` 函数：

```go
func reject(_ context.Context, _ check) (result, error) {
    fmt.Println("node=reject")
    return result{
        Reason: "回答与预期产物文件名不一致",
    }, nil
}
```

| 观察指标 | 情况 A（正确产物名，实测） | 情况 B（错误产物名，代码推断） |
| --- | --- | --- |
| `validate.OK` | `true` | `false` |
| `route` 选择 | `accept` | `reject` |
| `result.Success` | `true` | `false`（`bool` 零值） |
| `result.Artifact` | `"demo-app-linux-arm64.tar.gz"` | `""`（`string` 零值，非错误候选名） |
| Go `error` | `nil` | `nil`（正常完成拒绝流程，非执行异常） |

> **Go 语法备忘**：结构体中未显式赋值的字段自动取对应类型的**零值**（`bool` → `false`、`string` → `""`、`int` → `0`）；返回 `nil` 表示函数按预期执行完毕，没有发生运行时错误。

---

## 三、两个核心工程原则

### 1. 执行成功 ≠ 业务成功

程序正常退出（`err == nil`、退出码 `0`）并不代表 Agent 完成了业务目标，必须将系统状态拆为三类：

| 场景 | Go `error` | `result.Success` | 语义 |
| --- | --- | --- | --- |
| 产物名称匹配 | `nil` | `true` | 正常完成且**业务成功** |
| 产物名称不匹配 | `nil` | `false` | 正常完成拒绝流程，**业务失败** |
| 模型超时 / 网络报错 | 非 `nil` | 无有效结果 | **执行异常**（提前退出） |

> **评测警示**：在 Agent Evaluation 中，绝不能把「程序退出码为 0 / 无报错」等同于「任务成功」，否则会把「正常拒绝」错误计入成功率。

### 2. Prompt 约束 vs Graph 程序约束

| 对比维度 | Prompt 要求模型自检 | Graph 程序校验（`AddEdge` + `AddBranch`） |
| --- | --- | --- |
| 谁负责落实校验 | 模型 | 程序 |
| 模型能否跳过校验 | 可能 | **无法绕过**（只要 `query` 正常返回，必经 `validate`） |
| 错误结果能否被独立拦截 | 缺乏独立保障 | 可以 |
| 保障来源 | 模型遵循指令的概率 | 确定性的程序执行结构 |

**推荐的职责划分**：
- **交给 LLM**：理解自然语言需求、根据上下文选择查询工具、生成候选方案、编写/修复代码。
- **交给程序**：权限检查、参数合法性校验、金额/预算上限、强制审批、单元测试判定、可确定验证的业务准入规则。

---

## 四、深度思考：为什么一定要用 Graph？（与实际场景映射）

### 1. 区分“确定性控制”与“Graph”

对于 Lab 05 这样简单的线性校验，用普通 Go `if/else` 同样能保证模型无法跳过校验，且代码更简洁：

```go
answer, err := agent.Generate(ctx, messages)
if err != nil {
    return result{}, err
}
name := strings.TrimSpace(answer.Content)
if name != expectedArtifact {
    return result{Reason: "回答与预期产物文件名不一致"}, nil
}
return result{Success: true, Artifact: name}, nil
```

- **确定性控制**来自程序逻辑本身，而非 Graph 独有。
- **Graph 的真正价值**体现在工作流变复杂时——当出现**校验失败重试环、条件人工审核、多分支合流、统一状态管理与执行观测**时，Graph 能将控制流显式化、模块化。工程设计中应按复杂度决定是否引入 Graph，而不是为了用框架而用框架。

### 2. 与实际工程及评测体系的映射

- **AI-DLC 智能研发助手**：技术设计、编码、修复交给 Agent 节点；单元测试是否通过、最多修复几次、是否允许交付由程序节点与边/分支强控制。
- **Harbor 评测体系**：

| Lab 05 组件 | Harbor 评测对应概念 |
| --- | --- |
| `query`（ReAct Agent） | Agent 执行任务 |
| `answer.Content` | Agent 产出的交付物 |
| `validate` | Verifier |
| `expectedArtifact` | 预期结果 / 验收标准 |
| `result.Success` | 二元任务成功判定（`reward`） |

---

## 五、评测视角：Outcome vs Process 与 Verifier 自身可靠性

观察 `lab05/main.go` 和 `lab05/graph.go` 的实现，工具数据源（`buildStore`）与校验器预期值（`validate`）共享了同一个常量 `expectedArtifact`：

| 场景 | 当前校验器结果 | 暴露的局限 |
| --- | --- | --- |
| 模型没调工具，碰巧猜对文件名 | **通过** | 只验结果，不验过程（无法区分“查出来的”与“猜出来的”） |
| 模型答对了文件名，但多加了 Markdown 反引号 | **拒绝** | 校验器对输出格式过度脆弱 |
| `expectedArtifact` 本身配置错，工具也返回同值 | **通过** | 校验器与数据源耦合，缺乏独立真值校验 |

由此引出 Agent Evaluation 中的两个关键概念：
1. **Outcome Evaluation（结果评测）** vs **Process Evaluation（过程评测）**：最终答案匹配不等于执行过程合规。
2. **Verifier 可信度**：不仅要为 Agent 设计确定性 Verifier，还必须审视 Verifier 自身是否存在漏判、误判或与被测环境耦合的问题。

### 面向未来研究的候选问题

1. 如何检测并量化 Agent「结果正确但执行过程错误」的比例？
2. 确定性校验节点在多大程度上提升任务可靠性？带来的额外延迟与成本如何权衡？
3. 在评测报告中如何规范拆解执行异常、业务拒绝与业务成功三类指标？

---

## 六、掌握度记录与下一步衔接

### Lab 05 掌握情况（与 `PROGRESS.md` 一致）

| 验收项 | 状态 | 备注 |
| --- | :---: | --- |
| Graph 结构与成功/失败路径还原 | ✅ 独立掌握 | 准确画出路径并定位 `query` 中的 ReAct Agent |
| 校验条件（`OK`）与分支选择（`accept`/`reject`） | ✅ 独立掌握 | 情况 A/B 分支走向均预测正确 |
| ReAct Agent 作为工作流节点的架构定位 | ✅ 独立掌握 | 理解双层控制关系 |
| Prompt 约束与 Graph 程序约束的可跳过性差异 | 🔵 讲解补充 | 需作为核心设计原则牢记 |
| 执行成功（`err == nil`）与业务成功（`Success == true`）区分 | 🔵 讲解补充 | 含 Go 结构体零值语义 |
| Outcome vs Process Evaluation 与 Verifier 局限 | 🔵 扩展引入 | 后续在 Lab 07～09 及 Phase 3 深化 |

### 下一步：Lab 06 · State 与 Context

Lab 05 的代码中已经埋下了下一个核心问题：`expectedArtifact` 在程序启动时就已经存在。
- 为什么程序知道正确答案，模型却仍需调用工具？
- 保存在程序/Graph State 里的数据，模型是否默认可见？
- 如何让某些数据参与程序决策，同时避免它们泄露进模型上下文？

**Lab 05 解决了「谁拥有控制权」，Lab 06 将解决「谁能够看到哪些信息」。**
