# Phase 2 进度

## Lab 01 · 工具节点执行与消息历史

**已验收并结束。** 两轮核心实验均已实际运行。学习者能够区分工具执行与 Observation 回填，并解释多条工具结果如何关联到同一条 Assistant 消息中的不同请求。

### 运行证据

两轮都使用固定的 Assistant 消息和本地只读字典，未请求真实模型。下表按 Invoke 前、Invoke 返回后、append 后的顺序记录 history 长度。

| 运行命令 | ToolCall 数 | lookup 进入次数 | 返回的 Tool 消息 | history 长度 |
| --- | ---: | ---: | --- | --- |
| `go run ./lab01` | 1 | 1 | A → 执行轨迹 | 2 → 2 → 3 |
| `go run ./lab01 -twice` | 2 | 2 | A → 执行轨迹，B → 执行轨迹 | 2 → 2 → 4 |

### 理解情况与依据

- **组件职责（学习者确认已理解）**　`InferTool` 根据 Go 函数签名推导工具参数信息并将函数封装为工具。`ToolsNode` 接收配置的工具，`Invoke(ctx, msg)` 根据消息中的调用请求执行工具并返回结果消息。未单独考查 `InferTool` 的独立解释。
- **独立解释**　第一轮能指出 `results` 尚未加入 `history`，并识别出 `append` 负责回填。工具执行成功与结果进入模型可见的消息历史是两个步骤。
- **经讲解后独立应用**　第一轮最初预测 history 长度为 1 → 2 → 3。澄清空文本的 Assistant 消息也占一个位置后，第二轮六项指标均预测正确，并独立解释了多个 ToolCall 仍属于同一条 Assistant 消息。
- **独立判断与讲解补充**　第二轮能用 `executions=2` 证明工具函数实际进入两次，并依据 A、B 判断结果归属。导师补充了字段对应关系，结果的 `ToolCallID` 对应请求的 `ToolCall.ID`。
- **经讲解和提示后正确复述**　`ctx` 用于 Go 程序的执行控制，`history` 组织提供给模型的消息。复用 `ctx` 不会自动把工具结果加入模型输入。
- **讲解补充后理解**　关联（Correlation）与去重（Deduplication）是两个独立问题。本次同名同参、不同 ID 的请求实际执行了两次，仅凭这一观察无法判断框架是否按 ID 去重。

## Lab 02 · 真实 ChatModel 与工具调用

**已验收并结束。** 完成一轮真实模型实验，能够解释 ChatModel 如何生成调用请求，以及 ToolsNode 如何执行本地工具。

### 运行证据

运行 `go run -mod=readonly ./lab02`。固定输入为“请调用 lookup 查询本地术语表中 trace 的意思。”调用 ID、工具名和参数取自本次真实模型响应。

| 观察点 | 预测的 executions | 实测 | 本次观察 |
| --- | ---: | ---: | --- |
| WithTools 后 | 0 | 0 | 已绑定工具描述 |
| Generate 后 | 0 | 0 | Assistant 文本为空，包含一个 lookup 请求，参数为 `{"word": "trace"}` |
| Invoke 后 | 1 | 1 | 返回一条 Tool 消息，内容为“执行轨迹”，ToolCallID 与请求 ID 一致 |

### 理解情况与依据

- **独立预测与解释**　三个计数均预测正确。学习者指出计数器位于 `lookup` 内部，能根据计数变化解释生成 ToolCall 和实际执行函数的区别，并识别请求中的 ID、名称和参数。
- **源码讲解补充**　最初误以为工具描述包含函数体和返回值结构。结合 Eino v0.9.24 源码澄清，`InferTool` 根据输入类型推导参数定义，将工具描述与本地执行逻辑封装在一起。本例的 `Info(ctx)` 直接返回已保存的描述，供 `WithTools` 使用。
- **讲解后独立迁移**　在天气工具示例中，学习者正确区分了可执行的 `weatherTool` 与只含元数据的 `*schema.ToolInfo`，并指出仅凭后者无法执行本地查询。该题未运行新实验。

## Lab 03 · 完整 Agent Loop

**已结束，核心实验目标达到。** 使用手写的 `runLoop` 完成一轮真实模型实验。用户请求为“帮我查询项目 demo-app 最近一次构建生成的产物名称。”

### 独立预测与运行证据

运行 `go run -mod=readonly ./lab03`。学习者在运行前独立预测了以下八项指标，全部与实测一致。

| 观察指标 | 预测 | 实测 |
| --- | ---: | ---: |
| 第 1 轮 Generate 前的 history 长度 | 1 | 1 |
| 第 1 轮 Tool 消息回填后的长度 | 3 | 3 |
| 第 2 轮 Generate 前的 history 长度 | 3 | 3 |
| 第 2 轮 Tool 消息回填后的长度 | 5 | 5 |
| 第 3 轮 Generate 前的 history 长度 | 5 | 5 |
| 最终 history 长度 | 6 | 6 |
| Generate 调用次数 | 3 | 3 |
| ToolsNode.Invoke 调用次数 | 2 | 2 |

### 能够独立解释

- **三轮 Generate 的作用**　第一轮模型请求 `get_latest_build`，工具返回构建 ID `NGMA2MVPXMK3SGPC5HRZKEMCMF`。第二轮模型用同一 ID 请求 `get_build_artifact`。第三轮模型根据产物查询结果回答 `demo-app-linux-arm64.tar.gz`。
- **消息历史变化**　前两轮各追加一条 Assistant 消息和一条 Tool 消息，第三轮只追加最终回答。角色顺序为 User → Assistant → Tool → Assistant → Tool → Assistant。
- **正常终止（本次实测）**　第三轮没有 ToolCall，程序输出最终回答，以 `stop=no_tool_calls` 结束。
- **预算耗尽（独立阅读代码推断）**　若第五轮仍返回 ToolCall，当前代码仍会执行工具并回填结果。达到 `maxModelCalls=5` 后，循环以 `max_model_calls` 结束，没有第六次模型调用来处理这条结果。本次未实际触发该路径。

### 经讲解补充，待 Lab 04 迁移验证

以下四项尚未确认完全独立掌握。

1. Assistant Message 如何记录模型发起的工具请求，Tool Message 如何记录对应的执行结果。
2. Runtime 将 Observation 回填到 history 后，模型如何在下一次 Generate 中利用它生成调用参数。
3. `InferTool` 推导的参数 Schema 与模型生成的具体 Arguments 有何区别。
4. 模型决策、ToolsNode 执行与 Runtime 管理消息历史、循环及终止的职责边界。

## Lab 04 · Eino ReAct Agent

**已复盘并结束。** 一轮真实运行。学习者提交 Q1～Q5 预测后要求直接讲解，未提交运行后的独立复盘。以下仅将预测中已展示的能力计为独立证据。

### 运行证据

运行 `go run -mod=readonly ./lab04`。应用代码调用一次 `agent.Generate`。模型输入长度为 1、3、5，第三次输入角色依次为 User、Assistant、Tool、Assistant、Tool。两个工具各进入一次。下表中的调用 ID 仅保留末尾。

| 模型调用 | 模型输出 | 工具执行及后续观察 |
|---|---|---|
| 1 | get_latest_build，project_name=demo-app，调用 ID …7q9b | 下一次输入的 Tool 消息带对应 ID，内容为 build_id=DSS76BMT42OMIHBNTEGDVG3552 |
| 2 | get_build_artifact，build_id=DSS76BMT42OMIHBNTEGDVG3552，调用 ID …n514 | 下一次输入的 Tool 消息带对应 ID，内容为 artifact_name=demo-app-linux-arm64.tar.gz |
| 3 | 无工具请求，回答包含 demo-app-linux-arm64.tar.gz | Agent 返回相同内容，正常退出 |

### 独立预测与依据

- 正确预测模型调用三次、两个工具各一次、输入长度与最后一次输入角色顺序、最终回答性质及无工具请求时正常结束。认识到 ReAct 封装了循环，模型不能单独控制程序。
- 正确指出 build_id 为 string，参数定义无法提供随机值，值来自前一次查询的 Tool 消息。未独立解释完整传递过程。
- 依据学习者查阅的文档，正确区分模型调用次数和步数，并判断本配置最多调用模型五次。未实测耗尽路径。

### 讲解补充与纠正

- **通用原理**　将应用层 Generate 预测为三次，实际一次任务包含三次模型调用。首次请求参数是 project_name。Assistant 的 ToolCall.ID 对应 Tool 的 ToolCallID，结果在 Content 中。运行时把请求与结果纳入下一次模型输入，模型生成新请求的 Arguments，执行组件解析后调用工具。配置可约束可用工具和预算，无法保证模型选择或参数正确。
- **Eino 细节**　ToolsNodeConfig 保存配置。v0.9.24 的 react.NewAgent 读取工具描述、通过模型接口绑定并创建 ToolsNode。框架管理消息和分支。按本例串行路径推断，MaxStep=10 可容纳五次模型调用，正常回答前最多四次工具节点执行。若第五次仍请求工具，第十步可执行工具，下一步超限。一个工具节点可处理多个请求。
- **证据边界**　消息配对、完整数据流、注册职责和预算边界均经导师补充，未再独立验证。单次成功不能证明参数传递始终正确。

## Lab 05 · Graph 编排与产物校验

**已复盘并结束。** 一轮真实运行，学习者要求直接讲解，未追加独立复盘或第二轮实验。

- **运行证据**　`go run -mod=readonly ./lab05` 记录两个工具各执行一次。query 返回 `demo-app-linux-arm64.tar.gz`，validate 输出 ok=true，进入 accept，最终 success=true，返回同名产物，reason 为空，退出码 0。
- **独立预测**　正确画出两条路径并定位 query 中的 ReAct Agent。情况 A 全部正确。情况 B 正确预测校验失败、进入 reject、Success=false。识别了 Graph 的控制作用和拦截能力，未明确区分 Prompt 与 Graph 下的可跳过性。
- **讲解补充**　情况 B 仅按代码推断。reject 仅填 Reason，Artifact 默认为空字符串，error 为 nil。正常完成拒绝与业务成功是两个判断。未独立验证这些区别。
- **通用原理与 Eino 实现**　Prompt 依赖模型遵循指令。AddEdge 将 query 的正常输出送入 validate，AddBranch 依据程序计算的 OK 分流。成功必须经过校验，查询本身报错可提前退出。
- **评测与可靠性**　当前校验只比较去除首尾空白后的文件名与固定预期值，不能证明查询过程正确。后续评测应分开记录执行错误、业务拒绝和业务成功。

## Lab 06 · State 与 Context

**已复盘并结束。** 运行一次 `go run -mod=readonly ./lab06`。学习者提交独立预测后要求详细讲解 Q1，未另做独立复盘。

### 请求观测与结果

本次 HTTP 请求发出前观测 messages 和 tools。表中仅判断本次随机值是否出现。

| 本地字段 | 请求 1（2 条消息） | 请求 2（4 条） | 请求 3（6 条） |
|---|---|---|---|
| BuildID | 否 | 是，Tool 内容 | 是，历史 Tool 内容及 Assistant 调用参数 |
| ExpectedArtifact | 否 | 否 | 是，Tool 内容 |
| AuditID | 否 | 否 | 否 |

工具定义只描述接口。候选文件名 `demo-app-linux-arm64-A6XXLPKR.tar.gz` 通过校验，进入 accept。审计 ID 出现在程序状态与校验日志中。

### 掌握情况

- **独立预测**　九格中七格正确。第三次请求误判 BuildID 不可见、AuditID 可见。独立提出程序侧必须执行权限检查，模型可参考权限信息，任务目标和工具结果用于推理，数据库密码与内部审计留在程序侧。
- **讲解补充**　用 TypeScript 闭包对照 Go 值接收者和绑定方法。区分本地状态、Go ctx 和模型请求。历史随请求保留，校验日志不会自动进入请求。权限提示和工具结果按任务需要裁剪。未再独立验证。
- **Eino 实现**　工具绑定 store 的方法，Graph 注册 state.validate，query 传入系统和用户消息，ReAct 将调用与工具结果加入后续请求。此例用普通 Go 结构体保存一次任务的只读数据。
- **评测边界**　请求中的字段出现能证明数据被发送，无法证明模型如何使用。检查输出之外，还应检查每轮请求有无非必要字段。

### 本次会话补充记录（W626KYHB）

与上方 A6XXLPKR 记录分开。此次候选 `demo-app-linux-arm64-W626KYHB.tar.gz` 通过校验。请求消息数为 2、4、6，三个字段的可见性与上表一致。

- **独立预测**　本次九格全部正确，能追踪 BuildID 与文件名的工具消息来源。提出模型可参考权限，程序必须执行授权检查，密码及内部审计留在程序侧。
- **讲解补充**　首轮还包含系统消息和工具定义。学习者提出在 validate 的 check 中传递 AuditID。此时 query 已结束，只能影响下游节点。若由应用展示，可继续传给 result。若要求模型生成，需在生成前显式提供必要字段，并调整输出格式与校验。两种改法均未实施或运行。

## Lab 07 · Execution Trace 与盲故障诊断

**已验收并结束。** 两轮真实运行各记录 18 个事件、3 次模型生成、2 次工具执行。两轮的随机构建记录不同，按各自的 fixture 核对。

- **基线**　`go run -mod=readonly ./lab07`。两次工具结果与下一轮模型输入一致。最终产物 `demo-app-linux-arm64-7GV5M2CD.tar.gz` 与参考值一致，accept，completed，Success=true。
- **受控故障**　`go run -mod=readonly ./lab07/round2`。#11 工具返回 arm64，#12 同一调用 ID 的 Tool 消息出现 amd64，随机后缀均为 5BJQ42QK。#13～14 候选与 #12 一致，#15～18 校验拒绝，completed，Success=false。
- **独立展示**　能按调用 ID 与内容检查工具结果传递，提出三类异常的对照点。盲诊断准确定位 #11→#12 的第一次可见偏差，识别校验按规则拒绝，指出 Trace 无法单独确定消息变化的具体原因。
- **讲解补充**　Success 需对照参考值。模型决策检查还应对照当轮输入、输出参数与实际工具入参。最终回答符合模型可见消息，但不符合原工具输出。输出一致无法单独证明内部理解或因果依赖。导师建议在消息转换前后增加观测，学习者未独立提出该观测点。
- **实现核对**　[第二轮应用配置](../lab07/round2/main.go#L115) 通过 Eino MessageModifier 复制产物消息并替换架构字段。两轮 graph.go 和 trace.go 相同。具体注入机制由代码对照确认。
- **研究边界**　单例支持定位偏差区间，不能估计模型跟随错误结果的概率。两轮仅在模型接口边界记录消息，未观测服务端处理。

## Lab 08 · Failure Recovery 与 Execution Control

**已验收并结束。** 两轮均使用真实模型与本地模拟只读服务。运行命令为 `go run -mod=readonly ./lab08 -scenario transient -retries 2`，第二轮将 transient 换为 outage。每轮使用各自的随机记录。

| 场景 | 模型调用 | 工具实际尝试总数 | 局部重试 | 配置等待 / 实测间隔合计 | 总耗时 | 终止与业务结果 |
|---|---:|---:|---:|---|---|---|
| 暂时不可用 | 3 | 3 | 1 | 100 / 101.157 ms | 5.716 s | accepted，校验成功 |
| 持续不可用 | 3 | 4 | 2 | 300 / 302.164 ms | 4.867 s | recovery_exhausted，policy_stop，业务失败，退出码 1 |

- **独立设计**　提出服务暂时不可用时原参重试，构建不存在时补充上下文让模型纠错，权限不足时终止，由 Runtime 控制。提出局部重试 2 次、模型最多 5 次、工具总尝试最多 4 次。
- **独立预测与复盘**　第一轮八项预测正确，依据 #12 policy.retry 和相同调用 ID 识别局部恢复，指出端到端耗时增量需要对照。第二轮十项预测中八项正确。独立区分任务失败、恢复失败与执行控制达成，选择由程序按错误码生成失败说明，理由包括成本、等待和误报风险。
- **讲解与实现补充**　第二轮产物查询首次执行加两次重试，#12、#15 共两次 policy.retry。模型共三次调用，#19～20 第三次用于失败说明。ReAct 的 MaxStep 不单独统计工具内部尝试。导师补充 100/200 ms 退避、沿用 60 秒超时、一次纠错机会及耗尽后的禁止继续调用规则。构建不存在、权限拒绝、超时等路径未实测。
- **评审与证据边界**　第二轮 #17 时局部重试和全局工具额度同时用尽，代码先检查局部重试，#18 记录 recovery_exhausted。#20 的自然语言说明仅进 Trace，模型包装器返回策略错误，未交给 Graph 作为业务结果。该次模型调用耗时 1.742315 s。方案 B 是设计选择，保留实测方案 A，未实施或对照 B。两次运行不支持估计净耗时差、Token 费用或普遍恢复率。

## 扩展研究列表

- 可选，未验证：Eino 是否存在基于 ToolCall ID 的去重机制？未进行相同 ID 的实验，不作为 Lab 01 验收条件，不自动继续。
- Lab 04 · 评测与可靠性候选问题：相同模型调用预算下，如何区分参数传错、预算耗尽和正常返回但业务答案错误？本次未验证。

## 下一步

Lab 08 已结束。Lab 09 独立复盘尚未开始，等待学习者明确指令。
