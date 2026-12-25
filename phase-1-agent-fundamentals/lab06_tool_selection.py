"""Lab 06：Tool Selection（工具选择）

实验目标：观察模型如何根据工具名称、描述、参数 Schema 和可用工具集合选择工具。
业务场景：查询 vote-count 的完整题目详情（instruction 和 rubric）。
核心知识点：Tool Schema、工具描述、参数描述、可用工具集合、模型自主选择。

重点观察：
1. 模型看到的只有工具名称、描述、参数 Schema，不是 Python 函数实现。
2. 功能相似的工具同时可用时，模型依据什么信息选择。
3. 改变工具名称、描述或可用工具集合后，模型的选择是否变化。
4. Runtime 只负责暴露工具和执行被选中的工具，不硬编码调用顺序。

实验场景：通过 EXPERIMENT_CASE 切换：
- baseline：工具名称与描述清晰，三个工具都可用。
- misleading_name：交换 get_task 与 get_task_summary 的可见名称，但保留各自描述。
- vague_descriptions：三个工具的描述都变成模糊的“获取题目相关信息”。
- full_tool_removed：移除能返回完整题面的 get_task，只保留摘要和搜索工具。

说明：实际行为取决于模型和当前上下文，一次运行不能直接总结为普遍规律。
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
    },
    "sales-summary": {
        "task_id": "sales-summary",
        "title": "门店月度净销售额",
        "instruction": "从交易明细中筛选 2026 年 4 月的记录，按门店汇总销售减退款，按净额降序输出并保留两位小数。",
        "rubric": "总分 10 分：月份筛选 2 分，分店汇总和退款处理 5 分，排序及金额格式 3 分。",
        "version": 1,
    },
    "document-classification": {
        "task_id": "document-classification",
        "title": "客服工单分流",
        "instruction": "根据工单正文将工单标为退款、物流、其他之一；同时涉及退款和物流时优先退款。",
        "rubric": "总分 10 分：分类准确 6 分，多意图优先级正确 2 分，编号和顺序完整 2 分。",
        "version": 1,
    },
}

# 只修改这里，切换工具选择实验场景。
EXPERIMENT_CASE = "full_tool_removed"
MAX_MODEL_CALLS = 6


# ============================================================
# Step 3. 定义本地 Python 工具函数
# ============================================================
def get_task(task_id):
    """返回题目的完整详情，包括 instruction 和 rubric。"""
    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    return deepcopy(tasks[task_id])


def get_task_summary(task_id):
    """只返回题目摘要，不包含 instruction 和 rubric。"""
    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    task = tasks[task_id]
    return {
        "task_id": task["task_id"],
        "title": task["title"],
        "version": task["version"],
    }


def search_tasks(keyword):
    """按关键词搜索题目，只返回匹配题目的摘要列表。"""
    keyword_lower = keyword.lower()
    matches = []
    for task in tasks.values():
        searchable = f"{task['task_id']} {task['title']} {task['instruction']} {task['rubric']}".lower()
        if keyword_lower in searchable:
            matches.append(
                {
                    "task_id": task["task_id"],
                    "title": task["title"],
                    "version": task["version"],
                }
            )
    return {"keyword": keyword, "matches": matches}


# ============================================================
# Step 4. 定义基础 Tools Schema
# ============================================================
# 模型看到的是这些描述和参数 Schema，而不是下面的 Python 函数实现。
baseline_tools = {
    "get_task": {
        "type": "function",
        "function": {
            "name": "get_task",
            "description": "按精确的 task_id 查询题目完整详情，包括题面 instruction、评分标准 rubric 和 version。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "精确的题目 ID，例如 vote-count"},
                },
                "required": ["task_id"],
                "additionalProperties": False,
            },
        },
    },
    "get_task_summary": {
        "type": "function",
        "function": {
            "name": "get_task_summary",
            "description": "按 task_id 查询题目摘要，只返回 task_id、title 和 version，不包含 instruction 和 rubric。",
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
    "search_tasks": {
        "type": "function",
        "function": {
            "name": "search_tasks",
            "description": "按关键词搜索题目，返回匹配题目的摘要列表，不包含完整题面和评分标准。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "搜索关键词"},
                },
                "required": ["keyword"],
                "additionalProperties": False,
            },
        },
    },
}


# ============================================================
# Step 5. 根据实验场景选择模型可见的工具集合
# ============================================================
if EXPERIMENT_CASE == "baseline":
    tools = [deepcopy(baseline_tools[name]) for name in ["get_task", "get_task_summary", "search_tasks"]]
    tool_functions = {
        "get_task": get_task,
        "get_task_summary": get_task_summary,
        "search_tasks": search_tasks,
    }
elif EXPERIMENT_CASE == "misleading_name":
    # 只交换模型可见的工具名称；描述、参数 Schema 和实际实现保持对应关系。
    tools = [deepcopy(baseline_tools[name]) for name in ["get_task", "get_task_summary", "search_tasks"]]
    tools[0]["function"]["name"] = "get_task_summary"
    tools[1]["function"]["name"] = "get_task"
    tool_functions = {
        "get_task_summary": get_task,
        "get_task": get_task_summary,
        "search_tasks": search_tasks,
    }
elif EXPERIMENT_CASE == "vague_descriptions":
    tools = [deepcopy(baseline_tools[name]) for name in ["get_task", "get_task_summary", "search_tasks"]]
    for tool in tools:
        tool["function"]["description"] = "获取题目相关信息。"
    tool_functions = {
        "get_task": get_task,
        "get_task_summary": get_task_summary,
        "search_tasks": search_tasks,
    }
elif EXPERIMENT_CASE == "full_tool_removed":
    # 移除能返回完整题面的工具，只保留摘要和搜索工具。
    tools = [deepcopy(baseline_tools[name]) for name in ["get_task_summary", "search_tasks"]]
    tool_functions = {
        "get_task_summary": get_task_summary,
        "search_tasks": search_tasks,
    }
else:
    raise SystemExit(f"未知实验场景：{EXPERIMENT_CASE}")


# ============================================================
# Step 6. 构造初始 Messages
# ============================================================
messages = [
    {
        "role": "system",
        "content": (
            "你是题目管理助手。请使用可用工具回答用户问题。"
            "如果当前工具无法提供所需信息，请如实说明，不要编造工具没有返回的内容。"
        ),
    },
    {
        "role": "user",
        "content": "查询 vote-count 的完整题目详情，包括题面 instruction 和评分标准 rubric。",
    },
]


# ============================================================
# Step 7. Agent Loop：观察模型实际选择的工具
# ============================================================
if __name__ == "__main__":
    print("========== 实验配置 ==========")
    print("EXPERIMENT_CASE:", EXPERIMENT_CASE)
    print("MAX_MODEL_CALLS:", MAX_MODEL_CALLS)
    print("\n========== 模型可见的工具 ==========")
    for tool in tools:
        function = tool["function"]
        print("-", function["name"], ":", function["description"])

    tool_call_history = []
    model_call_count = 0
    final_answer = ""
    stop_reason = None

    while True:
        if model_call_count >= MAX_MODEL_CALLS:
            stop_reason = "runtime_max_model_calls"
            print("\n[Runtime] 达到最大模型调用次数，停止。")
            break

        model_call_count += 1
        print(f"\n========== 第 {model_call_count} 次模型调用：请求 ==========")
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
        print(f"\n========== 第 {model_call_count} 次模型调用：响应 ==========")
        print(assistant_message.model_dump_json(indent=2, exclude_unset=True))
        print("LLM Finish Reason:", choice.finish_reason or "不可用")

        if not assistant_message.tool_calls:
            final_answer = assistant_message.content or ""
            stop_reason = "model_no_tool_calls"
            print("\n========== 模型返回最终回答 ==========")
            print(final_answer)
            break

        chosen_names = [tool_call.function.name for tool_call in assistant_message.tool_calls]
        print("模型选择的工具:", chosen_names)
        tool_call_history.append(chosen_names)
        messages.append(assistant_message.model_dump(exclude_unset=True))

        for tool_call in assistant_message.tool_calls:
            tool_name = tool_call.function.name
            tool_call_id = tool_call.id

            print("\n---------- Runtime 执行模型选择的工具 ----------")
            print("工具名称:", tool_name)
            print("Tool Call ID:", tool_call_id)
            print("原始 Arguments:", tool_call.function.arguments)

            if tool_name not in tool_functions:
                raise SystemExit(f"[Runtime] 模型请求了未提供的工具：{tool_name}")
            try:
                arguments = json.loads(tool_call.function.arguments)
            except (json.JSONDecodeError, TypeError):
                raise SystemExit("[Runtime] 工具参数不是有效的 JSON。") from None

            result = tool_functions[tool_name](**arguments)
            print("工具执行结果:", json.dumps(result, ensure_ascii=False, indent=2))

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )

    print("\n========== Agent Run 结束 ==========")
    print("EXPERIMENT_CASE:", EXPERIMENT_CASE)
    print("Agent Run Stop Reason:", stop_reason)
    print("模型调用次数:", model_call_count)
    print("每轮模型选择的工具:", json.dumps(tool_call_history, ensure_ascii=False))
    print("是否产生最终回答:", bool(final_answer.strip()))
