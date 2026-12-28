# 09 · Lab 06 实践笔记：State、Model Context 与信息可见性边界

> 对应实验代码：[lab06/main.go](../lab06/main.go) ｜ [lab06/graph.go](../lab06/graph.go) ｜ [lab06/observe.go](../lab06/observe.go) ｜ 验收记录：[PROGRESS.md](../tutorial/PROGRESS.md)
> 本次实验沿用 Lab 05 的 Graph 结构，引入包含三个随机字段的程序运行状态，并在 HTTP 请求层观测实际发往模型的内容。核心追问：**程序知道的信息，模型也一定知道吗？**

---

## 一、核心概念区分：State、Model Context 与 Go `ctx`

Lab 05 解决了「谁拥有控制权」，Lab 06 解决「谁能够看到哪些信息」。首先要严格区分三个常被混用的概念：

| 概念 | 职责与生命周期 | Lab 06 中的具体落点 |
| --- | --- | --- |
| **Application State** | 保存 Agent 系统运行过程中的业务状态与内部数据 | `runState`（`BuildID`、`ExpectedArtifact`、`AuditID`）、`check` |
| **Model Context** | 某一次模型推理时，实际发送给模型的全部信息 | HTTP 请求体中的 `messages` 与 `tools` 定义 |
| **Go Context（`ctx`）** | 控制 Go 程序执行生命周期、超时与取消信号 | `context.WithTimeout(..., 60*time.Second)` |

从抽象视角看，第 $t$ 次模型推理的输入可以表示为：

$$
C_t = f(S_t, H_t, T_t)
$$

其中 $S_t$ 为当前程序状态，$H_t$ 为消息历史，$T_t$ 为当前提供的工具定义，$f$ 为开发者与框架构建模型上下文的映射规则。**决定哪些信息进入 $C_t$、何时进入、以什么形式进入以及隐藏哪些信息，正是 Context Engineering 的核心问题。**

---

## 二、实验数据流与 HTTP 层真实观测证据

### 1. 程序状态与完整数据流

`lab06/main.go` 每次运行都会随机生成一份 `runState`，避免模型靠记忆或猜中具体值：

```go
type runState struct {
    BuildID          string
    ExpectedArtifact string
    AuditID          string
}
```

```mermaid
flowchart TD
    subgraph S["Application State（程序侧）"]
        B["BuildID"]
        E["ExpectedArtifact"]
        A["AuditID"]
    end

    subgraph T["Tools（工具执行）"]
        T1["get_latest_build"]
        T2["get_build_artifact"]
    end

    subgraph M["Model Context（每轮 HTTP 请求）"]
        M1["第 1 次请求：System + User + Tools"]
        M2["第 2 次请求：新增 BuildID"]
        M3["第 3 次请求：新增产物名称"]
    end

    B --> T1
    B --> T2
    E --> T2
    M1 -->|ToolCall| T1
    T1 -->|Observation| M2
    M2 -->|ToolCall| T2
    T2 -->|Observation| M3

    M3 --> F["模型最终回答"]
    F --> V["validate 校验节点"]
    E --> V
    A --> V
    V --> R["系统最终结果"]

    style S fill:#dbeafe,stroke:#2563eb,color:#172554
    style M fill:#dcfce7,stroke:#16a34a,color:#14532d
    style A fill:#fef3c7,stroke:#d97706,color:#78350f
```

> 注意 `ExpectedArtifact` 的双重路径：它既通过 `get_build_artifact` 作为 Observation 返回给模型，又由 `validate` 直接从程序状态读取作为校验真值；而 `AuditID` 自始至终只留在程序侧。

### 2. 真实运行观测证据

运行命令：`go run -mod=readonly ./lab06`（`W626KYHB` 本次运行）：
- 程序初始状态：`BuildID=VQVP6LDLXB4XMTPUK5IU6TFWMF`，`ExpectedArtifact=demo-app-linux-arm64-W626KYHB.tar.gz`，`AuditID=G37HYDXKEUCU36X77K7ZGITGWC`。
- 三次 HTTP 请求的 `messages` 数量依次为 **`2 → 4 → 6`**（含初始 `system` + `user` 以及每轮追加的 `assistant` + `tool`）。

| 程序状态字段 | 第 1 次请求（2 条） | 第 2 次请求（4 条） | 第 3 次请求（6 条） |
| --- | --- | --- | --- |
| `BuildID` | 不可见 | **可见**（Tool 消息内容） | **可见**（历史 Tool 内容 + Assistant 参数） |
| `ExpectedArtifact` | 不可见 | 不可见 | **可见**（Tool 消息内容） |
| `AuditID` | 不可见 | 不可见 | 不可见（仅出现在程序状态与 `validate` 日志） |

**核心结论**：程序内存里有这份数据，不代表模型看得到；只有被显式放入 Prompt、工具定义或经工具 Observation 回填进消息历史的数据，才会进入 Model Context。

---

## 三、关键系统设计原则

### 1. 模型最终输出 ≠ 系统最终输出（以 `AuditID` 为例）

复盘思考题讨论了“如何输出 `AuditID`”的两种路径，引出一条极重要的工程原则：**对于程序已经确定知道的数据，不要让模型绕一圈再复述一遍。**

| 对比维度 | 方案 A：放入 Prompt 让模型输出 | 方案 B：程序直接组装最终响应（如 `validate`/`main` 拼装） |
| --- | --- | --- |
| 模型是否接触 `AuditID` | 是（需在 `query` 前注入上下文） | 否（无需进入 Model Context） |
| 修改影响面 | 需同时修改 Prompt 与 `validate` 校验规则 | 仅在程序侧组装结构化响应 |
| 抄错 / 幻觉风险 | 有 | 无 |
| Token 消耗与数据暴露面 | 更大 | 更小 |

- **设计习惯**：*在决定把一项工作交给模型之前，先问自己——这件事真的需要模型的推理能力吗？*
- **实际场景示例（如结构化医疗报告）**：患者 ID、就诊编号、报告时间、审核状态、审计编号均由程序读取或生成；仅将问诊摘要、症状抽取等需要语言理解与推理的部分交给 LLM。
- **Go 语法小备忘**：结构体字面量初始化字段使用 `:`（如 `AuditID: s.AuditID`），不要误写为短变量声明 `:=`。

### 2. 企业 Agent 的信息暴露与三层权限控制

针对“用户权限、数据库密码、任务目标、工具结果、内部审计记录”的归属问题，遵循「最小必要暴露 + 程序侧强制兜底」：

```mermaid
flowchart TD
    A["用户请求"] --> B["1. 模型调用前：按权限裁剪可见工具与上下文"]
    B --> C["模型选择工具并生成参数"]
    C --> D{"2. 工具执行前：程序校验真实身份、权限与参数归属"}
    D -->|拒绝| E["阻止执行"]
    D -->|允许| F["执行工具"]
    F --> G["3. 工具执行后：裁剪返回给模型的数据范围"]
    G --> H["模型继续推理"]
```

- **留给程序侧**：数据库密码、密钥、无关审计记录、作为授权依据的可信权限数据。
- **按需裁剪后给模型**：任务目标、经过筛选的工具结果、用于辅助决策的精简权限提示。
- **为什么不能只靠模型守权限**：即使模型有权调用 `get_salary`，也必须在工具执行前由程序核验参数中的员工 ID 是否属于当前登录用户——这正是 Lab 02 中 `WithTools`（告知模型能力）与 `ToolsNode`（执行程序控制）分离设计的现实价值。

---

## 四、观测位置升级与实验证据边界

### 1. 从模型接口层（Lab 04）到 HTTP 传输层（Lab 06）

```mermaid
flowchart LR
    A["Application"] --> B["ReAct Agent"]
    B --> C["ChatModel.Generate"]
    C --> D["适配器与 JSON 序列化"]
    D --> E["HTTP Request"]
    E --> F["模型服务"]

    C -.-> G["Lab 04 观测点（observedModel）"]
    E -.-> H["Lab 06 观测点（http.RoundTripper）"]

    style G fill:#dbeafe,stroke:#2563eb,color:#172554
    style H fill:#dcfce7,stroke:#16a34a,color:#14532d
```

| 对比维度 | Lab 04（模型接口包装） | Lab 06（HTTP `RoundTrip` 拦截） |
| --- | --- | --- |
| 观测对象 | Go 内存中的 `[]*schema.Message` | 序列化后即将发出的真实 JSON 请求体 |
| 工具定义观测 | 仅在 `WithTools` 绑定时记录一次 | 每次请求均可确认实际附带的 `tools` |
| 适配器转换行为 | 不可见 | 可直接验证消息与字段转换结果 |

### 2. 两类必须清醒认识的边界

1. **实验证据边界（因果判断意识）**：
   - 请求体中出现 `BuildID` → 只能证明**该信息已发送给模型**；
   - 模型输出正确参数 → 只能证明**本次输出符合预期**；
   - 模型是否**真正依赖**该条信息做出决策 → 需要额外对照实验才能证明。
   - 此外，本例只打印了请求体的 `messages` 和 `tools`，未涵盖其他字段或服务端内部处理。

2. **当前 State 学习的范围边界**：
   - 本实验的 `runState` 是单次任务启动时初始化的**只读结构体**。
   - 生产级 State Management 涉及的**执行中动态状态更新、多任务状态隔离、并发节点一致性、Checkpoint 恢复、跨会话长期记忆**暂未涉及，属于后续按需扩展的内容，不误判为已全部掌握。

---

## 五、掌握度记录与下一步衔接

### Lab 06 掌握情况（与 `PROGRESS.md` 一致）

| 验收项 | 状态 | 备注 |
| --- | :---: | --- |
| 程序 State、Model Context 与 Go `ctx` 的区分 | ✅ 独立掌握 | 本次会话 9 格可见性预测全部命中 |
| Observation 进入模型上下文的动态路径 | ✅ 独立掌握 | 准确追踪 `BuildID` 与产物名来源 |
| 企业 Agent 权限与信息暴露设计 | ✅ 独立设计 | 提出模型辅助参考 + 程序侧强制授权 |
| Graph 节点间数据传递思路 | ✅ 独立提出 | 提出经 `check` 向下游传递 `AuditID` |
| 模型最终输出与系统最终输出的边界 | 🔵 讲解补充 | 区分 `query` 前注入 vs `query` 后程序组装 |

### 下一步：Lab 07 · Execution Trace（进入可观测性与可靠性阶段）

Phase 2 已完成「执行原理（Lab 01～03）」和「系统设计（Lab 04～06）」前两段，接下来进入最贴近 Agent 评测与可靠性研究的第三段（Lab 07～09）。

Lab 07 重点关注五个核心问题：
1. 一次 Agent Run 应该记录哪些信息？
2. 如何脱离源码，仅凭 Trace 还原完整的执行过程？
3. 如何区分模型决策错误、工具执行错误与 Runtime 控制错误？
4. 如何根据 Trace 判断最终回答是否具有事实依据？
5. 哪些失败原因无法仅凭现有 Trace 确定？
