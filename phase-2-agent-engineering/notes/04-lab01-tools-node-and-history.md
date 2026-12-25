# 04 · Lab 01 实践笔记：ToolsNode 执行与消息历史边界

> 对应实验代码：[lab01/main.go](../lab01/main.go) ｜ 验收记录：[PROGRESS.md](../tutorial/PROGRESS.md)
> 本次实验使用固定 Assistant 消息与本地只读字典（无真实模型请求），聚焦观察 **ToolsNode 执行** 与 **消息历史（Observation 回填）** 的边界。

---

## 一、核心代码五步主线

`lab01/main.go` 只有几十行，核心链路拆解为五步：

1. **普通 Go 函数封装为 Eino Tool**
   ```go
   dict, err := utils.InferTool("lookup", "查询术语", lookup)
   ```
2. **创建工具执行节点（ToolsNode）**
   ```go
   node, err := compose.NewToolNode(ctx, &compose.ToolsNodeConfig{
       Tools: []tool.BaseTool{dict},
   })
   ```
3. **构造模型的工具调用请求（Assistant Message）**
   ```go
   msg := schema.AssistantMessage("", calls)
   ```
4. **执行工具调用**
   ```go
   results, err := node.Invoke(ctx, msg)
   ```
5. **将工具结果回填到消息历史**
   ```go
   history = append(history, results...)
   ```

### 执行流程全景

```mermaid
flowchart TD
    A["普通 Go 函数 lookup"] --> B["utils.InferTool"]
    B --> C["Tool（InvokableTool）"]
    C --> D["compose.NewToolNode"]

    E["模拟模型返回"] --> F["Assistant Message（含 ToolCalls）"]
    F --> G["ToolsNode.Invoke"]
    D --> G

    G --> H["执行具体工具"]
    H --> I["Tool Messages（[]*schema.Message）"]
    I --> J["append 追加到 history"]
    J --> K["准备下一轮模型输入"]

    style G fill:#dbeafe,stroke:#2563eb
    style J fill:#d4edda,stroke:#28a745
```

---

## 二、实验证据与核心结论

### 两轮真实运行证据

按 `node.Invoke` 前、`node.Invoke` 返回后、`append` 后的顺序记录 `history` 长度：

| 运行命令 | ToolCall 数 | `lookup` 进入次数 | 返回的 Tool 消息 | `history` 长度变化 |
| --- | ---: | ---: | --- | --- |
| `go run ./lab01` | 1 | 1 | `A → 执行轨迹` | `2 → 2 → 3` |
| `go run ./lab01 -twice` | 2 | 2 | `A → 执行轨迹`，`B → 执行轨迹` | `2 → 2 → 4` |

### 关键概念厘清

1. **工具执行成功 ≠ 结果已进入模型上下文**
   - `node.Invoke(ctx, msg)` 只负责执行工具并返回 `results`（Tool Message 切片），**不会**自动修改 `history`（因此 Invoke 返回后 `history` 仍为 `2`）。
   - 必须通过 `history = append(history, results...)` 显式回填，下一轮把 `history` 发给模型时，模型才能看到工具执行结果。

2. **空文本的 Assistant Message 依然占一条历史记录**
   - 即使 `schema.AssistantMessage("", calls)` 的文本内容为空字符串，它承载了模型的 `ToolCalls`，在 `history` 中与 `UserMessage` 一起构成初始长度 `2`。

3. **一条 Assistant Message 可携带多个 ToolCall**
   - `-twice` 模式下，同一条 `AssistantMessage` 里包含 `A`、`B` 两个调用请求，因此初始 `history` 仍为 `2`；`node.Invoke` 返回 2 条 Tool Message，回填后 `history` 变为 `4`。

4. **结果归属（Correlation）靠 `ToolCallID` 关联**
   - 返回的 Tool Message 通过 `r.ToolCallID` 对应请求中的 `ToolCall.ID`（`A`、`B`），据此将每条执行结果归属到对应的调用请求。

5. **区分 Go 的 `ctx` 与模型上下文 `history`**
   - `ctx`（`context.Context`）用于 Go 程序的执行控制（取消、超时、请求作用域传值等）。
   - `history`（`[]*schema.Message`）才是组织并发送给 LLM 的对话上下文。
   - 在多次调用间复用 `ctx`，**不会**自动把工具结果带入下一次模型输入。

6. **关联（Correlation）与去重（Deduplication）是两个独立问题**
   - 第二轮中，同名同参（`lookup("trace")`）、不同 ID（`A`、`B`）的两个调用实际进入了 `lookup` 两次（`executions=2`）。
   - 仅凭这一观察，无法判断 Eino 是否会对**相同 ID** 做去重。

---

## 三、扩展研究列表（暂缓）

- **未验证**：Eino `ToolsNode` 是否存在基于相同 `ToolCall.ID` 的去重机制？
  - 已标记为可选扩展问题，不作为 Lab 01 验收条件，留待后续需要深入框架边界或可靠性研究时再验证。

---

## 四、Phase 2 学习策略调整与后续路线

Lab 01 复盘后，为避免在局部细节上过度发散、确保优先建立完整的 Eino Agent 知识体系，调整 Phase 2 执行策略：

- **已掌握知识不重复教学**：Phase 1 已掌握的 `ToolCall`、Observation 回填、重试、Budget、Guardrails 等机制，重点关注 Eino 框架如何抽象与实现。
- **每个 Lab 设定明确结束条件**：达到核心验收目标即结束，有价值但偏离当前目标的问题记入扩展研究列表。
- **尽快接触完整 Agent**：Lab 02～04 快速推进，把深入精力留给后面的 Graph、State、Trace 与 Reliability。

### Phase 2 实验路线

```mermaid
flowchart TD
    A["Lab 01：Tool 与 ToolsNode（已完成）"] --> B["Lab 02：真实模型与工具调用"]
    B --> C["Lab 03：完整 Agent Loop"]
    C --> D["Lab 04：Eino ReAct Agent"]
    D --> E["Lab 05：Graph 编排"]
    E --> F["Lab 06：State 与 Context"]
    F --> G["Lab 07：Callback 与 Trace"]
    G --> H["Lab 08：异常处理与执行控制"]
    H --> I["Lab 09：综合实践与可靠性实验"]

    style A fill:#d4edda,stroke:#28a745
    style B fill:#fff3cd,stroke:#e0a800
```

| Lab | 主要学习目标 |
| --- | --- |
| 02 | 接入真实 `ChatModel`，完成 `WithTools`、`Generate`、`Invoke`、Observation 回填及最终回答 |
| 03 | 手写 Go + Eino Agent Loop，处理多轮自主工具调用 |
| 04 | 使用 Eino 封装的 ReAct Agent，与手写循环对照 |
| 05 | 理解 Graph 如何表达节点、分支和循环 |
| 06 | 理解框架中的状态与上下文管理 |
| 07 | 理解如何通过 Callback 获取执行轨迹 |
| 08 | 理解框架如何处理失败、重试与执行限制 |
| 09 | 开始面向可靠性的综合实验 |
