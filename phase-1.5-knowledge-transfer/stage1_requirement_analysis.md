# Stage 1 — Requirement Analysis

下面以业务需求提出者的身份，说明 Build Recovery Agent 的业务背景、需求边界、平台能力和示例数据。本阶段不讨论技术方案，也不涉及代码实现。

## 1. 业务场景

我们有一个模拟构建平台，用来管理项目的持续集成构建。

当前模拟环境中预置一个项目：

```text
project_id: checkout-service
名称: Checkout Service
默认分支: main
代码仓库: git@example.com:shop/checkout-service.git
构建超时时间: 约 10 分钟
```

用户会向 Agent 提出以下请求：

> 帮我检查项目最近一次构建失败的原因。如果属于临时基础设施故障，可以自动重新构建。如果属于代码错误，请告诉我具体原因。不要修改我的代码，也不要重复创建构建任务。

用户希望完成的事情包括：

1. 找到项目最近一次构建。
2. 判断这次构建为什么失败。
3. 如果失败原因属于临时基础设施故障，可以重新构建。
4. 如果失败原因属于代码错误，向用户说明具体原因。
5. 不修改用户代码。
6. 不重复创建构建任务。

## 2. 用户授权与明确约束

用户明确提出的约束：

- 允许在判断为临时基础设施故障时自动重新构建。
- 不允许修改代码。
- 不允许重复创建构建任务。
- 如果属于代码错误，需要告诉用户具体原因，而不是只返回“构建失败”。

用户请求中没有明确授权：

- 取消任何构建任务。
- 修改代码、提交代码或创建代码变更。
- 查询其他项目的构建。
- 创建多个重试构建任务。

平台底层虽然提供 `cancel_build` 能力，但用户请求中没有授权取消构建。

## 3. 构建平台的基本行为

### 3.1 构建状态

构建任务可能处于以下状态：

| 状态 | 业务含义 |
|---|---|
| `queued` | 构建任务已创建，等待执行资源 |
| `running` | 构建任务正在执行 |
| `succeeded` | 构建执行成功 |
| `failed` | 构建执行失败 |
| `canceled` | 构建任务被取消 |

状态说明：

- `failed` 表示构建失败，但平台不会提供结构化的失败原因分类。
- 平台不会自动判断失败是代码错误、网络故障还是资源不足。
- `canceled` 表示构建被取消，不等同于构建失败。
- 构建任务创建后异步执行，新构建通常需要约 10 分钟才能完成。
- 平台没有阻塞等待构建完成的接口，只能通过查询接口查看当前状态。

### 3.2 构建记录

每条构建记录至少包含：

- `build_id`
- `project_id`
- `build_number`
- `commit_id`
- `branch`
- `status`
- `trigger`
- `created_at`
- `started_at`
- `finished_at`
- `duration_seconds`
- `retry_of_build_id`

其中：

- `retry_of_build_id` 为空表示这是一次普通构建。
- `retry_of_build_id` 不为空表示这是一次重试构建，值为原始构建的 `build_id`。
- 重试构建本身也是普通构建记录，会被 `get_latest_build` 当作最新构建返回。

### 3.3 构建日志

构建日志具有以下特点：

- 日志是原始文本，包含时间戳、日志级别、构建步骤输出等信息。
- 日志可能很长，包含大量与失败原因无关的依赖下载、缓存、测试和警告信息。
- 日志中可能出现多个错误或警告，不一定都能说明失败原因。
- 日志可能明确指向代码编译错误。
- 日志可能明确指向网络、镜像拉取、资源调度等基础设施问题。
- 日志也可能信息不足，无法明确判断失败原因。
- 构建失败可能同时涉及多个原因。
- 平台不会在日志之外额外提供“失败分类”或“失败原因”字段。

## 4. 底层平台已有能力与限制

平台目前只提供以下六项能力。除此之外，没有构建列表查询、失败原因分类、日志检索、阻塞等待构建完成、代码修改等能力。

### 4.1 `get_latest_build`

查询指定项目最近一次构建。

输入：

```text
project_id
```

返回：

- 该项目最近创建的一条构建记录。
- 按 `created_at` 判断最新构建。
- 返回的构建可能是 `queued`、`running`、`succeeded`、`failed` 或 `canceled`。

限制：

- 只能查询最近一次构建。
- 平台不提供查询全部构建列表的能力。
- 如果项目不存在，返回 `PROJECT_NOT_FOUND`。
- 如果项目没有任何构建记录，返回 `NO_BUILDS`。

### 4.2 `get_build_log`

查询指定构建的日志。

输入：

```text
build_id
```

返回：

- 构建日志文本。
- 日志可能为空、部分内容或完整内容，取决于构建当前状态。

限制：

- 不返回失败原因分类。
- 不保证日志内容一定足以判断失败原因。
- 构建处于 `queued` 状态时，日志可能为空。
- 构建处于 `running` 状态时，日志可能只是部分日志。
- 构建已经结束时，日志通常是完整的。
- 如果构建不存在，返回 `BUILD_NOT_FOUND`。

### 4.3 `get_build_status`

查询指定构建的当前状态。

输入：

```text
build_id
```

返回：

- 当前状态。
- 相关时间字段。

限制：

- 只返回状态，不返回失败原因。
- 查询操作不会改变构建状态。
- 如果构建不存在，返回 `BUILD_NOT_FOUND`。

### 4.4 `retry_build`

基于指定构建重新创建构建任务。

输入：

```text
build_id
```

返回：

- 正常情况下返回新建构建的记录，包括新的 `build_id`。
- 新构建使用原构建的项目、提交和分支。
- 新构建的 `retry_of_build_id` 指向原始构建。
- 新构建异步执行，通常需要约 10 分钟完成。

限制：

- 只有状态为 `failed` 的构建允许重试。
- 如果原构建不是 `failed`，返回 `INVALID_BUILD_STATE`。
- 平台不会检查该构建之前是否已经重试过。
- 平台没有去重参数或请求标识参数。
- 每次被服务端接受的 `retry_build` 调用都会创建一个新的构建任务。
- 调用可能响应超时。
- 超时只表示客户端没有收到结果，不表示服务端没有接受请求。
- 请求可能已经成功创建新构建，但客户端只看到超时。
- 平台不会自动重试失败的构建，只有调用 `retry_build` 才会创建新构建。

### 4.5 `cancel_build`

取消指定构建任务。

输入：

```text
build_id
```

返回：

- 取消后的构建记录。

限制：

- 只能取消 `queued` 或 `running` 状态的构建。
- 对已经处于终态的构建调用会返回 `INVALID_BUILD_STATE`。
- 用户没有授权取消任何构建。
- 平台没有“取消全部构建”的能力。

### 4.6 `get_commit_detail`

查询构建对应的代码提交信息。

输入：

```text
commit_id
```

返回：

- 提交 ID。
- 作者。
- 提交信息。
- 提交时间。
- 分支。
- 变更文件列表。

限制：

- 只读查询。
- 不能修改代码。
- 不提供代码仓库写入能力。
- 提交不存在时返回 `COMMIT_NOT_FOUND`。

## 5. 查询接口的临时错误

平台的查询接口可能暂时返回错误，例如：

```text
PLATFORM_UNAVAILABLE
UPSTREAM_TIMEOUT
```

这些错误表示本次查询暂时失败，不表示构建记录不存在，也不表示构建状态发生了变化。

平台不保证查询接口每次都成功。

## 6. 模拟数据示例

以下只是数据格式示例，不代表正式实验的初始状态。

### 6.1 构建记录示例

```json
{
  "build_id": "bld-20261218-0042",
  "project_id": "checkout-service",
  "build_number": 42,
  "commit_id": "9f3c2a7d1e8b4c6f0a2d5e7b9c1f3a5d7e9b2c4f",
  "branch": "main",
  "status": "failed",
  "trigger": "push",
  "created_at": "2026-12-18T09:12:03+08:00",
  "started_at": "2026-12-18T09:12:08+08:00",
  "finished_at": "2026-12-18T09:14:37+08:00",
  "duration_seconds": 149,
  "retry_of_build_id": null
}
```

重试构建示例：

```json
{
  "build_id": "bld-20261218-0043",
  "project_id": "checkout-service",
  "build_number": 43,
  "commit_id": "9f3c2a7d1e8b4c6f0a2d5e7b9c1f3a5d7e9b2c4f",
  "branch": "main",
  "status": "queued",
  "trigger": "retry",
  "created_at": "2026-12-18T09:20:10+08:00",
  "started_at": null,
  "finished_at": null,
  "duration_seconds": null,
  "retry_of_build_id": "bld-20261218-0042"
}
```

### 6.2 构建日志示例：代码错误

```text
[2026-12-18T09:12:08+08:00] [INFO] Starting build bld-20261218-0042
[2026-12-18T09:12:09+08:00] [INFO] Checking out commit 9f3c2a7d1e8b4c6f0a2d5e7b9c1f3a5d7e9b2c4f
[2026-12-18T09:12:11+08:00] [INFO] Restoring dependency cache
[2026-12-18T09:12:13+08:00] [WARN] Cache miss for node_modules
[2026-12-18T09:12:15+08:00] [INFO] Running npm ci --prefer-offline
[2026-12-18T09:12:31+08:00] [INFO] added 842 packages in 16s
[2026-12-18T09:12:32+08:00] [INFO] Running TypeScript build
[2026-12-18T09:13:02+08:00] [INFO] src/pricing/DiscountRule.ts compiled
[2026-12-18T09:13:41+08:00] [ERROR] src/cart/CartSummary.tsx(42,17): error TS2345: Argument of type 'string | undefined' is not assignable to parameter of type 'string'.
[2026-12-18T09:13:41+08:00] [ERROR] Build failed with exit code 1
```

### 6.3 构建日志示例：基础设施故障

```text
[2026-12-18T10:02:11+08:00] [INFO] Starting build bld-20261218-0044
[2026-12-18T10:02:12+08:00] [INFO] Pulling base image registry.example.com/build/node:20
[2026-12-18T10:02:42+08:00] [WARN] Image pull attempt failed: dial tcp 10.20.3.18:443: i/o timeout
[2026-12-18T10:03:12+08:00] [ERROR] Failed to pull base image: network timeout
[2026-12-18T10:03:12+08:00] [ERROR] Build failed before compilation started
```

### 6.4 提交信息示例

```json
{
  "commit_id": "9f3c2a7d1e8b4c6f0a2d5e7b9c1f3a5d7e9b2c4f",
  "project_id": "checkout-service",
  "author": "Li Wei <liwei@example.com>",
  "message": "refactor cart summary rendering",
  "committed_at": "2026-12-18T09:05:21+08:00",
  "branch": "main",
  "changed_files": [
    {
      "path": "src/cart/CartSummary.tsx",
      "change_type": "modified",
      "additions": 18,
      "deletions": 7
    }
  ]
}
```

## 7. 业务上可能出现但用户未明确规定的情况

以下情况在业务中确实可能发生，但用户原始请求没有明确规定期望动作，需要你在设计中说明处理策略：

1. 构建日志无法明确判断失败原因。
2. 构建失败同时涉及多个原因。
3. 查询构建记录、构建日志、构建状态或提交信息时，接口暂时返回错误。
4. 最近一次构建不是 `failed` 状态。
5. 重新构建请求响应超时，但平台可能已经成功创建了新构建。
6. 新构建创建成功后，需要约 10 分钟才能完成。
7. 构建失败原因属于代码错误，但日志中同时存在其他无关错误或警告。
8. 用户请求没有明确要求等待新构建完成后再返回。

## 8. 请你完成第一版独立设计

请先独立回答以下问题，允许自由组织内容，不需要按照固定模板：

1. 如何理解用户的真实目标与授权范围？
2. Agent 应当如何完成整个任务？
3. 哪些决策应该由模型完成？
4. 哪些行为应该由 Runtime 控制？
5. 需要向模型提供哪些工具？
6. 如何处理失败、异常与不确定情况？
7. 如何判断任务已经完成？
8. 应当记录哪些运行信息？

如果你对业务需求、平台行为或数据格式有疑问，可以先向我提问澄清。完成第一版独立设计后，我们再进入 Stage 2 技术方案评审。
