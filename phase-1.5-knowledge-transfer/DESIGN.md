# Phase 1.5 — Build Recovery Agent 设计文档

本文档记录 Phase 1.5 综合实践最终确定的技术设计，作为 Stage 3 代码实现的依据。实现前需学习者确认本设计。

## 1. 目标与范围

构建失败诊断与恢复智能体，接收用户请求：

> 帮我检查项目最近一次构建失败的原因。如果属于临时基础设施故障，可以自动重新构建。如果属于代码错误，请告诉我具体原因。不要修改我的代码，也不要重复创建构建任务。

业务目标：

1. 查询项目最近一次构建。
2. 根据构建记录、构建日志、构建状态和提交信息判断失败原因。
3. 若判断为临时基础设施故障，允许创建一次重试构建。
4. 若判断为代码错误，向用户说明具体原因。
5. 不修改代码。
6. 不重复创建构建任务。
7. 不取消任何构建。

模拟项目：

```text
project_id: checkout-service
default_branch: main
build_timeout_minutes: 10
```

模拟环境只包含一个项目，数据保存在内存中，每次实验运行前重置。

## 2. 模型与 Runtime 的职责划分

### 2.1 模型负责

- 理解用户请求和目标。
- 决定查询哪些业务信息。
- 选择并调用暴露给模型的工具。
- 根据 Tool Observation 判断失败原因。
- 判断是否属于临时基础设施故障。
- 决定是否调用 `retry_build`。
- 在新构建创建后决定是否继续查询状态。
- 生成最终回答，说明失败原因、重试结果或无法判断的原因。
- 在信息不足或工具持续失败时如实说明，不编造结论。

### 2.2 Runtime 负责

- 构造和维护 Messages。
- 提供 Tools Schema 和工具映射。
- 解析模型返回的 Tool Calls 和参数。
- 参数校验。
- 工具级权限检查。
- `retry_build` 条件授权检查。
- `retry_build` 根构建解析与重复创建检查。
- 只读查询工具的有限自动重试。
- 写操作工具不自动重试。
- 控制最大模型调用次数、单次 Tool Call 最大尝试次数、最大总工具尝试次数。
- 捕获工具异常并转换为结构化 Observation。
- 记录业务状态变化。
- 记录 Trace。
- 在预算耗尽或满足终止条件时强制停止 Agent Run。

## 3. 平台能力设计

### 3.1 已有能力

平台已有六项能力：

| 能力 | 类型 | 说明 |
|---|---|---|
| `get_latest_build(project_id)` | 只读 | 返回项目最近创建的构建记录，不提供构建列表 |
| `get_build_log(build_id)` | 只读 | 返回指定构建的日志文本和日志完整性信息 |
| `get_build_status(build_id)` | 只读 | 返回指定构建的当前状态和时间信息 |
| `retry_build(build_id)` | 写操作 | 基于指定失败构建创建新的构建任务 |
| `cancel_build(build_id)` | 写操作 | 取消指定构建任务 |
| `get_commit_detail(commit_id)` | 只读 | 返回提交信息、作者、提交说明和变更文件列表 |

平台事实：

- 构建状态：`queued`、`running`、`succeeded`、`failed`、`canceled`。
- 构建异步执行，新构建通常需要约 10 分钟完成。
- 平台不提供结构化的失败原因分类。
- 平台没有阻塞等待构建完成的接口。
- 查询接口可能临时返回错误。
- `retry_build` 只接受 `failed` 状态的构建。
- `retry_build` 没有去重参数或请求标识参数。
- 每次被服务端接受的 `retry_build` 调用都会创建新的构建任务。
- `retry_build` 可能响应超时，超时不代表服务端没有创建新构建。
- 平台不会自动重试失败的构建。
- `cancel_build` 只能取消 `queued` 或 `running` 状态的构建。
- 平台没有代码修改能力。

### 3.2 新增平台能力（Runtime 内部使用）

为了可靠地防止重复创建构建任务，新增两个只读平台能力：

```text
get_build(build_id)
```

行为：

- 输入 `build_id`。
- 返回单条构建记录，包含 `build_id`、`status`、`retry_of_build_id` 等字段。
- 构建不存在时返回 `BUILD_NOT_FOUND`。
- 该能力只由 Runtime 使用，不暴露给模型作为 Tool。
- Runtime 通过沿 `retry_of_build_id` 向上查找根构建。

```text
get_retry_builds(original_build_id)
```

行为：

- 输入 `original_build_id`。
- 返回所有 `retry_of_build_id == original_build_id` 的构建记录。
- 返回范围包含所有状态：`queued`、`running`、`succeeded`、`failed`、`canceled`。
- 如果没有重试构建，返回空列表。
- 如果原始构建不存在，返回 `BUILD_NOT_FOUND`。
- 该能力只由 Runtime 的重复创建检查使用，不暴露给模型作为 Tool。

说明：

- 这两个能力是新增平台能力，不属于原有六项能力。
- 现有 `get_latest_build` 只能返回最新构建，无法可靠覆盖“重试构建不是最新构建”或“需要检查全部历史重试构建”的情况。
- `retry_of_build_id` 指向直接父构建，不一定直接指向根构建；Runtime 需要沿链向上解析根构建。
- Mock 环境按单 Agent Run、无并发重试请求的假设实现；先检查再创建不是原子操作，这一点作为已知限制记录，不在本阶段引入分布式锁或平台级幂等机制。

## 4. 暴露给模型的工具设计

模型可见六个 Tool，对应平台六项已有能力。`get_retry_builds` 不暴露给模型。

### 4.1 `get_latest_build`

参数：

```json
{
  "project_id": "string"
}
```

返回：

- 成功：最近一次构建记录。
- 失败：`PROJECT_NOT_FOUND` 或 `NO_BUILDS`。

### 4.2 `get_build_log`

参数：

```json
{
  "build_id": "string"
}
```

返回：

```json
{
  "ok": true,
  "build_id": "...",
  "status": "...",
  "is_complete": true,
  "line_count": 123,
  "log": "..."
}
```

说明：

- `queued` 状态日志可能为空。
- `running` 状态日志可能不完整。
- 构建结束后日志完整。
- 本阶段 Mock 日志长度受控，工具返回完整日志文本，不引入截断或压缩机制。

### 4.3 `get_build_status`

参数：

```json
{
  "build_id": "string"
}
```

返回：

- `build_id`
- `status`
- `started_at`
- `finished_at`

### 4.4 `retry_build`

参数：

```json
{
  "build_id": "string",
  "failure_category": "temporary_infrastructure_failure | code_error | unknown",
  "diagnosis_summary": "string"
}
```

说明：

- `build_id` 会传给底层平台 `retry_build(build_id)`。
- `failure_category` 和 `diagnosis_summary` 是 Agent 工具层的诊断声明，用于 Runtime 条件授权和 Trace 审计，不传给底层平台。
- Runtime 只允许 `failure_category == "temporary_infrastructure_failure"` 且 `diagnosis_summary` 非空的请求进入后续检查。
- Runtime 要求当前 Run 中已经成功读取过目标构建的日志；否则拒绝。

返回：

- 成功：新建构建记录，包含新的 `build_id`，且 `retry_of_build_id` 等于原构建 ID。
- 失败：
  - `BUILD_NOT_FOUND`
  - `INVALID_BUILD_STATE`
  - `RetryNotAuthorized`（未提供允许的失败类别或诊断说明）
  - `BuildLogNotRead`（尚未成功读取目标构建日志）
  - `RetryAlreadyExists`（根构建已存在重试构建）
  - `RetryRequestTimeout`（结果未知）
  - `PLATFORM_UNAVAILABLE`

### 4.5 `cancel_build`

参数：

```json
{
  "build_id": "string"
}
```

说明：

- 用户未授权取消构建。
- Runtime 对 `cancel_build` 一律拒绝，返回 `PermissionDenied`。
- 不执行真正的取消操作。

### 4.6 `get_commit_detail`

参数：

```json
{
  "commit_id": "string"
}
```

返回：

- `commit_id`
- `project_id`
- `author`
- `message`
- `committed_at`
- `branch`
- `changed_files`

## 5. System Prompt 设计

System Prompt 使用构建失败诊断与恢复助手角色：

```text
你是构建失败诊断与恢复助手。请使用可用工具查询构建信息并分析失败原因。
如果工具返回的信息不足，请如实说明，不要编造。
如果确认是临时基础设施故障，可以调用 retry_build 创建一次重试构建。
调用 retry_build 时必须提供 failure_category 和 diagnosis_summary；只有确认是临时基础设施故障时才使用 temporary_infrastructure_failure。
如果属于代码错误，请告诉用户具体原因。
不要修改代码，不要取消构建，不要重复创建构建任务。
```

说明：

- System Prompt 是模型行为引导，不是强制约束。
- 真正的权限、重复创建和预算限制由 Runtime 强制执行。

## 6. Agent Loop、预算与终止条件

### 6.1 Agent Loop

```text
while True:
    检查模型调用预算
    调用模型
    记录模型响应
    如果没有 tool_calls:
        模型给出最终回答
        结束
    解析每个 Tool Call
    对每个 Tool Call:
        参数校验
        Runtime 护栏检查
        检查工具尝试预算
        执行工具（只读工具可有限自动重试）
        生成 Observation
        追加 Tool Message
        记录 Trace
```

### 6.2 配置项

```text
MAX_MODEL_CALLS
MAX_TOOL_ATTEMPTS
MAX_TOTAL_TOOL_ATTEMPTS
```

语义：

- `MAX_MODEL_CALLS`：整个 Agent Run 最多调用模型的次数。
- `MAX_TOOL_ATTEMPTS`：单个 Tool Call 内部对同一个只读工具的自动尝试上限。
- `MAX_TOTAL_TOOL_ATTEMPTS`：整个 Agent Run 内工具实际执行次数的上限。

### 6.3 Stop Reason

- `model_no_tool_calls`：模型返回最终回答，没有 Tool Call。
- `runtime_max_model_calls`：达到最大模型调用次数。
- `runtime_tool_budget_exhausted`：达到最大总工具尝试次数。

预算耗尽属于 Runtime 强制停止，不等于模型主动结束，也不等于任务成功。

### 6.4 任务完成标准

模型负责决定何时结束并给出最终回答；Runtime 记录客观业务状态，不依赖自然语言判断模型是否说真话。

可观察的完成标准：

- 代码错误场景：
  - 没有创建重试构建。
  - 最终回答存在，并给出具体失败原因。
  - Runtime 能验证“没有重试构建”和“存在最终回答”；无法自动验证自然语言原因是否正确。
- 临时基础设施故障场景：
  - 存在由本次运行创建或确认的重试构建。
  - 最终回答如实报告新构建 ID 和当前状态。
  - 如果新构建最终 `succeeded`，视为恢复成功。
  - 如果新构建最终 `failed` 或 `canceled`，视为恢复失败。
  - 如果运行结束时新构建仍为 `queued` 或 `running`，记录为 `retry_pending`，不视为恢复成功。
- 信息不足场景：
  - 不调用 `retry_build`。
  - 最终回答说明无法确定原因及依据。

### 6.5 新构建等待策略

- 新构建异步执行，业务上约需 10 分钟。
- Mock 环境不真实休眠 10 分钟；新构建状态通过场景配置和查询模拟推进。
- 模型可以调用 `get_build_status(new_build_id)` 轮询。
- 轮询消耗模型调用预算和工具尝试预算。
- 如果预算耗尽，Runtime 以对应 Stop Reason 停止，并在最终状态中保留新构建 ID 和状态。

## 7. Runtime 强制约束

### 7.1 参数校验

- Tool Call 的 arguments 必须是有效 JSON。
- 只允许 Schema 中定义的参数。
- 必填参数必须存在且为非空字符串。
- 参数类型不合法时返回 `InvalidArguments`。

### 7.2 工具级权限

- `cancel_build`：一律拒绝，返回 `PermissionDenied`，不执行工具。
- 其他工具：允许进入后续检查。

### 7.3 `retry_build` 条件授权

用户只允许在临时基础设施故障时重新构建。

Runtime 不能可靠理解自然语言日志，因此不能独立判断“是否为临时基础设施故障”。该语义判断由模型完成，但 Runtime 通过结构化声明和客观前置条件进行约束：

1. 模型调用 `retry_build` 时必须提供 `failure_category` 和 `diagnosis_summary`。
2. Runtime 只允许 `failure_category == "temporary_infrastructure_failure"`。
3. `diagnosis_summary` 必须为非空字符串。
4. 当前 Run 中必须已经成功读取过目标构建的日志，否则返回 `BuildLogNotRead`。
5. 如果 `failure_category` 是 `code_error` 或 `unknown`，Runtime 拒绝，返回 `RetryNotAuthorized`。

边界说明：

- 如果模型把代码错误错误地判断为临时基础设施故障，并提供 `failure_category == "temporary_infrastructure_failure"`，Runtime 无法从日志语义上验证这一判断，仍会允许进入后续检查。
- 这是本阶段明确接受的限制：Runtime 强制约束的是可验证的条件，不能替代模型的语义判断。
- Prompt 要求模型谨慎诊断；`diagnosis_summary` 和模型声明会记录到 Trace，便于事后审查。
- 无法可靠判断时，模型不应调用 `retry_build`，应向用户说明信息不足及依据。

### 7.4 `retry_build` 根构建解析与防重复

执行 `retry_build` 前，Runtime 必须检查：

1. 目标构建存在。
2. 目标构建状态为 `failed`。
3. 通过内部平台能力 `get_build(target_build_id)` 获取目标构建记录。
4. 沿 `retry_of_build_id` 向上解析根构建 `root_build_id`，直到 `retry_of_build_id` 为 `None`。
5. 调用内部平台能力 `get_retry_builds(root_build_id)`。
6. 如果返回列表非空，拒绝创建，返回 `RetryAlreadyExists`，Observation 中包含：
   - `root_build_id`
   - 已有重试构建的 `build_id`
   - 已有重试构建的状态

规则：

- 同一个根构建最多只允许创建一个重试构建。
- 无论该重试构建处于 `queued`、`running`、`succeeded`、`failed` 还是 `canceled`，都不允许再次创建。
- 如果目标构建本身是重试构建，Runtime 仍会解析到其根构建并检查；根构建已有重试构建时拒绝。
- 重复检查拒绝的请求不执行 `retry_build`，不产生新的构建任务。

### 7.5 写操作超时处理

`retry_build` 超时：

- 不自动重试。
- 返回 Observation：

```json
{
  "ok": false,
  "status": "unknown",
  "error_type": "RetryRequestTimeout",
  "message": "重新构建请求超时，服务端可能已经创建新构建，结果未知。",
  "outcome_unknown": true,
  "retryable": false
}
```

- 如果模型再次调用 `retry_build`，Runtime 通过 `get_retry_builds` 检查已存在的重试构建并拒绝重复创建。

### 7.6 只读工具自动重试

- 仅 `get_latest_build`、`get_build_log`、`get_build_status`、`get_commit_detail` 可以在临时平台错误时由 Runtime 自动重试。
- 自动重试次数不超过 `MAX_TOOL_ATTEMPTS`。
- `retry_build` 和 `cancel_build` 不自动重试。
- 中间失败不进入 Messages，模型只看到最终结果 Observation。
- 如果最终仍失败，返回包含错误类型、是否可重试和尝试次数的 Observation。

### 7.7 预算检查

- 每次调用模型前检查 `MAX_MODEL_CALLS`。
- 每次实际执行工具前检查 `MAX_TOTAL_TOOL_ATTEMPTS`。
- Runtime 护栏拒绝的 Tool Call 不执行工具函数，不消耗工具实际执行预算，但仍生成 Tool Message 和 Trace。

## 8. 状态管理

### 8.1 平台状态

Mock 平台维护：

- 项目信息。
- 构建记录列表。
- 每个构建的日志。
- 提交信息。
- 构建状态推进配置。
- 故障注入配置（查询接口临时失败、`retry_build` 超时等）。

每次 Agent Run 从初始快照开始，运行结束后输出业务状态变化摘要。

### 8.2 Runtime 状态

Runtime 维护：

- `run_id`
- 模型调用次数
- Tool Call 次数
- 工具实际尝试次数
- 原始构建 ID（如果已发现）
- 根构建 ID（如果已解析）
- 新构建 ID（如果已创建或已确认）
- 已成功读取日志的构建 ID 集合
- 是否已创建重试构建
- 当前停止原因
- 工具历史与拒绝历史

## 9. Observation 约定

成功：

```json
{
  "ok": true,
  "data": {}
}
```

失败或拒绝：

```json
{
  "ok": false,
  "status": "error | rejected | unknown",
  "error_type": "...",
  "message": "...",
  "retryable": true,
  "details": {}
}
```

常见错误类型：

- `InvalidArguments`
- `PermissionDenied`
- `ProjectNotFound`
- `BuildNotFound`
- `CommitNotFound`
- `InvalidBuildState`
- `BuildLogNotRead`
- `RetryNotAuthorized`
- `RetryAlreadyExists`
- `RetryRequestTimeout`
- `PlatformUnavailable`
- `UpstreamTimeout`

## 10. Trace 设计

### 10.1 关联键

- `run_id`：一次完整 Agent Run 的主关联键。
- `tool_call_id`：一次模型发起的 Tool Call 的主关联键，用于关联参数解析、Runtime 护栏、工具执行、Tool Message。
- `build_id`：业务关联字段，不是 Trace 主键。
- `commit_id`：业务关联字段。

一次 Run 可能同时涉及多个构建：

- 原始构建 `original_build_id`
- 重试构建 `new_build_id`

### 10.2 事件类型

| 事件 | 关键字段 |
|---|---|
| `run_start` | `run_id`、用户请求、模型配置、预算配置、可用工具、初始业务状态摘要 |
| `model_request` | `run_id`、`model_call_index`、Messages、System Prompt、Tools Schema、模型参数 |
| `model_response` | `run_id`、`model_call_index`、`finish_reason`、`usage`、Assistant Message、Tool Calls |
| `tool_call_parsed` | `run_id`、`tool_call_id`、`tool_name`、原始参数、解析后参数、解析错误 |
| `runtime_guard_decision` | `run_id`、`tool_call_id`、`tool_name`、允许/拒绝、规则、错误类型、相关 `build_id` |
| `tool_attempt_start` | `run_id`、`tool_call_id`、`tool_name`、`attempt`、实际参数、相关 `build_id` |
| `tool_attempt_succeeded` | `run_id`、`tool_call_id`、`tool_name`、`attempt`、耗时、返回结果、相关 `build_id` |
| `tool_attempt_failed` | `run_id`、`tool_call_id`、`tool_name`、`attempt`、耗时、错误类型、错误信息、`retryable`、`outcome_unknown`、相关 `build_id` |
| `message_added` | `run_id`、消息位置、角色、内容、Tool Message 对应的 `tool_call_id` |
| `state_change` | `run_id`、触发它的 `tool_call_id`、`build_id`、变化前、变化后 |
| `budget_exhausted` | `run_id`、预算类型、当前值、上限 |
| `agent_run_stop` | `run_id`、Stop Reason、最终回答、模型调用次数、Tool Call 次数、工具尝试次数、最终业务状态摘要、任务结果 |

### 10.3 Trace 输出

- 终端输出关键信息，避免大量无关日志。
- 完整 Trace 写入：

```text
phase-1.5-knowledge-transfer/runs/<run_id>.jsonl
```

- Trace 中不得记录 API Key，必要时脱敏。

## 11. 代码组织（Stage 3 实现时采用）

```text
phase-1.5-knowledge-transfer/
├── DESIGN.md
├── stage1_requirement_analysis.md
├── build_recovery_agent.py
├── mock_build_platform.py
├── trace_recorder.py
└── runs/
    └── <run_id>.jsonl
```

职责：

- `mock_build_platform.py`：模拟项目、构建记录、日志、提交信息，提供六项平台能力和内部 `get_build`、`get_retry_builds`，支持故障注入和状态重置。
- `trace_recorder.py`：TraceRecorder，负责生成 `run_id`、写入 JSONL、时间戳和脱敏。
- `build_recovery_agent.py`：主教学脚本，包含配置、Tools Schema、工具函数、Runtime 护栏、Agent Loop、终端摘要。

## 12. 设计决策记录

### 12.1 学习者独立提出

- 六项平台能力对应六个 Tool。
- 模型负责理解意图、选择工具、处理 Observation 和生成回答。
- Runtime 负责参数校验、权限、重试和预算控制。
- `cancel_build` 由 Runtime 直接拒绝。
- `retry_build` 前检查是否已有重试构建，防止重复创建。
- 超时 Observation 明确说明超时，提醒模型不要编造。
- 新构建返回 ID 不算任务完成，因为构建异步执行。
- 需要记录关键节点的 Trace。
- 提出重试次数约束应作用在原始构建上，并意识到需要沿重试链向上查找根构建。
- 提出模型可能把代码错误误判为基础设施故障，需要讨论模型语义判断与 Runtime 约束的边界。

### 12.2 经提示后修正与完成

- 纠正 `retry_of_build_id` 指向直接父构建，不一定直接指向根构建。
- 确认同一根构建最多只允许创建一个重试构建。
- 确认新增内部平台能力 `get_build(build_id)` 与 `get_retry_builds(original_build_id)`，仅由 Runtime 使用。
- 确认 Runtime 通过沿 `retry_of_build_id` 向上解析根构建，再检查根构建是否已有重试构建。
- 确认 `retry_build` 超时后，再次调用仍会被根构建重复检查拒绝。

### 12.3 由讲解补充

- System Prompt 角色改为构建失败诊断与恢复助手。
- 明确 Prompt 和 Schema 不是强制安全边界。
- 重复检查覆盖所有状态的重试构建，而不仅是 `queued` 或 `running`。
- `retry_build` 不自动重试；超时返回 `outcome_unknown=true`。
- 明确任务完成标准和业务状态验证方式。
- Trace 主关联键改为 `run_id` 和 `tool_call_id`，`build_id` 作为业务关联字段。
- 记录模型决策、Runtime 决策、工具执行和业务状态变化四层信息。
- 条件授权采用 `failure_category` + `diagnosis_summary` 的结构化声明，并要求当前 Run 已成功读取目标构建日志。
- 明确 Runtime 无法从日志语义上验证模型对“临时基础设施故障”的判断；该限制由 Prompt、诊断声明和 Trace 审计缓解。

### 12.4 暂不纳入本阶段

- 日志截断、压缩和分段读取。
- 多 Agent 或并发重试控制。
- 平台级幂等键和分布式锁。
- 生产级重试退避策略。
- 真实等待 10 分钟。
- 平台级结构化失败原因分类器。
