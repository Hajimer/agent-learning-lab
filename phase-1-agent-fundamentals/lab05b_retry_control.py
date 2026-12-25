"""Lab 05-B：Retry Control（重试控制）

实验目标：在保持 Agent Loop 和模型自主决策不变的前提下，引入 Runtime 的程序级自动重试，
观察它与模型自主重试的区别。
业务场景：将 vote-count 的 instruction 翻译为英文，保留原有 rubric，更新并校验题目。
核心知识点：Runtime 自动重试、模型自主重试、retryable、最大工具尝试次数、Tool Call 与实际执行次数的区别。

重点观察：
1. Runtime 自动重试发生在一次 Tool Call 的内部，不会额外请求模型。
2. Runtime 自动重试成功后，模型只收到最终成功的 Observation，看不到中间的失败尝试。
3. Runtime 自动重试有次数上限；耗尽后仍要把失败 Observation 回传给模型。
4. Runtime 自动重试不能替代模型自主重试；模型仍可能在下一轮再次请求工具。

实验方法：只修改 EXPERIMENT_CASE，对比三种场景：
- model_retry：每个 Tool Call 最多执行 1 次（不自动重试）；update_task 第一次失败、后续成功。
  模型收到失败 Observation 后，需要自己决定是否再次请求 update_task。
- runtime_retry：每个 Tool Call 最多执行 2 次；其余条件与 model_retry 相同。
  观察 Runtime 在同一 Tool Call 内自动重试后，Messages 和模型行为有什么变化。
- runtime_retry_exhausted：update_task 在实验内始终失败；观察自动重试次数耗尽后模型收到什么。

本实验不实现指数退避、随机抖动、Timeout、Token Budget 或完整 Trace。
"""

import json
import os
from copy import deepcopy
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI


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

initial_instruction = tasks["vote-count"]["instruction"]
initial_version = tasks["vote-count"]["version"]

# 只修改 EXPERIMENT_CASE，分别在三种场景之间切换。
EXPERIMENT_CASE = "runtime_retry_exhausted"

experiment_configs = {
    "model_retry": {
        "max_tool_attempts": 1,
        "update_failures_before_success": 1,
        "max_model_calls": 8,
    },
    "runtime_retry": {
        "max_tool_attempts": 2,
        "update_failures_before_success": 1,
        "max_model_calls": 8,
    },
    "runtime_retry_exhausted": {
        "max_tool_attempts": 2,
        "update_failures_before_success": 999,
        "max_model_calls": 8,
    },
}
if EXPERIMENT_CASE not in experiment_configs:
    raise SystemExit(f"未知实验场景：{EXPERIMENT_CASE}")

experiment_config = experiment_configs[EXPERIMENT_CASE]

# max_tool_attempts 表示每个 Tool Call 最多由 Runtime 实际执行几次，包含第一次。
# 例如 2 表示首次失败后最多自动重试 1 次。
max_tool_attempts = experiment_config["max_tool_attempts"]
# update_task 前多少次实际执行会失败；之后的执行才成功。
update_failures_before_success = experiment_config["update_failures_before_success"]
max_model_calls = experiment_config["max_model_calls"]

# 实验故障计数器：只在当前 Python 进程内有效。
update_attempt_count = 0

# 工具失败时回传给模型的 Observation。
error_observation_template = {
    "ok": False,
    "status": "failed",
    "error_type": "StorageUnavailable",
    "message": "题目存储暂时不可用，题目尚未修改。",
    "retryable": True,
    "suggestion": "请稍后再次调用 update_task；在收到成功结果前不要声称修改完成。",
}


# ============================================================
# Step 3. 定义本地 Python 工具函数
# ============================================================
class ToolExecutionError(RuntimeError):
    """工具执行异常，通过 retryable 告诉 Runtime 这类错误是否值得自动重试。"""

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

    # 前若干次实际执行模拟瞬时故障，用于观察 Runtime 自动重试。
    if update_attempt_count <= update_failures_before_success:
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
# Step 4. 定义提供给模型的 Tools Schema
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
# Step 5. 建立工具映射表
# ============================================================
tool_functions = {
    "get_task": get_task,
    "update_task": update_task,
    "validate_task": validate_task,
}


# ============================================================
# Step 6. 构造初始 Messages
# ============================================================
messages = [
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


# ============================================================
# Step 7. Agent Loop：Runtime 自动重试与模型自主重试
# ============================================================
if __name__ == "__main__":
    print("========== 实验配置 ==========")
    print("EXPERIMENT_CASE:", EXPERIMENT_CASE)
    print("max_tool_attempts:", max_tool_attempts)
    print("update_failures_before_success:", update_failures_before_success)
    print("max_model_calls:", max_model_calls)

    round_number = 0
    final_answer = ""
    stop_reason = None
    last_finish_reason = "不可用"
    last_model_requested_tools = False

    # 用于最后总结：Tool Call 请求次数、实际执行次数和 Runtime 自动重试次数并不相同。
    total_tool_calls = 0
    total_tool_attempts = 0
    runtime_auto_retry_count = 0

    while True:
        if round_number >= max_model_calls:
            stop_reason = "runtime_max_model_calls"
            print("\n========== Runtime 控制检查 ==========")
            print("当前已完成模型调用轮次:", round_number)
            print("最大允许模型调用次数:", max_model_calls)
            print("[Runtime] Runtime 不再允许继续调用模型，强制停止 Agent Run。")
            break

        round_number += 1
        print(f"\n========== 第 {round_number} 次模型调用：请求 ==========")
        print("Messages:", json.dumps(messages, ensure_ascii=False, indent=2))

        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
        )

        if not response.choices:
            raise SystemExit("服务未返回可用的模型响应。")

        choice = response.choices[0]
        assistant_message = choice.message
        last_finish_reason = choice.finish_reason or "不可用"
        last_model_requested_tools = bool(assistant_message.tool_calls)

        print(f"\n========== 第 {round_number} 次模型调用：响应 ==========")
        print(assistant_message.model_dump_json(indent=2, exclude_unset=True))
        print("LLM Finish Reason:", last_finish_reason)
        print("模型是否请求工具:", last_model_requested_tools)

        if not last_model_requested_tools:
            final_answer = assistant_message.content or ""
            stop_reason = "model_no_tool_calls"
            print("[Runtime] 模型没有请求工具，Runtime 认为模型主动结束。")
            break

        # 一次模型响应中的工具调用请求，先加入上下文。
        messages.append(assistant_message.model_dump(exclude_unset=True))

        for tool_call in assistant_message.tool_calls:
            total_tool_calls += 1
            tool_name = tool_call.function.name
            tool_call_id = tool_call.id
            print("\n---------- Runtime 准备执行工具 ----------")
            print("工具名称:", tool_name)
            print("Tool Call ID:", tool_call_id)
            print("原始 Arguments:", tool_call.function.arguments)

            if tool_name not in tool_functions:
                raise SystemExit(f"[Runtime] 未注册工具：{tool_name}")
            try:
                arguments = json.loads(tool_call.function.arguments)
            except (json.JSONDecodeError, TypeError):
                raise SystemExit("[Runtime] 工具参数不是有效的 JSON。") from None

            observation = None

            # Runtime 自动重试：同一个 Tool Call 可以在内部执行多次，
            # 但最多 max_tool_attempts 次；中间失败不会单独生成 Tool Message。
            for attempt_number in range(1, max_tool_attempts + 1):
                total_tool_attempts += 1
                if attempt_number > 1:
                    runtime_auto_retry_count += 1

                print(
                    f"\n[Runtime] {tool_name} 第 {attempt_number}/{max_tool_attempts} 次执行尝试"
                )
                try:
                    result = tool_functions[tool_name](**arguments)
                    observation = {
                        "ok": True,
                        "status": "succeeded",
                        "tool": tool_name,
                        "result": result,
                    }
                    print("工具执行成功:", json.dumps(result, ensure_ascii=False, indent=2))
                    break
                except Exception as exc:
                    retryable = getattr(exc, "retryable", False)
                    print(f"工具执行失败: {type(exc).__name__}: {exc} (retryable={retryable})")

                    if retryable and attempt_number < max_tool_attempts:
                        print(
                            "[Runtime] 错误可重试且还有尝试次数：自动再次调用同一个工具。"
                            "本次失败不会作为 Tool Message 回传给模型。"
                        )
                        continue

                    if retryable:
                        print("[Runtime] 自动重试次数已耗尽，不再尝试。")
                    else:
                        print("[Runtime] 错误不可重试，不进行自动重试。")

                    observation = deepcopy(error_observation_template)
                    observation["tool"] = tool_name
                    observation["retryable"] = retryable
                    print(
                        "回传错误 Observation:",
                        json.dumps(observation, ensure_ascii=False, indent=2),
                    )
                    break

            print(
                f"[Runtime] {tool_name} 本次 Tool Call 共实际尝试 {attempt_number} 次；"
                "只把一个最终 Observation 加入 Messages。"
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": json.dumps(observation, ensure_ascii=False),
                }
            )

        print("\n[Runtime] 最终 Observation 已加入 Messages；Runtime 允许进入下一轮。")

    # ============================================================
    # Step 8. 汇总 Agent Run 结果
    # ============================================================
    task_now = tasks["vote-count"]
    instruction_changed = task_now["instruction"] != initial_instruction
    business_modified = task_now["version"] > initial_version and instruction_changed
    has_final_answer = bool(final_answer.strip())

    print("\n========== Agent Run 结束 ==========")
    print("Agent Run Stop Reason:", stop_reason)
    print("模型调用次数:", round_number)
    print("工具调用请求次数:", total_tool_calls)
    print("工具实际执行尝试次数:", total_tool_attempts)
    print("Runtime 自动重试次数:", runtime_auto_retry_count)
    print("update_task 实际执行次数:", update_attempt_count)
    print("模型最后一次 LLM Finish Reason:", last_finish_reason)
    print("模型最后一次是否请求工具:", last_model_requested_tools)
    print("是否产生最终回答:", has_final_answer)
    print("实际业务数据是否完成修改:", business_modified)
    print("题目初始 version:", initial_version)
    print("题目当前 version:", task_now["version"])
    print("instruction 是否变化:", instruction_changed)
    if has_final_answer:
        print("最终回答:", final_answer)
    else:
        print("最终回答: 无（模型最后一次仍在请求工具，Runtime 强制停止）")
