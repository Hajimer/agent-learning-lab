"""Lab 03：工具执行失败（Tool Execution Failure）

实验目标：观察工具执行失败后，模型如何根据错误 Observation 选择下一步。
业务场景：将 vote-count 的 instruction 翻译为英文，保留 rubric，更新并校验题目。
核心知识点：异常捕获、错误反馈、模型自主重试、程序不自动重试。
重点观察：工具函数抛出的异常如何变成 Tool Message；模型是否重试、修改参数、
选择其他工具，或错误地声称任务成功。

本实验会让 update_task 第一次执行时故意失败。Runtime 捕获异常并把错误回传给模型，
但不会在 Python 程序中再次调用 update_task。后续是否重试，由模型自行决定。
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
# Step 2. 准备本地模拟题目数据和实验状态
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

# 这是实验故障的状态，不是模型能看到的变量。
update_attempt_count = 0


# ============================================================
# Step 3. 定义本地 Python 工具函数
# ============================================================
def get_task(task_id):
    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    return deepcopy(tasks[task_id])


def update_task(task_id, instruction=None, rubric=None):
    global update_attempt_count

    # 第一次真正进入 update_task 时主动制造异常。
    # 这不是参数错误，而是工具执行过程本身失败。
    update_attempt_count += 1
    if update_attempt_count == 1:
        raise RuntimeError("实验故障：题目存储暂时不可用，请稍后重试。")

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
            "工具可能执行失败；如果收到错误 Observation，请如实处理，"
            "不要声称一个没有成功完成的修改已经成功。"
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
# Step 7. Agent Loop：捕获工具异常并回传错误 Observation
# ============================================================
if __name__ == "__main__":
    round_number = 0
    max_rounds_safety_limit = 8

    while True:
        round_number += 1
        if round_number > max_rounds_safety_limit:
            print("\n[Runtime] 达到本实验的安全上限，停止循环。")
            print("[Runtime] 这不是模型主动结束，而是程序强制停止。")
            break

        print(f"\n========== Agent Loop 第 {round_number} 轮：模型请求 ==========")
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
        print(f"\n========== Agent Loop 第 {round_number} 轮：模型响应 ==========")
        print(assistant_message.model_dump_json(indent=2, exclude_unset=True))
        print("Finish Reason:", choice.finish_reason or "不可用")

        if not assistant_message.tool_calls:
            print("\n========== Agent Loop 结束：模型返回最终回答 ==========")
            print(assistant_message.content or "模型没有返回文本内容。")
            break

        messages.append(assistant_message.model_dump(exclude_unset=True))

        for tool_call in assistant_message.tool_calls:
            tool_name = tool_call.function.name
            tool_call_id = tool_call.id
            raw_arguments = tool_call.function.arguments

            print("\n---------- Runtime 准备执行工具 ----------")
            print("工具名称:", tool_name)
            print("Tool Call ID:", tool_call_id)
            print("原始 Arguments:", raw_arguments)

            if tool_name not in tool_functions:
                raise SystemExit(f"[Runtime] 未注册工具：{tool_name}")
            try:
                arguments = json.loads(raw_arguments)
            except (json.JSONDecodeError, TypeError):
                raise SystemExit("[Runtime] 工具参数不是有效的 JSON。") from None
            if not isinstance(arguments, dict):
                raise SystemExit("[Runtime] 工具参数必须是 JSON 对象。")

            print("[Runtime] 通过工具映射表执行:", tool_name)
            try:
                result = tool_functions[tool_name](**arguments)
                observation = {
                    "ok": True,
                    "tool": tool_name,
                    "result": result,
                }
                print("工具执行成功:", json.dumps(result, ensure_ascii=False, indent=2))
            except Exception as exc:
                # Runtime 捕获工具异常，并将可读错误作为 Observation 回传。
                # 这里没有再次调用工具；下一步交给模型决定。
                observation = {
                    "ok": False,
                    "tool": tool_name,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }
                print("工具执行失败:", json.dumps(observation, ensure_ascii=False, indent=2))
                print("[Runtime] 不自动重试，仅把错误 Observation 回传给模型。")

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": json.dumps(observation, ensure_ascii=False),
                }
            )

        print("\n[Runtime] 已将工具结果或错误 Observation 追加到 Messages，进入下一轮。")
