# 11 · Lab 08 实践笔记：Failure Recovery、执行预算与恢复评价

> 对应实验代码：[lab08/policy.go](../lab08/policy.go) ｜ [lab08/trace.go](../lab08/trace.go) ｜ [lab08/main.go](../lab08/main.go) ｜ 验收记录：[PROGRESS.md](../tutorial/PROGRESS.md)
> 本次实验首次采用「学习者独立设计策略 → Codex 评审与编码实现 → 行为预测与 Trace 验证 → 设计复盘」分工，核心追问：**当 Agent 执行出现失败时，系统如何决定是否继续、如何继续，以及何时必须停止？**

---

## 一、自主设计的 Failure Recovery Policy

### 1. 三层失败检测（Failure Detection）

延续 Lab 05 的「函数正常返回 ≠ 业务成功」原则，Runtime 必须区分三个层次的失败：
- **执行层失败**：Go `error`、超时、取消信号。
- **业务层失败**：工具函数返回 `err == nil`，但返回内容携带业务错误码（如 `SERVICE_UNAVAILABLE`、`BUILD_NOT_FOUND`、`PERMISSION_DENIED`）。
- **任务层失败**：恢复预算耗尽后仍未获得有效产物。一次操作失败不等于整个任务失败，这正是 Recovery 的意义所在。

### 2. 按故障类型与位置匹配恢复策略（Failure Classification & Strategy）

**核心设计原则：恢复动作必须针对失败发生的真实位置**（避免用重跑整个 Agent 去修一次局部网络抖动）。

| 故障码 | 失败分类 | 恢复动作 | 控制者 | 耗尽 / 失败后处理 |
| --- | --- | --- | --- | --- |
| `SERVICE_UNAVAILABLE` | 暂时性失败（Transient） | **Local Retry**：原参数在工具内部有限重试 | Runtime | 报告耗尽并阻止继续查询 |
| `BUILD_NOT_FOUND` | 条件性失败（Conditional） | **Model-driven Recovery**：补充纠错提示交回模型（限 1 次） | Runtime 约束 + 模型决策 | 超过纠错次数后停止 |
| `PERMISSION_DENIED` | 任务内不可恢复 | **Immediate Terminate**：立即终止任务 | Runtime | 直接返回 `policy.stop` |

> **分类局限提醒**：错误码提供分类线索，但不能唯一确定根因。例如 `BUILD_NOT_FOUND` 既可能是模型抄错了 `BuildID`（重新决策有效），也可能是构建记录真被删除（重新决策仍会失败）。

### 3. 多维执行预算推导（Execution Budget）

从 Lab 03～07 的正常基线（3 次模型调用、2 次工具执行、5 个 ReAct Step）出发，按「正常消耗 + 恢复余量」设定五类预算：

| 预算维度 | 正常基线 | 实验上限 | 关键工程要点 |
| --- | ---: | ---: | --- |
| 模型调用预算（`maxModels`） | 3 | 5 | 位于 `observedModel.Generate` 计数 |
| 全局工具尝试预算（`maxTools`） | 2 | 4 | 所有工具尝试共享（含重试） |
| 单次工具局部重试（`retries`） | 0 | 2 | 最多 3 次 Attempt，线性退避 `100ms` / `200ms` |
| 框架步数（`MaxStep`） | 5 | 10 | **不统计**工具函数内部的局部重试 |
| 任务总超时（`taskTimeout`） | ~4–6 s | 60 s | 通过 Go `ctx` 传递取消信号 |

> **可迁移原则**：**预算必须在消耗对应资源的真实位置计数。** ReAct 的 `MaxStep` 只能限制图节点跳转次数，无法约束工具函数内部循环消耗的底层调用。

---

## 二、两轮真实实验对照：恢复能力 vs 可靠终止能力

两轮实验均围绕 `SERVICE_UNAVAILABLE`（`get_build_artifact` 模拟服务故障），保持策略与预算一致，仅改变故障持续性：

| 观察指标 | 第一轮：暂时性故障（`transient`） | 第二轮：持续性故障（`outage`） |
| --- | ---: | ---: |
| Model Calls | 3 | 3 |
| `get_latest_build` 执行次数 | 1 | 1 |
| `get_build_artifact` 实际尝试（Attempts） | 2 | 3 |
| 全局 Tool Attempts | 3 | 4 |
| Local Retries（`policy.retry`） | 1 | 2 |
| 配置等待 / 实测间隔合计 | 100 ms / 101.157 ms | 300 ms / 302.164 ms |
| 模型是否看到故障信息 | 否（局部重试对模型透明） | 是（`#19` 收到 `recovery_exhausted`） |
| 是否进入 Graph `validate` | 是（`ok=true`） | 否（`policy_stop` 提前阻断） |
| 总执行耗时 | 5.716 s | 4.867 s |
| 状态 / 业务成功 / 退出码 | `completed` / `true` / `0` | `stopped` / `false` / `1` |

### 第二轮持续性故障的执行与强制阻断路径

```mermaid
flowchart TD
    M1["Model Call 1：请求 get_latest_build"] --> T1["get_latest_build（总 Tool=1）"]
    T1 --> M2["Model Call 2：请求 get_build_artifact"]
    M2 --> LOOP

    subgraph LOOP["单次 get_build_artifact ToolCall（同一 call_id）"]
        A1["Attempt 1：SERVICE_UNAVAILABLE"] --> R1["policy.retry（等待 100ms）"]
        R1 --> A2["Attempt 2：SERVICE_UNAVAILABLE"]
        A2 --> R2["policy.retry（等待 200ms）"]
        R2 --> A3["Attempt 3：SERVICE_UNAVAILABLE（总 Tool=4）"]
        A3 --> REP["policy.report：设置 reason=recovery_exhausted"]
    end

    REP --> M3["Model Call 3：生成失败说明"]
    M3 --> STOP["observedModel 检测到 reason 非空 → 返回 errPolicy"]
    STOP --> END1["agent.end / run.end（stopped，不进入 validate）"]

    style LOOP fill:#fef3c7,stroke:#d97706,color:#78350f
    style STOP fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
```

- **确定性终止保障**：在 `trace.go` 的 `observedModel.Generate` 中，只要 `m.run.reason != ""`，第 3 次模型调用完成后立即返回 `errPolicy`。即使模型无视提示继续生成新的 ToolCall，Runtime 也会强制阻断其进入下一轮工具执行。
- **预算判定优先级边界**：第二轮 `#17` 失败时，局部重试额度（2/2）与全局工具额度（4/4）**同时耗尽**。最终记录 `recovery_exhausted` 而非 `tool_budget`，纯粹因为 `policy.go` 先检查 `attempt > p.retries`。这说明：**单一终止原因字段受代码判定顺序影响，不代表其他预算仍有剩余。** 精细诊断时应同时记录各维度剩余预算。

---

## 三、核心概念辨析：计量单位与两种恢复范式

### 1. 必须严格区分的四个计量单位

| 概念 | 含义 | 第二轮实测 | 评测意义 |
| --- | --- | ---: | --- |
| **Model Call** | 底层模型实际生成次数 | 3 | 衡量推理次数与延迟 |
| **ToolCall** | 模型提出的逻辑工具请求数 | 2 | 衡量模型决策次数 |
| **Tool Attempt** | 工具底层实际执行尝试次数 | 4 | 衡量外部服务真实负载 |
| **Local Retry** | 首次尝试之后的额外重试次数 | 2 | 满足 $\text{Attempts} = 1 + \text{Retries}$ |

> **Trace 归因证据链**（第一轮如何证明恢复由 Runtime 自主完成）：`#12 policy.retry` 触发 + `#10/#13` 共享同一 `call_id` 与入参 + 两次尝试之间无任何 `model.start/end` 事件。

### 2. Local Retry vs Model-driven Recovery（与混合恢复思路）

第二轮预测将模型调用预估为 4 次，本质上是设想了一种「局部重试失败后交回模型重新决策（Replanning）」的混合恢复路径，与当前纯工具内循环实现不同。两者对比如下：

| 对比维度 | Local Retry（工具层） | Model-driven Recovery（模型层） |
| --- | --- | --- |
| 恢复决策者 | Runtime | 模型（在程序约束下） |
| 是否增加模型调用 | 否 | 是 |
| 能否修改参数 / 切换工具 | 否 | 可以 |
| 中间失败是否进入上下文 | 否（对模型透明） | 是 |
| 适用场景 | 临时网络抖动、限流、短暂不可用（需幂等/只读） | 参数错误、目标不存在、需要调整执行计划 |

> **研究延伸**：可将「Baseline（无恢复） / Local Retry / Model-driven Recovery / 混合策略（先局部重试再交模型重规划）」设计为一组控制变量对照实验，在相同故障与预算下比较成功率与综合成本。

---

## 四、设计评审结论：不要为确定的失败再调一次模型

第二轮 Trace 暴露出一个重要优化点：`#18 policy.report` 时 Runtime 已经完全掌握失败码（`SERVICE_UNAVAILABLE`）、重试次数（`2`）和终止原因（`recovery_exhausted`），但方案 A 仍发起了一次真实模型调用（`#19 → #20`）来生成失败说明——**实测该次调用耗时 `1.742 s`（占总耗时 35.8%），且结果仅留在 Trace 中未作为业务响应交付**。

| 对比维度 | 方案 A：模型生成失败说明（当前实现） | 方案 B：程序按错误码模板生成（评审推荐） |
| --- | --- | --- |
| 额外模型调用 / Token 成本 | +1 次 / 有 | 0 次 / 无 |
| 输出一致性与幻觉风险 | 有波动、可能误报 | 确定性、模板可控 |
| 服务依赖 | 仍依赖模型服务可用 | 零模型依赖 |

这一结论与 Lab 06 的 `AuditID` 设计原则一脉相承：**凡是程序已经确定的结构化状态，不要让模型绕一圈再复述。**（方案 B 作为设计评审结论归档，本次未另行实现对照。）

---

## 五、Recovery Evaluation 三维指标与证据边界

### 1. 三维评价体系

| 评价维度 | 第一轮（暂时故障） | 第二轮（持续故障） | 含义 |
| --- | :---: | :---: | --- |
| **Task Success** | ✅ | ❌ | 是否获得经校验的正确业务产物 |
| **Recovery Success** | ✅ | ❌ | 故障是否通过恢复机制得到修复 |
| **Execution Control** | ✅ | ✅ | 是否严守预算、可靠终止、不虚构成功结果 |

> **评测启示**：在无法恢复的故障下，一个好系统依然应该拿到「Execution Control ✅」。如果评测体系只看 Task Success，就无法区分「安全终止的 Agent」与「无限重试或幻觉报成功的 Agent」。

### 2. 实验结论的证据边界

- **调用次数相同 ≠ 模型成本相同**：当前 Trace 未记录 Input/Output Tokens 与计费金额，相同调用次数下 Token 消耗仍可能不同。
- **局部重试等待 ≠ 端到端耗时增量**：第一轮实测重试等待 `101.157 ms`，但端到端总耗时受真实模型响应波动影响（第二轮 2 次重试总耗时 `4.867 s` 反而短于第一轮 `5.716 s`）。估计净耗时增量 $\Delta T = T_{\text{recovery}} - T_{\text{baseline}}$ 必须依靠匹配条件下的重复对照实验。
- **未实测路径**：`BUILD_NOT_FOUND`、`PERMISSION_DENIED`、60s 超时路径以及方案 B 均未做真实运行，不计入已验证证据。

---

## 六、掌握度记录与下一步衔接

### Lab 08 掌握情况（与 `PROGRESS.md` 一致）

| 验收内容 | 状态 | 备注 |
| --- | :---: | --- |
| 失败分类、恢复动作匹配与 Runtime 控制权设计 | ✅ 独立完成 | 首次独立主导 Recovery Policy |
| 局部与全局多维预算设计 | ✅ 独立提出 | 经评审补充退避、超时与计数位置原则 |
| 暂时性故障行为预测与 Trace 归因 | ✅ 独立掌握 | 8/8 全中，准确识别 `policy.retry` 与同 `call_id` |
| 持续性故障行为预测 | 🟡 8/10 正确 | 厘清 `Attempts = 1 + Retries` 与工具内循环边界 |
| 区分 Task / Recovery / Execution Control 三维评价 | ✅ 独立掌握 | 准确判断第二轮控制达成 |
| 识别不必要模型调用并选择确定性错误报告（方案 B） | ✅ 独立完成 | 成功迁移 Lab 06 设计原则 |
| Local Retry vs Model-driven Recovery 辨析 | 🔵 复盘补充 | 沉淀为后续可靠性对照实验思路 |
| 恢复成本与端到端耗时证据边界 | 🔵 讲解补充 | 区分调用次数、Token 成本与净延迟增量 |

### 下一步：Lab 09 · 综合实践与可靠性实验（Phase 2 最终验收）

Phase 2 仅剩最后一关。Lab 09 将把 Lab 07 的**盲故障诊断**与 Lab 08 的**独立策略设计**合二为一，完整走通一个小型研究闭环：
**发现问题 → 提出假设 → 设计单处改动 → 预测行为 → 基线/改动对照实验 → 分析证据与局限**，为正式进入 Phase 3（Agent Evaluation）完成收官验收。
