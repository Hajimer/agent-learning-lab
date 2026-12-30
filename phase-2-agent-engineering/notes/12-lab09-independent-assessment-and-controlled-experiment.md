# 12 · Lab 09 实践笔记：独立故障诊断、前置校验策略与对照实验

> 对应实验代码：[lab09/README.md](../lab09/README.md) ｜ [baseline/policy.go](../lab09/baseline/policy.go) ｜ [variant/policy.go](../lab09/variant/policy.go) ｜ 验收记录：[PROGRESS.md](../tutorial/PROGRESS.md)
> 本次实验是 Phase 2 的最终独立验收，完整走通一个小型研究闭环：**基线运行 → 盲故障诊断 → 恢复策略设计 → 行为预测 → 受控对照实验 → 效果与局限评价**。

---

## 一、实验条件与 Baseline 盲故障诊断

### 1. 固定对照条件

为了提升两轮实验的可比性，固定业务参考真值（`Project=demo-app`、`BuildID=B-90417`、`Artifact=demo-app-linux-arm64-K7Q4M2NX.tar.gz`）和全部预算配置（`MaxStep=10`、`maxModels=5`、`maxTools=4`、`retries=2`、`timeout=60s`）。两轮代码仅修改 `policy.go`。

### 2. 独立故障定位与根因边界

- **最早可观察偏差**：`#01 run.start` 参考 `build_id` 为 `B-90417`，而 `#07 tool.end` 中 `get_latest_build` 返回 `build_id=B-90416`。
- **故障传播链**：模型忠实使用了 `B-90416` 调用 `get_build_artifact` → `#11 tool.end` 返回 `BUILD_NOT_FOUND` → `#12 policy.correct` 提示模型核对参数 → 模型核对后无新依据，输出失败说明 → `#16～19` 校验拒绝（`completed` / `validation_rejected`）。
- **证据边界**：可以确认 `get_latest_build` 返回了过期 ID，但仅凭 Trace 无法确认其内部原因（公开代码后确认：`baseline/policy.go` 故意让首次查询返回 `B-90416`，第二次起恢复 `B-90417`）。

### 3. 为什么 Lab 08 的纠错策略在 Baseline 中失效？

原策略在收到 `BUILD_NOT_FOUND` 后提示模型“对照前一次 `get_latest_build` 的结果检查参数”，但模型上下文中 `get_latest_build` 返回的正是 `B-90416`，与自己生成的参数完全一致，模型缺乏证明上游数据错误的新证据。

> **可迁移设计原则**：**当故障来源于错误的上游证据时，仅增加模型推理次数或要求模型自查往往无效；恢复策略必须引入新的可信信息源。**

---

## 二、自主恢复策略与两轮对照结果

### 1. 策略设计：前置校验 + 有限重试（`Verify + Retry`）

核心思路：**在工具结果进入 Model Context 之前，由 Runtime 拦截校验**——通过 `verifyBuildID` 倒查项目最新构建快照；若候选 ID 不是最新，则在工具层触发有限重试（复用首次倒查快照进行本地比较），避免错误 ID 污染模型上下文并引发下游无效查询。

```mermaid
flowchart LR
    subgraph B["Baseline（未校验）"]
        B1["get_latest_build → B-90416"] --> B2["进入 Model Context"]
        B2 --> B3["get_build_artifact → BUILD_NOT_FOUND"]
        B3 --> B4["policy.correct 无效 → Reject"]
    end

    subgraph V["Variant（Verify + Retry）"]
        V1["get_latest_build → B-90416"] --> V2["verifyBuildID → 快照 B-90417"]
        V2 --> V3["policy.retry → 重查得 B-90417"]
        V3 --> V4["进入 Model Context"]
        V4 --> V5["get_build_artifact → 正确产物 → Accept"]
    end

    style B4 fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    style V2 fill:#dbeafe,stroke:#2563eb,color:#172554
    style V3 fill:#fef3c7,stroke:#d97706,color:#78350f
    style V5 fill:#dcfce7,stroke:#16a34a,color:#14532d
```

### 2. 两轮实测指标对照

| 观察指标 | Baseline 实测 | 改动后预测 | Variant 实测 | 实际变化 |
| --- | ---: | ---: | ---: | --- |
| 模型调用次数（Model Calls） | 3 | 3 | 3 | 0 |
| 模型生成的 ToolCall | 2 | — | 2 | 0 |
| `get_latest_build` 执行次数 | 1 | 2 | 2 | +1 |
| `verifyBuildID` 执行次数 | 0 | 1 | 1 | +1 |
| `get_build_artifact` 执行次数 | 1 | 1 | 1 | 0 |
| **实际工具执行总次数（Tool Attempts）** | **2** | **4** | **4** | **+2** |
| 是否出现 `BUILD_NOT_FOUND` | 是 | 否 | 否 | 消除 |
| 恢复事件 | `policy.correct` ×1 | 无 | `policy.retry` ×1 / `policy.verify` ×2 | 前置重查本身也是恢复 |
| 总耗时 / 三段模型调用合计 | 5.310 s / 5.287 s | — | 6.098 s / 6.096 s | +788 ms（模型波动 ~810 ms） |
| 最终业务成功 | `false` | `true` | `true` | 改善 |

> **两处计量与归因修正**：
> 1. 额外工具开销是 **+2 次**（1 次 `verifyBuildID` 倒查 + 1 次 `get_latest_build` 重查），而非仅多 1 次重查。
> 2. 总耗时相差 788 ms，但三段模型调用自身耗时差约 810 ms，因此**不能将总耗时差直接归因于新增校验与重试的净开销**。

---

## 三、深入反思：策略设计与预算联合约束

### 1. `Verify + Retry` vs `Verify + Replace`

在 `#09 tool.end` 时，`verifyBuildID` 已经返回了 `latest: "B-90417"`。这引出一个系统设计权衡：
- **`Verify + Retry`**（4 次工具执行）：适合索引仅作交叉校验、业务要求主服务与校验源达成一致的场景。
- **`Verify + Replace`**（3 次工具执行）：若校验源本身就是权威数据源，直接采用其结果更经济——甚至应进一步追问：为何不直接将其作为主查询源？

### 2. 剩余任务预算约束公式

本例全局工具上限 `maxTools = 4`，完成首次查询（1）+ 倒查（1）后已消耗 2 次，且后续查询产物至少还需 1 次。因此虽然配置了 `retries = 2`，但**实际最多只容得下 1 次可完成任务的重查**。恢复预算必须满足：

$$
B_{\text{recovery}} \le B_{\text{total}} - B_{\text{used}} - B_{\text{remaining}}
$$

本例中 $B_{\text{recovery}} \le 4 - 2 - 1 = 1$。若第二次重查才拿到正确 ID，系统已无预算执行 `get_build_artifact`。这表明**恢复策略与全局执行预算必须联合设计**。

### 3. 实验假设与策略覆盖边界

本次 `verifyBuildID` 使用了运行期间冻结的本地模拟索引，且主查询第二次必然恢复正确；若返回索引外 ID，代码会直接触发 `verification_unavailable` 终止。因此本实验严谨覆盖的只是「**识别已知但过期的构建 ID，并在后续查询恢复正常时完成任务**」这一特定场景。

---

## 四、研究局限、指标定义与英文实验记录

### 1. 独立识别的三项核心局限

| 局限维度 | 具体风险 | 对应研究方向 |
| --- | --- | --- |
| **校验器自身失效** | 若 `get_latest_build` 与 `verifyBuildID` 读取同一份过期缓存，二者一致但全错 | Verifier Reliability / Correlated Failures |
| **校验扩展成本** | 多工具长链路中每次调用都加校验会导致执行次数翻倍 | Verification Overhead / Selective Verification |
| **恢复 ≠ 根因修复** | 局部恢复有效不代表上游缺陷消失，仍需定位工具为何返回过期值 | Failure Recovery vs Root Cause Remediation |

### 2. 修正过度推断：如何科学衡量“减少资源浪费”？

单组对照中模型调用未减少、工具执行从 2 次增至 4 次，尚不足以证明总体资源消耗下降。未来在多任务重复评测中，可用**单次成功任务的平均成本**（失败任务的消耗计入分子）统一衡量性价比：

$$
\text{Cost per Successful Task} = \frac{\sum_{i=1}^{N} C_i}{\sum_{i=1}^{N}\mathbb{1}(\text{Success}_i)}
$$

### 3. 英文实验记录模板（衔接学术表达训练）

- **Title**: *Runtime Verification and Bounded Retry for Recovering from Stale Tool Outputs*
- **Research Question**: Can runtime verification and bounded retries prevent stale tool outputs from propagating through an agent's execution trajectory?
- **Hypothesis**: Introducing a verification step before returning tool observations to the language model may improve task completion under transient stale-data failures, at the cost of additional tool executions.
- **Findings**: The baseline agent propagated a stale build ID (`B-90416`) to a downstream tool and failed (`BUILD_NOT_FOUND`). The modified agent detected the inconsistency before exposing the observation to the LLM, re-queried to obtain `B-90417`, and completed the task. Both runs used 3 model calls; the variant incurred 2 additional tool executions (1 verification + 1 retry).
- **Limitations**: Single task and one paired comparison under deterministic fault injection with a frozen, consistent reference index. Generalizability, verifier reliability, and net cost-effectiveness require multi-task repeated experiments.

---

## 五、Lab 09 验收结论（与 `PROGRESS.md` 一致）

| 验收维度 | 掌握情况 | 备注 |
| --- | :---: | --- |
| 数据流追踪、责任边界与最早偏差定位（`#07`） | ✅ 独立完成 | 明确 Trace 无法确定旧值产生根因 |
| 恢复策略设计（前置校验 + 倒查 + 有限重试） | ✅ 独立设计 | 经评审明确校验依据与预算边界 |
| 对照实验预测与 Trace 归因分析（`#06～#14`） | ✅ 独立完成 | 澄清前置重查亦属恢复事件 |
| 识别校验器失效、扩展成本与根因排查局限 | ✅ 独立完成 | 具备初步科研批判意识 |
| 成本计量口径统一与避免个例过度推断 | 🟡 讲解补充 | 留作 Phase 3 评测设计重点训练 |

**Phase 2 · Lab 09 验收通过。** 整体阶段归档与向 Phase 3 的衔接见 [13-phase2-archive-and-transition.md](13-phase2-archive-and-transition.md)。
