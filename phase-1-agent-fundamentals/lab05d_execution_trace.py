"""Lab 05-D：Execution Trace（执行轨迹）

实验目标：在一次真实的 Agent Run 中记录完整、可回看、可还原的执行轨迹。
业务场景：将 vote-count 的 instruction 翻译为英文，保留原有 rubric，更新并校验题目。
核心知识点：run_id、结构化事件、JSONL 轨迹、模型/工具/程序三类信息来源。

重点观察：
1. 每次模型请求、响应、Tool Call、工具执行和上下文变化都被记录下来。
2. 终端输出用于即时阅读；runs/<run_id>.jsonl 保存完整轨迹。
3. 区分模型实际返回、Runtime 控制逻辑、工具实际执行结果。
4. 如果模型服务没有返回 Token Usage，轨迹中明确标记为“不可用”。

本实验沿用 Lab 05-B 的 runtime_retry 场景：update_task 第一次失败，
Runtime 在同一 Tool Call 内自动重试一次并成功，从而能在轨迹中同时看到
工具失败、重试、成功及状态修改前后的内容。
"""

import json
import os
import time
from copy import deepcopy
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from trace_recorder import TraceRecorder


# ============================================================
# Step 1. 初始化 LLM Client
# ============================================================
load_dotenv(Path(__file__).with_name(".env"), interpolate=False)
api_key = os.getenv("OPENAI_API_KEY", "").strip()
base_url = os.getenv("OPENAI_BASE_URL", "").strip()
model = os.getenv("OPENAI_MODEL", "").strip()
if not api_key or not base_url or not model:
    raise SystemExit("请在 .env 中设置 OPENAI_API_KEY、OPENAI_BASE_URL 和 OPENAI_MODEL。")

client = OpenAI(api_key=api_key, base_url=base_url, max_retries=0)


# ============================================================
# Step 2. 准备本地模拟题目数据和实验配置
# ============================================================
tasks = {
    "vote-count": {
        "task_id": "vote-count",
        "title": "社区提案计票",
        "instruction": (
            "读取按时间升序排列的选票 CSV（voter_id, proposal）。"
            "仅接受 A、B、C 三个提案，忽略空选民编号和无效提案。"
            "每人仅保留最后一张有效票，按 A、B、C 顺序输出各提案票数，包括零票。"
        ),
        "rubric": "总分 10 分：正确过滤无效票 3 分，按选民保留最后一张有效票 4 分，计数、顺序和零票输出正确 3 分。",
        "version": 1,
    }
}

MAX_MODEL_CALLS = 8
MAX_TOOL_ATTEMPTS = 2
MAX_TOTAL_TOOL_ATTEMPTS = 8
UPDATE_FAILURES_BEFORE_SUCCESS = 1

initial_instruction = tasks["vote-count"]["instruction"]
initial_version = tasks["vote-count"]["version"]

update_attempt_count = 0

error_observation_template = {
    "ok": False,
    "status": "failed",
    "error_type": "StorageUnavailable",
    "message": "题目存储暂时不可用，题目尚未修改。",
    "retryable": True,
    "suggestion": "请稍后再次调用 update_task；在收到成功结果前不要声称修改完成。",
}


# ============================================================
# Step 3. 初始化 Execution Trace 记录器
# ============================================================
# 轨迹记录逻辑放在 trace_recorder.py；这里只关注何时记录哪类事件。
trace = TraceRecorder(api_key, Path(__file__).with_name("runs"))


# ============================================================
# Step 4. 定义本地 Python 工具函数
# ============================================================
class ToolExecutionError(RuntimeError):
    """携带 retryable 标记的工具执行异常。"""

    def __init__(self, message, retryable=True):
        super().__init__(message)
        self.retryable = retryable


def get_task(task_id):
    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    return deepcopy(tasks[task_id])


def update_task(task_id, instruction=None, rubric=None):
    global update_attempt_count
    update_attempt_count += 1

    if update_attempt_count <= UPDATE_FAILURES_BEFORE_SUCCESS:
        raise ToolExecutionError("题目存储暂时不可用，题目尚未修改。", retryable=True)

    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    if instruction is None and rubric is None:
        return {"error": "至少提供 instruction 或 rubric 之一", "task_id": task_id}

    before = deepcopy(tasks[task_id])
    if instruction is not None:
        tasks[task_id]["instruction"] = instruction
    if rubric is not None:
        tasks[task_id]["rubric"] = rubric
    tasks[task_id]["version"] += 1

    return {
        "task_id": task_id,
        "updated": True,
        "before": before,
        "after": deepcopy(tasks[task_id]),
    }


def validate_task(task_id):
    if task_id not in tasks:
        return {"valid": False, "task_id": task_id, "errors": ["题目不存在"]}

    task = tasks[task_id]
    errors = []
    if not isinstance(task.get("instruction"), str) or not task["instruction"].strip():
        errors.append("instruction 必须是非空字符串")
    if not isinstance(task.get("rubric"), str) or not task["rubric"].strip():
        errors.append("rubric 必须是非空字符串")
    if not isinstance(task.get("version"), int):
        errors.append("version 必须是整数")

    return {
        "task_id": task_id,
        "valid": not errors,
        "errors": errors,
        "can_verify": ["字段存在且非空", "version 类型正确"],
        "cannot_verify": ["英文翻译是否准确", "题面是否完整表达业务意图", "评分标准是否适合人工评审"],
    }


# ============================================================
# Step 5. 定义提供给模型的 Tools Schema
# ============================================================
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_task",
            "description": "按题目 ID 查询题目详情。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "题目 ID"},
                },
                "required": ["task_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_task",
            "description": "修改题目的 instruction 或 rubric，并返回修改前后的内容。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "题目 ID"},
                    "instruction": {"type": "string", "description": "新的题面，可选"},
                    "rubric": {"type": "string", "description": "新的评分标准，可选"},
                },
                "required": ["task_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "validate_task",
            "description": "对题目当前内容执行确定性的本地校验。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "题目 ID"},
                },
                "required": ["task_id"],
                "additionalProperties": False,
            },
        },
    },
]


# ============================================================
# Step 6. 建立工具映射表
# ============================================================
tool_functions = {
    "get_task": get_task,
    "update_task": update_task,
    "validate_task": validate_task,
}


# ============================================================
# Step 7. 构造初始 Messages
# ============================================================
initial_messages = [
    {
        "role": "system",
        "content": (
            "你是题目管理助手。请使用可用工具完成用户任务。"
            "如果工具失败，请根据错误 Observation 如实决定下一步；"
            "在没有成功修改结果时，不要声称修改已经完成。"
        ),
    },
    {
        "role": "user",
        "content": (
            "请将 vote-count 的 instruction 翻译为英文，保留原有 rubric 不变，"
            "更新题目后再执行校验。完成后告诉我修改结果和校验结果。"
        ),
    },
]

messages = deepcopy(initial_messages)


# ============================================================
# Step 8. Agent Loop：在正常执行的同时写入 Execution Trace
# ============================================================
if __name__ == "__main__":
    print("========== Lab 05-D Execution Trace ==========")
    print("Run ID:", trace.run_id)
    print("Trace File:", trace.path)

    trace.record(
        "run_start",
        model=model,
        config={
            "max_model_calls": MAX_MODEL_CALLS,
            "max_tool_attempts": MAX_TOOL_ATTEMPTS,
            "max_total_tool_attempts": MAX_TOTAL_TOOL_ATTEMPTS,
            "update_failures_before_success": UPDATE_FAILURES_BEFORE_SUCCESS,
        },
        initial_tasks=deepcopy(tasks),
    )

    model_call_count = 0
    total_tool_calls = 0
    total_tool_attempts = 0
    runtime_auto_retry_count = 0

    final_answer = ""
    stop_reason = None
    last_finish_reason = "不可用"
    last_model_requested_tools = False

    while True:
        if model_call_count >= MAX_MODEL_CALLS:
            stop_reason = "runtime_max_model_calls"
            trace.record(
                "budget_exhausted",
                budget="model_calls",
                used=model_call_count,
                limit=MAX_MODEL_CALLS,
            )
            print("\n========== Runtime 预算检查：模型调用次数 ==========")
            print(f"已使用模型调用次数: {model_call_count}/{MAX_MODEL_CALLS}")
            print("[Runtime] 模型调用预算已耗尽，强制停止 Agent Run。")
            break

        model_call_count += 1

        # 记录完整模型请求：Messages、Tools、模型和实际请求参数。
        trace.record(
            "model_request",
            round=model_call_count,
            model=model,
            messages=deepcopy(messages),
            tools=deepcopy(tools),
            tool_choice="auto",
            budget_state={
                "model_calls_used": model_call_count,
                "max_model_calls": MAX_MODEL_CALLS,
                "tool_attempts_used": total_tool_attempts,
                "max_total_tool_attempts": MAX_TOTAL_TOOL_ATTEMPTS,
            },
        )

        print(f"\n========== 第 {model_call_count} 次模型调用：请求 ==========")
        print(
            f"[Budget] 模型调用 {model_call_count}/{MAX_MODEL_CALLS}，"
            f"工具实际执行 {total_tool_attempts}/{MAX_TOTAL_TOOL_ATTEMPTS}"
        )
        print("Messages:", json.dumps(messages, ensure_ascii=False, indent=2))

        request_start = time.perf_counter()
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
        )
        model_duration_ms = round((time.perf_counter() - request_start) * 1000, 2)

        if not response.choices:
            raise SystemExit("服务未返回可用的模型响应。")

        choice = response.choices[0]
        assistant_message = choice.message
        assistant_dict = assistant_message.model_dump(exclude_unset=True)
        usage = response.usage.model_dump() if response.usage else "不可用"

        last_finish_reason = choice.finish_reason or "不可用"
        last_model_requested_tools = bool(assistant_message.tool_calls)

        # 记录模型实际返回：Assistant Message、Finish Reason、Usage、耗时。
        trace.record(
            "model_response",
            round=model_call_count,
            duration_ms=model_duration_ms,
            response_model=response.model or "不可用",
            assistant_message=assistant_dict,
            finish_reason=last_finish_reason,
            usage=usage,
            model_requested_tools=last_model_requested_tools,
        )

        print(f"\n========== 第 {model_call_count} 次模型调用：响应 ==========")
        print("Assistant Message:", json.dumps(assistant_dict, ensure_ascii=False, indent=2))
        print("LLM Finish Reason:", last_finish_reason)
        print("Token Usage:", usage)
        print("耗时(ms):", model_duration_ms)
        print("模型是否请求工具:", last_model_requested_tools)

        if not last_model_requested_tools:
            final_answer = assistant_message.content or ""
            stop_reason = "model_no_tool_calls"
            print("\n[Runtime] 模型没有请求工具，Runtime 认为模型主动结束。")
            print("[Runtime] 是否产生最终回答:", bool(final_answer.strip()))
            break

        # Assistant Message 是下一轮模型请求上下文的一部分。
        messages.append(assistant_dict)
        trace.record(
            "message_added",
            round=model_call_count,
            reason="assistant_tool_calls",
            message=assistant_dict,
            message_count=len(messages),
        )

        for tool_call in assistant_message.tool_calls:
            total_tool_calls += 1
            tool_name = tool_call.function.name
            tool_call_id = tool_call.id
            raw_arguments = tool_call.function.arguments

            print("\n---------- Runtime 准备执行工具 ----------")
            print("工具名称:", tool_name)
            print("Tool Call ID:", tool_call_id)
            print("原始 Arguments:", raw_arguments)

            if tool_name not in tool_functions:
                trace.record("tool_call_rejected", round=model_call_count,
                             tool_call_id=tool_call_id, reason="工具未注册", tool_name=tool_name)
                raise SystemExit(f"[Runtime] 未注册工具：{tool_name}")

            try:
                arguments = json.loads(raw_arguments)
            except (json.JSONDecodeError, TypeError) as exc:
                trace.record("tool_call_rejected", round=model_call_count,
                             tool_call_id=tool_call_id, reason="参数不是有效 JSON",
                             raw_arguments=raw_arguments, error=str(exc))
                raise SystemExit("[Runtime] 工具参数不是有效的 JSON。") from None

            trace.record(
                "tool_call_parsed",
                round=model_call_count,
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                raw_arguments=raw_arguments,
                parsed_arguments=arguments,
            )
            print("解析后的 Arguments:", json.dumps(arguments, ensure_ascii=False))

            observation = None
            attempt_number = 0

            while attempt_number < MAX_TOOL_ATTEMPTS:
                attempt_number += 1

                if total_tool_attempts >= MAX_TOTAL_TOOL_ATTEMPTS:
                    stop_reason = "runtime_tool_budget_exhausted"
                    trace.record("budget_exhausted", round=model_call_count,
                                 budget="tool_attempts", used=total_tool_attempts,
                                 limit=MAX_TOTAL_TOOL_ATTEMPTS,
                                 tool_call_id=tool_call_id, tool_name=tool_name)
                    print("\n========== Runtime 预算检查：工具执行次数 ==========")
                    print(f"已使用工具实际执行次数: {total_tool_attempts}/{MAX_TOTAL_TOOL_ATTEMPTS}")
                    print("[Runtime] 全局工具执行预算已耗尽，不执行当前 Tool Call，强制停止 Agent Run。")
                    break

                total_tool_attempts += 1
                if attempt_number > 1:
                    runtime_auto_retry_count += 1

                trace.record(
                    "tool_attempt_start",
                    round=model_call_count,
                    tool_call_id=tool_call_id,
                    tool_name=tool_name,
                    attempt_number=attempt_number,
                    max_tool_attempts=MAX_TOOL_ATTEMPTS,
                    tool_attempts_used=total_tool_attempts,
                    max_total_tool_attempts=MAX_TOTAL_TOOL_ATTEMPTS,
                )
                print(
                    f"\n[Runtime] {tool_name} 第 {attempt_number}/{MAX_TOOL_ATTEMPTS} 次执行尝试"
                    f"（全 Run 工具预算 {total_tool_attempts}/{MAX_TOTAL_TOOL_ATTEMPTS}）"
                )

                attempt_start = time.perf_counter()
                try:
                    result = tool_functions[tool_name](**arguments)
                    tool_duration_ms = round((time.perf_counter() - attempt_start) * 1000, 2)
                    observation = {
                        "ok": True,
                        "status": "succeeded",
                        "tool": tool_name,
                        "result": result,
                    }
                    trace.record(
                        "tool_attempt_succeeded",
                        round=model_call_count,
                        tool_call_id=tool_call_id,
                        tool_name=tool_name,
                        attempt_number=attempt_number,
                        duration_ms=tool_duration_ms,
                        result=result,
                        observation=observation,
                    )
                    if tool_name == "update_task" and isinstance(result, dict) and result.get("updated"):
                        trace.record(
                            "state_change",
                            round=model_call_count,
                            tool_call_id=tool_call_id,
                            task_id=result.get("task_id"),
                            before=result.get("before"),
                            after=result.get("after"),
                        )
                    print("工具执行结果:", json.dumps(result, ensure_ascii=False, indent=2))
                    print("工具耗时(ms):", tool_duration_ms)
                    break
                except Exception as exc:
                    tool_duration_ms = round((time.perf_counter() - attempt_start) * 1000, 2)
                    retryable = getattr(exc, "retryable", False)
                    trace.record(
                        "tool_attempt_failed",
                        round=model_call_count,
                        tool_call_id=tool_call_id,
                        tool_name=tool_name,
                        attempt_number=attempt_number,
                        duration_ms=tool_duration_ms,
                        error_type=type(exc).__name__,
                        error=str(exc),
                        retryable=retryable,
                    )
                    print(f"工具执行失败: {type(exc).__name__}: {exc}")
                    print("工具耗时(ms):", tool_duration_ms)
                    print("retryable:", retryable)

                    if retryable and attempt_number < MAX_TOOL_ATTEMPTS:
                        print("[Runtime] 错误可重试且未达到单个 Tool Call 的尝试上限，准备自动重试。")
                        continue

                    observation = deepcopy(error_observation_template)
                    observation["tool"] = tool_name
                    observation["retryable"] = retryable
                    print("回传错误 Observation:", json.dumps(observation, ensure_ascii=False, indent=2))
                    break

            if stop_reason is not None:
                break

            # Tool Message 是模型下一轮能看到的 Observation。
            tool_message = {
                "role": "tool",
                "tool_call_id": tool_call_id,
                "content": json.dumps(observation, ensure_ascii=False),
            }
            messages.append(tool_message)
            trace.record(
                "message_added",
                round=model_call_count,
                reason="tool_observation",
                message=tool_message,
                message_count=len(messages),
            )
            print(
                f"[Runtime] {tool_name} 本次 Tool Call 共实际尝试 {attempt_number} 次；"
                "已把一个最终 Tool Message 加入 Messages。"
            )

        if stop_reason is not None:
            break

        print("\n[Runtime] 上下文已更新，Runtime 允许进入下一轮。")

    # ============================================================
    # Step 9. 写入 Run 结束事件，并输出终端摘要
    # ============================================================
    task_now = tasks["vote-count"]
    instruction_changed = task_now["instruction"] != initial_instruction
    business_modified = task_now["version"] > initial_version and instruction_changed
    has_final_answer = bool(final_answer.strip())

    trace.record(
        "agent_run_stop",
        stop_reason=stop_reason,
        model_calls=model_call_count,
        tool_calls=total_tool_calls,
        tool_attempts=total_tool_attempts,
        runtime_auto_retries=runtime_auto_retry_count,
        update_task_attempts=update_attempt_count,
        has_final_answer=has_final_answer,
        final_answer=final_answer,
        business_modified=business_modified,
        instruction_changed=instruction_changed,
        final_tasks=deepcopy(tasks),
    )

    print("\n========== Agent Run 结束 ==========")
    print("Agent Run Stop Reason:", stop_reason)
    print("模型调用次数:", model_call_count, "/", MAX_MODEL_CALLS)
    print("工具调用请求次数:", total_tool_calls)
    print("工具实际执行尝试次数:", total_tool_attempts, "/", MAX_TOTAL_TOOL_ATTEMPTS)
    print("Runtime 自动重试次数:", runtime_auto_retry_count)
    print("update_task 实际执行次数:", update_attempt_count)
    print("模型最后一次 LLM Finish Reason:", last_finish_reason)
    print("模型最后一次是否请求工具:", last_model_requested_tools)
    print("是否产生最终回答:", has_final_answer)
    print("实际业务数据是否完成修改:", business_modified)
    print("题目初始 version:", initial_version)
    print("题目当前 version:", task_now["version"])
    print("最终回答:", final_answer if has_final_answer else "无")
    print("\n完整轨迹已写入:", trace.path)
    print(
        "[Runtime] Python 进程正常结束（退出码 0）；这只是程序退出状态，"
        "不代表用户任务成功。"
    )
