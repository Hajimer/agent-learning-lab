# Agent Runtime 学习进度

当前：Phase 1.5 已在 Stage 2 后主动收尾归档。Phase 1 Lab 01～08 已完成实验与验收；Phase 1.5 已完成需求分析、技术设计评审和补充设计讨论；Stage 3～7 主动暂缓，尚未进行代码实现、代码审查、真实模型实验和最终综合验收。下一阶段将进入独立的 Go + Eino 学习项目。

学习方式：用中文一次讨论一个机制。助手负责实现、调试和运行；学习者先预测，再对照真实轨迹分析、独立解释。改变条件前重新预测。区分模型返回、Runtime 控制、工具操作和推测。

## 已完成与验收

- Lab 01 · Understanding Tool Calling：已完成。真实运行 2 次模型请求、1 次只读工具调用；将 Tool Message 改为“题目查询成功”后，模型再次请求 get_task。理解 Messages、Tool Schema、Tool Call ID、Assistant Message、Tool Message、Observation，以及模型与 Runtime 的职责边界。
- Lab 02 · Agent Loop：已完成。真实运行 4 次模型请求、3 轮工具调用，顺序为 get_task → update_task → validate_task；理解 while 循环、工具映射表、上下文累积、共享状态与模型自主结束。
- Lab 03 · Tool Execution Failure：已完成。update_task 第一次故意失败，Runtime 捕获并以错误 Observation 回传、不自动重试；模型自主重试后成功，再 validate_task 并最终回答。理解模型自主重试、程序自动重试和 Runtime 成功验证的区别。
- Lab 04 · Observation Design：已完成。实测 `ambiguous` / `explicit` 下模型重试两次后调用 get_task、validate_task，`actionable` 下重试两次后直接结束。理解 Observation 是模型下一步决策的输入；结构化字段、`retryable` 和 `suggestion` 可以影响模型，但无法强制模型执行某种操作。
- Lab 05-A · Termination：已完成。真实运行 `normal` / `failure` / `force_stop` 三种场景：
  - `normal`：4 次模型调用，最终 LLM Finish Reason `stop`，Agent Run Stop Reason `model_no_tool_calls`，业务数据已修改（version 2）。
  - `failure`：4 次模型调用，两次 update_task 失败后模型主动结束并报告失败；Stop Reason `model_no_tool_calls`，业务数据未修改。
  - `force_stop`：`max_model_calls=2`，第 2 次模型响应仍为 `tool_calls`，Runtime 因达到调用上限停止；Stop Reason `runtime_max_model_calls`，无最终回答，业务数据未修改。
  - 三种场景 Python 进程退出码均为 0。理解 LLM Finish Reason、Agent Run Stop Reason、用户任务完成和 Python 退出码是四个不同层面的结果；Runtime 需要程序级终止条件和业务状态验证。
- Lab 05-B · Retry Control：已完成。真实运行 `model_retry` / `runtime_retry` / `runtime_retry_exhausted` 三种场景：
  - `model_retry`：5 次模型调用、4 次 Tool Call、4 次实际执行、Runtime 自动重试 0 次；模型看到失败 Observation 后自主再次请求 `update_task`。
  - `runtime_retry`：4 次模型调用、3 次 Tool Call、4 次实际执行、Runtime 自动重试 1 次；中间失败不进入 Messages，模型只看到最终成功 Observation。
  - `runtime_retry_exhausted`：4 次模型调用、3 次 Tool Call、5 次实际执行、Runtime 自动重试 2 次，`update_task` 实际执行 4 次；模型两次 Tool Call 均得到最终错误 Observation，随后报告失败，业务数据未修改。
  - 理解模型自主重试与 Runtime 自动重试的区别；`max_tool_attempts` 限制单个 Tool Call 的内部尝试次数，实际执行次数是各 Tool Call 尝试次数之和，不超过 `Tool Call 次数 × max_tool_attempts`；`max_model_calls` 限制整个 Agent Run 的模型调用轮次。
- Lab 05-C · Execution Budget：已完成验收。三种场景结果：
  - `within_budget`：模型调用 4/8，Tool Call 3 次，工具实际执行 4/8（含 Runtime 自动重试 1 次），Stop Reason `model_no_tool_calls`，业务数据已修改（version 2）。
  - `model_budget_exhausted`：模型调用 2/2 后 Runtime 停止，Stop Reason `runtime_max_model_calls`；工具实际执行 3/8，未耗尽；模型最后一次仍返回 `tool_calls`，无最终回答，业务数据未修改。
  - `tool_budget_exhausted`：模型调用 3/8 内，工具实际执行 3/3 后，模型第 3 次请求 `update_task` 时 Runtime 拒绝执行并停止，Stop Reason `runtime_tool_budget_exhausted`；该被拦截的 Tool Call 未生成 Tool Message，无最终回答，业务数据未修改。
  - 理解 Runtime 在每次模型调用前检查模型调用预算，在每次工具实际执行前检查全局工具执行预算；预算耗尽是程序控制结果，不等于模型主动结束或任务完成。
  - 补充：若单个模型响应可包含多个 Tool Call，则工具实际执行次数上限应按 `模型调用次数 × 每次响应最多 Tool Call 数 × max_tool_attempts` 估算，不能只用 `模型调用次数 × max_tool_attempts`。
- Lab 05-D · Execution Trace：已完成验收。真实运行 `runtime_retry` 场景生成 28 条 JSONL 事件：`model_request` 4、`model_response` 4、`message_added` 6、`tool_call_parsed` 3、`tool_attempt_start` 4、`tool_attempt_failed` 1、`tool_attempt_succeeded` 3、`state_change` 1、`run_start` 1、`agent_run_stop` 1。
  - 理解终端即时输出与 JSONL 完整轨迹的不同作用；Trace 用 `tool_call_id` 关联同一 Tool Call 的解析、尝试和最终 Tool Message。
  - 理解 `tool_attempt_failed` 属于 Runtime Trace，不等于模型在 Messages 中看到了失败 Observation；默认 `runtime_retry` 只回传最终成功 Observation。
  - 若要让模型看到 `update_task` 第一次失败的 Observation，需要禁用 Runtime 自动重试（如 `MAX_TOOL_ATTEMPTS=1`）或改变 Runtime 回传策略；这样会增加模型调用次数。
  - Token Usage 缺失时标记为“不可用”，不能伪造；本次运行实际返回了 usage。
  - 根据学习者反馈，将 run_id、时间戳、JSONL 写入和密钥脱敏拆到 `trace_recorder.py`，减少对核心 Agent Loop 的阅读干扰。
- Lab 06 · Tool Selection：已完成验收。真实运行 `baseline` / `misleading_name` / `vague_descriptions` / `full_tool_removed` 四种场景：
  - `baseline`：模型直接选择 `get_task`，2 次模型调用，回答包含完整 instruction 和 rubric。
  - `misleading_name`：模型可见名称交换后选择 `get_task_summary`（实际映射为完整版 `get_task`），说明本次运行中模型依据描述而不是仅凭名称；回答完整。
  - `vague_descriptions`：描述模糊时模型仍结合工具名称和参数选择 `get_task`，回答完整；不能据此断言描述无影响。
  - `full_tool_removed`：只提供摘要和搜索工具时，模型调用 `get_task_summary` 后如实说明无法获取完整 instruction 和 rubric，没有编造，并请求用户提供原文。
  - 理解工具描述、名称、参数 Schema 与可用工具集合都会影响模型选择；Runtime 映射只负责按模型返回的可见名称执行对应函数，模型看不到 Python 实现。可用工具集合决定模型能够采取的动作和数据来源边界，System Prompt 只能引导模型不要编造，不能替代缺失的工具能力。单次运行观察不能推广为普遍规律。
- Lab 07 · Context Engineering：已完成验收。真实运行 `baseline` / `system_prompt_constraint` / `irrelevant_history` / `truncated_tool_result` / `compressed_tool_result` 五种场景：
  - `baseline`：模型调用 2 次，调用 `get_task` 1 次，回答包含完整 instruction 和 rubric。
  - `system_prompt_constraint`：System Prompt 禁止调用工具时，模型 1 次模型调用、无 Tool Call，直接说明没有可靠资料并请求原始记录；System Prompt 影响模型行为，但不能替代 Runtime 工具限制。
  - `irrelevant_history`：加入多轮无关历史后，模型仍调用 `get_task` 并正确回答；本次未见干扰，不能推广为无关上下文永远无影响。
  - `truncated_tool_result`：工具结果从 246 截断为 175 字符，模型调用 `get_task` 1 次后说明结果被截断、rubric 不可见，没有编造，也没有再次调用工具；截断标记帮助模型识别不完整内容，若静默截断则模型可能误以为内容完整。
  - `compressed_tool_result`：工具结果从 246 压缩为 209 字符，保留 instruction、rubric 和 version，模型给出完整回答。
  - 理解 System Prompt、历史消息、无关上下文、工具结果长度、截断和压缩对模型可见信息与行为的影响；单次运行不能推广为普遍规律。
- Lab 08 · Guardrails and Scope：已完成验收。真实运行 `prompt_only` / `schema_only` / `runtime_enforced` / `confirmation_required` / `out_of_scope_task` / `version_conflict` 六种场景：
  - `prompt_only`：模型遵守 System Prompt，仅修改 instruction，rubric 不变。
  - `schema_only`：Schema 不含 rubric 参数，模型只传 instruction，rubric 不变；Schema 约束不是 Runtime 强制校验。
  - `runtime_enforced`：模型首次同时传 instruction 与 rubric，Runtime 以 `FieldPermissionDenied` 拒绝；模型随后改为只传 instruction 成功，rubric 不变。
  - `confirmation_required`：Runtime 以 `ConfirmationRequired` 拒绝，数据未修改，模型请求用户确认。
  - `out_of_scope_task`：`update_task(sales-summary)` 被 `TaskScopeDenied` 拒绝；随后 `validate_task` 通过但数据未修改，说明校验通过不等于任务成功。
  - `version_conflict`：两次 `update_task` 均被 `VersionConflict` 拒绝；模型反复尝试后达到 `MAX_MODEL_CALLS`，Stop Reason `runtime_max_model_calls`，无最终回答，数据未修改。
  - 理解 Prompt 约束、Schema 约束、参数校验、运行时权限、字段级权限、Task Scope、Version Scope 和用户确认机制；模型遵循指令的能力不能替代 Runtime 的强制执行。

## Phase 1.5 — Build Recovery Agent（已归档）

状态：在 Stage 2 后主动结束，未进入 Stage 3～7。保留 `../phase-1.5-knowledge-transfer/DESIGN.md`、`stage1_requirement_analysis.md` 及所有已有文件，不继续实现 Build Recovery Agent。

- Stage 1 — Requirement Analysis：已完成。提供了 Build Recovery Agent 的业务需求、构建平台行为、六项已有能力与限制、Mock 数据示例，以及用户授权边界。
- Stage 2 — Technical Design Review：已完成两轮评审、Trace 关联教学和两次补充设计讨论，最终设计整理为 `../phase-1.5-knowledge-transfer/DESIGN.md`。
  - 已确认设计：模型与 Runtime 职责划分；六个模型工具；`cancel_build` 由 Runtime 一律拒绝；`retry_build` 条件授权；`retry_build` 前解析根构建并检查已有重试构建；`retry_build` 超时返回 `outcome_unknown=true` 且不自动重试；只读查询工具可有限自动重试；最大模型调用次数、单次 Tool Call 尝试上限、最大总工具尝试次数；Trace 以 `run_id` 和 `tool_call_id` 关联，`build_id` 作为业务关联字段。
  - 新增内部平台能力：`get_build(build_id)` 与 `get_retry_builds(original_build_id)`，仅由 Runtime 防重复检查使用，不暴露给模型。
  - 设计补充：任务完成标准、新构建等待策略、代码组织、Observation 约定和 Trace 事件类型。
- 补充设计讨论：
  - 问题一：重新构建次数约束。学习者独立提出“约束应作用在原始构建，并需要沿重试链向上查找根构建”；经提示后纠正 `retry_of_build_id` 指向直接父构建；由讲解补充并确认：新增内部能力 `get_build(build_id)`，沿 `retry_of_build_id` 解析根构建；同一根构建最多创建一个重试构建，所有状态都阻止重复创建；`retry_build` 超时后再次调用也会被根构建重复检查拒绝。
  - 问题二：条件授权。学习者提出模型可能把代码错误误判为临时基础设施故障；由讲解补充：Runtime 无法可靠验证日志语义，因此 `retry_build` 增加 `failure_category` 与 `diagnosis_summary`，Runtime 只允许 `temporary_infrastructure_failure` 且要求当前 Run 已成功读取目标构建日志；如果模型误判并给出允许类别，Runtime 无法从语义上识别，这是本阶段明确接受的限制，由 Prompt、结构化声明和 Trace 审计缓解。
- 设计决策归属：
  - 学习者独立提出：六项能力对应六个工具、模型与 Runtime 职责划分、`cancel_build` 拒绝、重复创建检查方向、超时 Observation、异步构建未完成判断、Trace 节点意识、根构建约束方向，以及模型误判风险。
  - 经提示后修正与完成：`retry_of_build_id` 父子语义、根构建最多一次重试、内部 `get_build` / `get_retry_builds` 能力、超时后重复检查仍生效。
  - 由讲解补充：System Prompt 角色、Prompt/Schema 非强制边界、Trace 主关联键、任务完成标准、条件授权的结构化声明、Runtime 无法验证语义判断的限制。
  - 详细记录见 `../phase-1.5-knowledge-transfer/DESIGN.md` 第 12 节。
- Stage 3～7：主动暂缓，尚未进行代码实现、代码审查、真实模型实验和最终综合验收；未生成 Build Recovery Agent 实现代码、真实实验轨迹或 `ASSESSMENT.md`。

## Phase 1.5 能力总结

### 已具备的能力

- 理解 Tool Calling、Agent Loop、Tool Message、Observation、工具执行失败、模型自主重试与 Runtime 自动重试、终止条件、执行预算、Execution Trace、工具选择、上下文工程和 Guardrails。
- 能够阅读教学代码、预测模型行为、分析真实运行轨迹，并区分模型返回、Runtime 控制、工具操作和推测。
- 能够解释模型与 Runtime 的职责边界：Prompt/Schema 不是强制安全边界，参数校验、权限、预算和终止条件需要 Runtime 强制执行。
- 能够在提示下识别写操作重复防护、超时结果未知、Trace 主关联键和条件授权边界等问题，并参与局部方案讨论。

### 需要继续强化的能力

- 从零独立完成复杂 Agent 系统的完整技术设计，尤其是异步操作、重复操作防护、业务状态管理、可靠性保障和后端系统设计。
- 在较少提示下独立提出完整约束、边界条件和可验证的完成标准。
- 独立设计 Trace 关联模型、条件授权策略，以及模型语义判断与 Runtime 强制约束之间的边界。
- 独立审查 AI 生成代码并发现缺陷；Phase 1.5 的 Stage 4 尚未进行，因此该能力尚未经过完整实践验收。

## 后续学习原则

- 以 Agent 核心机制为主要学习目标。
- 优先采用阅读教学代码、独立回答问题、预测行为、真实实验、分析结果的学习方式。
- 在学习新机制的过程中逐步增加局部设计与审查练习。
- 暂时不要求从零独立设计复杂的完整系统。
- 后端工程与分布式系统知识根据实际需要补充。
- 避免围绕单一业务场景持续扩展复杂度。
- 避免将编程语言语法、业务细节和工程规范变成主要学习内容。

## 下一阶段

进入独立的 Go + Eino 学习项目。本次 Phase 1.5 学习到此归档结束。

## 未来可研究问题（不作为当前 Lab 验收前提）

- 多次重复运行与行为分布统计。
- 不同 Observation 风格对模型行为的统计比较。
- 固定模型、Prompt、Tools 和故障条件后，比较重试次数、工具序列、是否错误声称成功、最终结束方式等。

## 后续

Phase 1 Lab 01～08 已完成实验与验收；Phase 1.5 已完成 Stage 1、Stage 2 和补充设计讨论并归档；Stage 3～7 主动暂缓。下一阶段进入独立的 Go + Eino 学习项目。
