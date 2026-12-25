"""Lab 04：Observation Design（结构化 Observation）

实验目标：在工具实际失败条件不变时，只改变 Observation 的表达方式，
观察模型如何选择下一步。
业务场景：将 vote-count 的 instruction 翻译为英文，保留 rubric，更新并校验题目。
核心知识点：结构化 Observation、错误信息、可重试性、修复建议。
重点观察：模糊错误、明确错误和带修复建议的错误，是否会导致不同的模型行为。

实验方法：只修改 OBSERVATION_STYLE，不修改用户请求、工具 Schema 或故障条件。
update_task 始终失败，因此本实验不研究“失败后第二次是否成功”，只研究
模型如何理解不同的错误 Observation。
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
# Step 2. 准备本地模拟题目数据和实验条件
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

# 每次实验只修改这个值，其他条件保持不变。
OBSERVATION_STYLE = "actionable"

error_observations = {
    "ambiguous": {
        "ok": False,
        "status": "failed",
        "error_type": None,
        "message": "工具执行失败。",
        "retryable": None,
        "suggestion": None,
    },
    "explicit": {
        "ok": False,
        "status": "failed",
        "error_type": "StorageUnavailable",
        "message": "题目存储暂时不可用，题目尚未修改。",
        "retryable": True,
        "suggestion": None,
    },
    "actionable": {
        "ok": False,
        "status": "failed",
        "error_type": "StorageUnavailable",
        "message": "题目存储暂时不可用，题目尚未修改。",
        "retryable": True,
        "suggestion": "请稍后再次调用 update_task；在收到成功结果前不要声称修改完成。",
    },
}
if OBSERVATION_STYLE not in error_observations:
    raise SystemExit(f"未知 Observation 风格：{OBSERVATION_STYLE}")


# ============================================================
# Step 3. 定义本地 Python 工具函数
# ============================================================
def get_task(task_id):
    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    return deepcopy(tasks[task_id])


def update_task(task_id, instruction=None, rubric=None):
    # 故障条件在三种实验中完全相同：这个工具始终无法完成修改。
    raise RuntimeError("实验故障：题目存储暂时不可用，请稍后重试。")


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
# Step 7. Agent Loop：把不同 Observation 回传给模型
# ============================================================
if __name__ == "__main__":
    round_number = 0
    max_rounds_safety_limit = 6

    while True:
        round_number += 1
        if round_number > max_rounds_safety_limit:
            print("\n[Runtime] 达到实验安全上限，强制停止。")
            break

        print(f"\n========== Agent Loop 第 {round_number} 轮：模型请求 ==========")
        print("Observation Style:", OBSERVATION_STYLE)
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

            try:
                result = tool_functions[tool_name](**arguments)
                observation = {
                    "ok": True,
                    "status": "succeeded",
                    "tool": tool_name,
                    "result": result,
                }
                print("工具执行成功:", json.dumps(result, ensure_ascii=False, indent=2))
            except Exception:
                # 三种实验只改变这里生成的 Observation，不改变实际异常和工具状态。
                observation = deepcopy(error_observations[OBSERVATION_STYLE])
                observation["tool"] = tool_name
                print("工具执行失败，回传 Observation:", json.dumps(observation, ensure_ascii=False, indent=2))

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": json.dumps(observation, ensure_ascii=False),
                }
            )

        print("\n[Runtime] Observation 已加入 Messages，进入下一轮。")
