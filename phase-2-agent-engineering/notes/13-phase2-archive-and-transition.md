# 13 · Phase 2 整体归档：Agent Engineering 知识地图与 Phase 3 衔接

> 归档日期：2026-12-30 ｜ 验收状态：**PASSED** ｜ 详细验收记录：[PROGRESS.md](../tutorial/PROGRESS.md) ｜ 阶段指南：[PHASE2_GUIDE.md](../tutorial/PHASE2_GUIDE.md)
> 阶段终点回望：*“给定一个已有的工具调用型 Agent，你能读懂一次运行，定位一次失败，提出并验证一处局部修改，并说明证据的局限。”* —— 目标已达成，正式结束 Eino 专项学习，转入 **Phase 3 · Agent Evaluation**。

---

## 一、Phase 2 学习演进全景（Lab 01～09）

整个 Phase 2 历时 9 个递进实验，完成了从「理解底层机制」到「系统控制设计」再到「基于 Trace 的诊断与受控对照实验」的三级跨越：

```mermaid
flowchart TD
    subgraph A["第一阶段：Agent 执行原理（Lab 01～03）"]
        L1["Lab 01 · ToolsNode 与消息回填"] --> L2["Lab 02 · ChatModel 与工具调用边界"]
        L2 --> L3["Lab 03 · 手写完整 Agent Loop"]
    end

    subgraph B["第二阶段：Agent 系统设计（Lab 04～06）"]
        L4["Lab 04 · Eino ReAct Agent 与职责迁移"] --> L5["Lab 05 · Graph 编排与确定性控制"]
        L5 --> L6["Lab 06 · State、Model Context 与可见性"]
    end

    subgraph C["第三阶段：可观测性与可靠性基础（Lab 07～09）"]
        L7["Lab 07 · Execution Trace 与盲故障诊断"] --> L8["Lab 08 · Failure Recovery 与执行预算"]
        L8 --> L9["Lab 09 · 独立诊断、策略设计与对照实验"]
    end

    L3 --> L4
    L6 --> L7
    L9 --> P3["Phase 3 · Agent Evaluation"]

    style A fill:#dcfce7,stroke:#16a34a,color:#14532d
    style B fill:#dcfce7,stroke:#16a34a,color:#14532d
    style C fill:#dcfce7,stroke:#16a34a,color:#14532d
    style P3 fill:#dbeafe,stroke:#2563eb,color:#172554
```

### 全部笔记索引

| 编号 | 笔记文件 | 核心主题 |
| :---: | --- | --- |
| 01～03 | [Eino 概览](01-eino-overview-components-and-orchestration.md) · [ChatModel](02-chatmodel-and-tool-calling.md) · [ToolsNode](03-tool-and-tools-node.md) | Eino 基础组件与前置概念 |
| 04 | [04-lab01-tools-node-and-history.md](04-lab01-tools-node-and-history.md) | 工具执行、结果关联（`ToolCallID`）与历史回填分离 |
| 05 | [05-lab02-chatmodel-and-tool-calling.md](05-lab02-chatmodel-and-tool-calling.md) | 真实模型生成 `ToolCall` 与 `ToolsNode` 执行边界 |
| 06 | [06-lab03-agent-loop-and-go-patterns.md](06-lab03-agent-loop-and-go-patterns.md) | 手写 `runLoop`、Observation 驱动决策与 Go 核心语法 |
| 07 | [07-lab04-react-agent-and-runtime-boundaries.md](07-lab04-react-agent-and-runtime-boundaries.md) | 框架封装职责迁移、两层 `Generate` 与知识分层调整 |
| 08 | [08-lab05-graph-orchestration-and-deterministic-control.md](08-lab05-graph-orchestration-and-deterministic-control.md) | Graph 确定性校验、执行成功 ≠ 业务成功、Verifier 局限 |
| 09 | [09-lab06-state-context-and-visibility.md](09-lab06-state-context-and-visibility.md) | State vs Model Context vs Go `ctx`、三层权限控制 |
| 10 | [10-lab07-execution-trace-and-failure-analysis.md](10-lab07-execution-trace-and-failure-analysis.md) | 结构化 Trace、盲故障诊断、Faithfulness vs Correctness |
| 11 | [11-lab08-failure-recovery-and-execution-control.md](11-lab08-failure-recovery-and-execution-control.md) | 自主设计 Recovery Policy、多维预算、三维恢复评价 |
| 12 | [12-lab09-independent-assessment-and-controlled-experiment.md](12-lab09-independent-assessment-and-controlled-experiment.md) | 独立诊断、前置校验与重试、对照实验与研究局限 |

---

## 二、可跨框架迁移的 8 条核心原则（L2 / L3 沉淀）

> 检验标准：*“假如明天 Eino 停止维护，这些知识是否依然能帮助我设计、分析、评测和改进一个 Agent 系统？”*

1. **职责守恒**：无论手写循环还是使用框架（Eino / LangGraph 等），Decision（模型）、Execution（工具）与 Control（消息管理、调度、分支、预算、终止）三层职责始终存在，只是实现位置迁移。
2. **局部自主 + 整体确定**：一个 Agent 可以作为更大工作流的普通节点；把理解与推理交给 LLM，把权限检查、业务校验、准入规则和终止边界交给确定性程序。
3. **不要为确定的工作调用模型**：程序已经掌握的结构化状态（如 `AuditID`、固定错误码的失败说明）应由程序直接组装，减少幻觉、延迟、Token 消耗与数据暴露。
4. **State ≠ Model Context**：程序内存中的数据默认对模型不可见；模型推理输入满足 $C_t = f(S_t, H_t, T_t)$，必须按「模型前裁剪 → 执行前强授权 → 执行后裁剪」主动治理信息流。
5. **严格区分抽象与计量层级**：
   - 执行维度：`Agent Run` ≠ `Model Call` ≠ `ToolCall` ≠ `Tool Attempt` ≠ `Local Retry` ≠ `Runtime Step`。
   - 结局维度：`Execution Status`（无报错/退出码 0） ≠ `Task Success` ≠ `Recovery Success` ≠ `Execution Control`。
6. **相邻组件边界归因与证据等级**：故障诊断沿数据流对比相邻组件输入输出，定位**最早可观察偏差（First Observable Divergence）**；结论必须标注 `Observed` / `Inferred` / `Unknown`，警惕全绿指标下的静默失败。
7. **区分 Faithfulness 与 Correctness**：模型回答可以完全忠实于被污染的上下文，同时在事实上错误；验证不能只看 `Success=true`，还要审视 Evaluator / Verifier 自身的可信度。
8. **恢复策略与预算联合设计**：恢复动作必须匹配故障位置与性质（Local Retry vs Model-driven Recovery vs 上游信息补全）；预算必须在消耗对应资源的真实位置计数，并满足 $B_{\text{recovery}} \le B_{\text{total}} - B_{\text{used}} - B_{\text{remaining}}$。

---

## 三、Phase 2 最终能力画像

| 能力领域 | 当前水平 | 下一阶段重点 |
| --- | --- | --- |
| Agent Loop、Tool Calling 与职责边界 | ✅ 已掌握 | 作为基础直接复用 |
| Eino / Go 代码阅读与 AI 协作实现 | ✅ 达标（能读、能审、能指导设计） | 按需查阅，不再专项投入 |
| Graph 确定性控制与 State/Context 隔离 | ✅ 已建立基础 | 迁移至复杂评测场景 |
| Execution Trace 阅读与盲故障定位 | ✅ 已独立验证（Lab 07 / 09） | 扩展至多故障与并发轨迹 |
| Recovery Policy 自主设计与预算规划 | ✅ 已独立验证（Lab 08 / 09） | 结合成本函数量化权衡 |
| 小型受控对照实验与局限识别 | ✅ 完成初步闭环（Lab 09） | 提升至多任务与重复采样 |
| 统一成本口径、统计评测与因果推断 | 🟡 起步阶段 | **Phase 3 核心训练目标** |
| 文献调研、创新性论证与独立科研 | ⬜ 尚未开展 | Phase 3～5 逐步推进 |

### 学习方法论的关键沉淀

Phase 2 中途确立的**人机协作分工**在 Lab 08～09 得到了有效验证：AI 负责编码、API 适配、测试执行与日志采集；人主导**架构决策、故障诊断、策略设计、行为预测、结果验证与证据边界判断**。这彻底摆脱了早期「手敲框架细节却缺乏系统掌控感」的焦虑。

---

## 四、带往 Phase 3（Agent Evaluation）的资产与候选研究问题

### 1. 可复用基线资产

- 一套可运行、带结构化 JSON Trace 的工具调用型 Agent 基线（`lab07`～`lab09`）。
- 四类可复现的受控故障模式：消息传递篡改（`MessageModifier`）、暂时性服务不可用（`transient`）、持续性服务不可用（`outage`）、上游过期数据返回（`stale build ID`）。
- 多组真实 Baseline vs Variant 对照轨迹与初步英文实验报告结构。

### 2. 候选研究问题清单（待 Phase 3 文献核查与系统化评测）

1. **前置校验与预算权衡（源自 Lab 09）**：在固定预算下，按上游错误率与主/校同源共因失效率分组，比较「无校验 / 失败后重查 / 前置校验（Retry vs Replace）」的成功率、错误接受率、预算耗尽率与单次成功平均成本（Cost per Successful Task）。
2. **恢复粒度与混合策略（源自 Lab 08）**：在相同故障与预算约束下，比较 Baseline / Local Retry / Model-driven Recovery / 混合策略的恢复成功率、Model Call 数、Token 成本与净延迟增量 $\Delta T$。
3. **Trace 自动归因与静默失败（源自 Lab 07）**：最少需要哪些 Trace 事件才能可靠区分模型参数错、工具数据错与 Runtime 传递错？不同类型 Observation 污染对模型 Faithfulness 与 Correctness 的影响如何？
4. **重复评测与统计可靠性**：在真实模型非确定性下，需要多少次重复运行才能以足够置信度比较两种策略的净延迟差与成功率差？

---

**Phase 2 · Agent Engineering 正式归档。** 下一阶段：**Phase 3 · Agent Evaluation** —— 从单次工程对照走向可重复、可量化、具备统计说服力的评测研究。
