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

## 扩展研究列表

- 可选，未验证：Eino 是否存在基于 ToolCall ID 的去重机制？未进行相同 ID 的实验，不作为 Lab 01 验收条件，不自动继续。

## 下一步

Lab 04 计划沿用 Lab 03 的构建产物查询场景、相同的工具定义和用户请求，用 Eino ReAct Agent 替换手写循环。对照 `runLoop` 研究框架如何接管原有职责，并通过知识迁移验证上述四项内容。尚未开始实现，等待学习者指令。
