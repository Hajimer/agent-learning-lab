# 10 · Lab 07 实践笔记：Execution Trace、盲故障诊断与证据边界

> 对应实验代码：[lab07/README.md](../lab07/README.md) ｜ [lab07/trace.go](../lab07/trace.go) ｜ [lab07/round2/main.go](../lab07/round2/main.go) ｜ 验收记录：[PROGRESS.md](../tutorial/PROGRESS.md)
> 本次实验是 Phase 2 的关键转折点：从「理解 Agent 如何运行（Lab 01～06）」正式转向「如何基于运行证据科学地观察、诊断与评价 Agent 行为」。

---

## 一、研究视角确立：五个核心问题与三类证据等级

Lab 07 的核心能力目标围绕五个可迁移的研究问题展开：

| 研究问题 | 对应能力 | 核心方法 |
| --- | --- | --- |
| 1. 一次 Agent Run 应该记录什么？ | Observability Design | 记录任务条件、组件输入输出、关联 ID、控制路径与结果 |
| 2. 如何通过 Trace 还原执行过程？ | Execution Reconstruction | 用 `run_id`、`seq`、`round`、`call_id` 串联事件链 |
| 3. 如何区分模型、工具与 Runtime 错误？ | Failure Attribution | 比较相邻组件边界，寻找**最早可观察偏差** |
| 4. 如何判断回答是否具有事实依据？ | Grounding Analysis | 核对 Ground Truth、工具原始结果、模型输入与最终回答 |
| 5. 哪些原因无法仅凭 Trace 确定？ | Evidence Limitations | 严格区分 Observed、Inferred、Unknown |

### 研究分析的三类证据等级

| 证据等级 | 含义 | 示例 |
| --- | --- | --- |
| **Observed** | Trace 直接记录的客观事实 | `#11 tool.end` 输出 `arm64`，`#12 model.start` 出现 `amd64` |
| **Inferred** | 基于证据与已知机制的合理推断 | `#11` 与 `#12` 之间的消息处理环节可能修改了数据 |
| **Unknown** | 当前观测证据不足以确认 | 具体由哪行代码修改、属于程序缺陷还是人为干预、模型内部推理原因 |

> **Failure Analysis 通用六步法**：现象 → 最早可观察偏差 → 支持判断的 Trace 证据 → 可能的失败原因 → 尚未排除的其他解释 → 下一步验证/补观测实验。

---

## 二、Trace 观测体系设计（以及实现边界）

### 1. 本次记录的 12 类事件与关联字段

每条事件以单行 JSON 输出，通过 **`run_id`**（区分任务）、**`seq`**（观测序号）、**`time`**（时间戳）、**`round`**（配对模型输入输出）、**`call_id`**（关联工具请求与执行）串联：

| 阶段 | 事件 | 核对价值 |
| --- | --- | --- |
| 初始化 | `run.start` / `model.bind` | 确认任务输入、模型、预算、参考真值与工具 Schema |
| 模型交互 | `model.start` / `model.end` | 核对每轮可见上下文与模型生成的响应 / ToolCalls |
| 工具执行 | `tool.start` / `tool.end` | 核对工具实际收到的解析入参、原始输出与错误 |
| Agent 边界 | `agent.start` / `agent.end` | 确认 Agent 执行范围、候选回答与退出时 ToolCalls 数 |
| 控制与校验 | `validate` / `route` / `node` | 核对业务校验结果、分支决策与实际进入的节点 |
| 任务收尾 | `run.end` | 核对运行状态（`completed` / 异常）与业务结果（`Success`） |

### 2. 当前 Trace 实现的两个重要边界

1. **观测层位置**：Lab 07 在 `observedModel.Generate`（模型接口层）采集数据，距离远端服务端比 Lab 06（HTTP `RoundTrip` 层）更远；且暂未记录 Token Usage、单次成本、完整 HTTP 报文与内部消息转换钩子。
2. **`seq` 顺序 ≠ 因果依赖**：`trace.go` 用互斥锁递增 `seq` 只保证日志写入顺序。在单轮并行调用多个工具时，事件先后不能证明因果关系，必须依靠 `call_id` 与父子关联还原执行结构。

---

## 三、第一轮基线实验：证据链与因果强度（C1～C3 复盘）

运行命令：`go run -mod=readonly ./lab07`
基线结果：18 个事件、3 次 Model Call、2 次 Tool Execution、耗时 4.007 s，最终产物 `demo-app-linux-arm64-7GV5M2CD.tar.gz`，`status=completed`，`Success=true`。

围绕三条研究结论的复盘，澄清了三个关键评测原则：

### 1. C1：仅凭 `Success=true` 不能单独证明答案正确
- 如果 `validate` 校验函数本身写错（例如恒返回 `OK: true`），`run.end` 依然会报告 `Success=true`。
- 完整证据必须跨事件核对：`#01 run.start`（参考真值） == `#13 model.end`（模型输出） == `#14 agent.end`（候选） == `#15 validate`（`ok=true`） == `#18 run.end`（最终返回）。
- **研究视角**：严格区分 **Agent Output**、**Ground Truth** 与 **Evaluator**，评测器自身的可信度同样需要验证。

### 2. C2：跨事件数据对照验证传递一致性
通过 `call_id` 串联两次完整链路，在当前观测范围内属于 **Observed**：
- `#05 model.end`（请求参数） → `#06 tool.start`（实际入参） → `#07 tool.end`（返回 `BuildID`） → `#08 model.start`（同 `call_id` 的 Tool 消息包含相同 `BuildID`）。
- `#09 model.end` → `#10 tool.start` → `#11 tool.end`（返回产物名） → `#12 model.start`（同 `call_id` 的 Tool 消息包含相同产物名）。

### 3. C3：区分可见性、利用与因果关系

| 主张 | 证据等级 | 说明 |
| --- | --- | --- |
| 工具返回了该产物名，且出现在 `#12` 模型输入中 | **Observed** | 直接可见（**Availability**） |
| 模型在 `#13` 输出了相同的随机后缀产物名 | **Observed** | 行为结果 |
| 模型很可能利用了该工具结果 | **Inferred** | 随机后缀难以猜中，构成较强推断（**Utilization**） |
| 工具结果是模型回答正确的因果原因 | 待验证 | 需**干预实验（Intervention Experiment）**改变 Observation 观察输出是否跟随变化（**Causality**） |
| 模型“理解”了工具结果的业务含义 | **Unknown** | 黑盒推理机制无法由外部轨迹证明 |

> **学术表达准则**：控制结论强度与证据匹配。写「工具返回的随机产物名出现在模型输入中，最终输出与之完全一致」是严谨的；直接写「实验证明模型理解并依赖该信息完成推理」则超出了单次自然运行的证据范围。

---

## 四、第二轮盲故障诊断实验：First Observable Divergence

第二轮（`go run -mod=readonly ./lab07/round2`）在不公开故障位置的情况下进行盲诊断。两轮均记录 18 个事件、3 次模型调用、2 次工具执行、退出码 `0`、无模型或工具报错，但第二轮 `Success=false`。

### 1. 故障传播路径与定位

```mermaid
flowchart TD
    A["#01 Ground Truth：arm64-5BJQ42QK"]
    B["#11 tool.end：输出 arm64-5BJQ42QK"]
    C["未观测区间：MessageModifier 注入 arm64 → amd64"]
    D["#12 model.start：Tool 消息变为 amd64-5BJQ42QK"]
    E["#13～14 model.end / agent.end：输出 amd64-5BJQ42QK"]
    F{"#15 validate：expected=arm64 vs actual=amd64"}
    G["#16～18 route=reject / Success=false"]

    A --> B
    B --> C
    C --> D
    D --> E
    E --> F
    A -->|校验真值| F
    F -->|ok=false| G

    style A fill:#dcfce7,stroke:#16a34a,color:#14532d
    style B fill:#dcfce7,stroke:#16a34a,color:#14532d
    style C fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    style D fill:#fef3c7,stroke:#d97706,color:#78350f
    style E fill:#fef3c7,stroke:#d97706,color:#78350f
```

- **独立盲诊断命中**：最早可观察到的异常位于 **`#11 tool.end`**（`arm64`）与 **`#12 model.start`**（同 `call_id` 对应 Tool 消息变为 `amd64`）之间，准确归因于 Runtime 消息传递环节，并明确指出“仅凭 Trace 无法确定为何发生变化”。
- **公开代码核对**：[lab07/round2/main.go](../lab07/round2/main.go#L115) 通过 Eino 的 `MessageModifier` 钩子在模型调用前将 `-arm64-` 替换为 `-amd64-`。
- **补增观测点原则**：当现有证据只能把异常锁定在某个区间（`#11 → #12`）时，优先在该区间内影响数据流的关键边界增加观测（例如在 `MessageModifier` 前后记录 `message.transform` 事件的 `before`/`after`）。

### 2. 两处关键方法论纠偏

#### 纠偏 1：优先比较「相邻组件边界」，不要跨环节直接归因
不要仅比较 `#07 tool.end` 与 `#10 tool.start` 就断定“模型生成错了 BuildID”，因为中间隔着三个独立环节：

| `#07 tool.end` | `#08 model.start` | `#09 model.end` | `#10 tool.start` | 最早可观察异常 |
| --- | --- | --- | --- | --- |
| `ABC123` | `XYZ789` | `XYZ789` | `XYZ789` | Runtime 消息传递 |
| `ABC123` | `ABC123` | `XYZ789` | `XYZ789` | 模型决策输出 |
| `ABC123` | `ABC123` | `ABC123` | `XYZ789` | 参数解析与工具调度 |

**通用原则**：要评价哪个组件，必须同时核对**该组件自身的输入与输出**，沿数据流找最早偏差。

#### 纠偏 2：区分 Faithfulness（忠实性）与 Correctness（正确性）
第二轮中，模型回答的是 `amd64`——它与 `#12` 收到的 Observation 一致，但与 `#11` 原始工具结果和 Ground Truth（`arm64`）不一致：

| 模型收到的证据（Ground Truth=`arm64`） | 模型回答 | Faithfulness（忠实于证据） | Correctness（符合真值） | 对应情况 |
| --- | --- | :---: | :---: | --- |
| `arm64` | `arm64` | ✅ | ✅ | Lab 07 第一轮（正常） |
| `amd64` | `amd64` | ✅ | ❌ | Lab 07 第二轮（上下文被污染） |
| `arm64` | `amd64` | ❌ | ❌ | 模型幻觉 / 抄错参数 |
| `amd64` | `arm64` | ❌ | ✅ | 碰巧猜对或依赖外部先验（仅验结果会误判为合规） |

> **核心结论**：一个回答可以**完全忠实于上下文，同时在事实上是错误的**。

---

## 五、研究启发：静默失败与后续恢复策略思考

1. **警惕“全绿指标下的静默失败”**：两轮对比表明，即使 HTTP 成功、模型无报错、工具无异常、Graph 退出码为 `0`，Agent 系统仍可能因组件间信息传递错误而业务失败。
2. **恢复策略必须匹配故障性质**（衔接后续可靠性研究）：
   - 可选恢复策略包括：`Abort`（立即终止）、`Full Retry`（整任务重跑）、`Tool Retry`（重调工具）、`Context Repair`（用可信原始工具结果修复消息）、`Re-execution`（修复后从受影响节点重跑）。
   - 对于本例中固定的 `MessageModifier` 故障，盲目 `Full Retry` 仍会再次触发篡改；不同位置与性质的失败需要不同恢复机制。
3. **单次实验的统计局限**：两次运行验证了一种可复现的失败机制，但不能据此估计模型跟随错误 Observation 的概率或真实生产故障率，需在 Phase 3/4 通过多任务重复实验研究。

---

## 六、掌握度记录与下一步衔接

### Lab 07 掌握情况（与 `PROGRESS.md` 一致）

| 验收目标 | 状态 | 备注 |
| --- | :---: | --- |
| 理解一次 Agent Run 应记录的核心观测点 | ✅ 独立掌握 | 明确 12 类事件与关联 ID |
| 通过 Trace 还原执行过程与跨事件数据链 | ✅ 独立掌握 | 准确利用 `call_id` 核对传递 |
| 盲故障诊断定位异常区间（`#11 → #12`） | ✅ 独立掌握 | 准确归因 Runtime 消息传递 |
| 主动识别 Trace 证据边界（无法确定具体根因） | ✅ 独立掌握 | 区分异常存在、区间定位与代码根因 |
| 判断回答的完整事实依据（含 Ground Truth 对照） | 🟡 讲解补充 | 补充 Evaluator 自身可靠性视角 |
| 相邻组件边界归因 & Faithfulness vs Correctness | 🔵 讲解补充 | 避免跨环节归因与笼统评价模型 |
| 在异常区间内设计新增观测点 | 🔵 讲解补充 | `message.transform` 思路 |

### 下一步：Lab 08 · Execution Control（进入自主设计阶段）

Lab 07 解决了「系统哪里出了错」，Lab 08 将解决「**发现错误后，系统应该如何继续运行？**」，重点关注：
1. **Failure Detection**：程序如何判定某一步或任务失败？
2. **Failure Classification**：哪些错误值得重试，哪些应立即终止？
3. **Recovery Strategy**：重调模型、重调工具，还是修复上下文？
4. **Execution Budget**：如何限制重试次数、时间与计算成本？
5. **Recovery Evaluation**（初步）：如何衡量恢复有效性及其额外成本？

> **教学方式升级**：从 Lab 08 开始，**先由学习者独立设计失败处理策略，再由 Codex 负责实现与运行验证**。
