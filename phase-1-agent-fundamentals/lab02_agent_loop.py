"""Lab 02：Agent Loop（Multi-step Agent Loop）

实验目标：把 Lab 01 中手写的两次模型请求，演变成可以继续运行的 Agent Loop。
业务场景：将 vote-count 的题面翻译为英文，保留原有评分标准，修改后进行校验。
核心知识点：while 循环、工具映射表、上下文累积、工具之间的数据依赖。
重点观察：模型每一轮根据新的 Observation 选择下一步；Runtime 不预设工具调用顺序。

本实验只新增 while 循环和工具映射表。异常恢复、结构化 Observation、
完整终止策略等问题，留到后续 Lab 再分别引入。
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
# Step 2. 准备本地模拟题目数据
# ============================================================
# 这份数据只存在于 Python 进程中。每次运行都会从这个初始状态开始。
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


# ============================================================
# Step 3. 定义本地 Python 工具函数
# ============================================================
def get_task(task_id):
    """读取题目详情。这是模型请求后由 Python 实际执行的操作。"""
    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    return deepcopy(tasks[task_id])


def update_task(task_id, instruction=None, rubric=None):
    """修改题目内容，并返回修改前后的状态。"""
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
    """执行确定性的本地校验，不判断英文翻译质量。"""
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
# Schema 只告诉模型“有哪些工具、工具做什么、参数长什么样”。
# Python 函数实现和工具执行权仍然在 Runtime 一侧。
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
# Lab 01 只有一个工具，可以直接写 get_task(...)。
# 现在工具变多，Runtime 需要根据模型返回的 name 找到对应的 Python 函数。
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
            "只有在获得工具结果后，才能声称任务完成；不要编造工具没有返回的信息。"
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
# Step 7. Agent Loop：不断请求模型、执行工具、追加 Observation
# ============================================================
# 本实验的核心变化：不再把“第二次模型请求”写死。
# 模型返回 tool_calls 时，Runtime 执行工具并回到循环顶部。
# 模型返回普通 content 时，Runtime 认为模型主动结束。
if __name__ == "__main__":
    round_number = 0
    max_rounds_safety_limit = 8

    while True:
        round_number += 1
        if round_number > max_rounds_safety_limit:
            print("\n[Runtime] 达到本实验的安全上限，停止循环。")
            print("这只是防止实验配置错误导致无限等待；终止策略不是本 Lab 的学习重点。")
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

        # 无 tool_calls 表示模型这轮直接生成了回答，Runtime 结束循环。
        if not assistant_message.tool_calls:
            print("\n========== Agent Loop 结束：模型返回最终回答 ==========")
            print(assistant_message.content or "模型没有返回文本内容。")
            break

        # Assistant Message 必须先进入上下文，表示模型刚才请求了哪些工具。
        messages.append(assistant_message.model_dump(exclude_unset=True))

        # 一轮中每个 Tool Call 都由 Runtime 按名称分发到本地函数。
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
            result = tool_functions[tool_name](**arguments)
            print("工具执行结果:", json.dumps(result, ensure_ascii=False, indent=2))

            # Tool Message 是 Observation。它会成为下一轮模型请求的一部分。
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )

        print("\n[Runtime] 已将 Assistant Message 和 Tool Message 追加到 Messages，进入下一轮。")
