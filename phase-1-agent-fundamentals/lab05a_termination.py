"""Lab 05-A：Termination（终止）

实验目标：理解一次 Agent Run 为什么会结束，以及模型决策与 Runtime 控制之间的关系。
业务场景：将 vote-count 的 instruction 翻译为英文，保留原有 rubric，更新并校验题目。
核心知识点：模型主动结束、Runtime 强制停止、LLM Finish Reason、Agent Run Stop Reason、
任务是否真正完成。

重点观察：
1. 模型正常完成任务并返回回答。
2. 模型在任务失败后主动结束并报告失败。
3. 模型仍然请求调用工具，但 Runtime 强制停止。
4. LLM Finish Reason 与 Agent Run Stop Reason 的区别。
5. Agent Run 结束与用户任务完成之间的区别。
6. Python 进程退出状态与 Agent 任务结果之间的区别。

实验方法：只修改 EXPERIMENT_CASE，分别观察不同终止情况。
本实验不实现重复调用限制、重试策略、Token Budget、Timeout 和结构化 Trace。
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

# 记录初始业务状态，用于在 Agent Run 结束后判断任务是否真的被修改。
initial_instruction = tasks["vote-count"]["instruction"]
initial_version = tasks["vote-count"]["version"]

# 只修改这个常量，分别观察不同终止情况。
EXPERIMENT_CASE = "normal"

experiment_configs = {
    "normal": {"fail_update": False, "max_model_calls": 8},
    "failure": {"fail_update": True, "max_model_calls": 8},
    "force_stop": {"fail_update": True, "max_model_calls": 2},
}
if EXPERIMENT_CASE not in experiment_configs:
    raise SystemExit(f"未知实验场景：{EXPERIMENT_CASE}")

experiment_config = experiment_configs[EXPERIMENT_CASE]
fail_update = experiment_config["fail_update"]
max_model_calls = experiment_config["max_model_calls"]

# 工具失败时回传给模型的 Observation，沿用 Lab 04 的 actionable 风格。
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
def get_task(task_id):
    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    return deepcopy(tasks[task_id])


def update_task(task_id, instruction=None, rubric=None):
    # 是否失败由实验配置决定，不是模型能看到的字段。
    if fail_update:
        raise RuntimeError("实验故障：题目存储暂时不可用。")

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
# Step 7. Agent Loop：观察模型主动结束与 Runtime 强制停止
# ============================================================
if __name__ == "__main__":
    print("========== 实验配置 ==========")
    print("EXPERIMENT_CASE:", EXPERIMENT_CASE)
    print("fail_update:", fail_update)
    print("max_model_calls:", max_model_calls)

    round_number = 0
    final_answer = ""
    stop_reason = None
    last_finish_reason = "不可用"
    last_model_requested_tools = False

    while True:
        # Runtime 控制：在发起下一次模型调用前，检查调用次数上限。
        if round_number >= max_model_calls:
            stop_reason = "runtime_max_model_calls"
            print("\n========== Runtime 控制检查 ==========")
            print("当前已完成模型调用轮次:", round_number)
            print("最大允许模型调用次数:", max_model_calls)
            print("模型最后一次是否请求工具:", last_model_requested_tools)
            print("模型最后一次 LLM Finish Reason:", last_finish_reason)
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

        # 模型没有请求工具：Runtime 认为模型主动结束 Agent Run。
        # 注意：这只表示模型不再请求工具，不表示用户任务已经完成。
        if not last_model_requested_tools:
            final_answer = assistant_message.content or ""
            stop_reason = "model_no_tool_calls"
            print("[Runtime] 模型没有请求工具，Runtime 认为模型主动结束。")
            print("Runtime 是否允许继续执行: 否")
            break

        # 模型请求了工具：先把 Assistant Message 加入上下文，再执行工具。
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
                observation = deepcopy(error_observation_template)
                observation["tool"] = tool_name
                print("工具执行失败，回传 Observation:", json.dumps(observation, ensure_ascii=False, indent=2))

            # Tool Message 是模型下一轮能看到的 Observation。
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": json.dumps(observation, ensure_ascii=False),
                }
            )

        print("\n[Runtime] 工具结果或错误 Observation 已加入 Messages；Runtime 允许进入下一轮。")

    # ============================================================
    # Step 8. 汇总 Agent Run 结果：区分停止原因、任务完成与进程退出
    # ============================================================
    task_now = tasks["vote-count"]
    instruction_changed = task_now["instruction"] != initial_instruction
    business_modified = task_now["version"] > initial_version and instruction_changed
    has_final_answer = bool(final_answer.strip())

    print("\n========== Agent Run 结束 ==========")
    print("Agent Run Stop Reason:", stop_reason)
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

    print(
        "\n[Runtime] Agent Run 已结束。Python 进程仍将正常退出（退出码 0）；"
        "这只表示脚本没有异常退出，不代表用户任务成功。"
    )
