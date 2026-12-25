"""Lab 01：理解单次工具调用（Understanding Tool Calling）

实验目标：沿着两次独立的模型请求，分清模型提出的请求和 Python 执行的操作。
业务场景：查询 vote-count 的题目详情。
核心知识点：Messages、Tool Schema、Tool Call ID、Tool Message。
重点观察：对照两次请求的 Context，找出题面和评分标准第一次出现在哪里。
"""

import json
import os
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
# 这是 Python 程序持有的数据。稍后可以和实际发送给模型的 Messages 对照。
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
}


# ============================================================
# Step 3. 定义真实执行的 Python 工具函数
# ============================================================
def get_task(task_id):
    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    return tasks[task_id]


# ============================================================
# Step 4. 定义提供给模型的 Tools Schema
# ============================================================
# 模型看到的是工具的用途和参数约定。函数实现留在本地，供 Step 8 调用。
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_task",
            "description": "按题目 ID 查询本地题库，返回标题、题面、评分标准和版本。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "要查询的题目 ID"},
                },
                "required": ["task_id"],
                "additionalProperties": False,
            },
        },
    }
]


# ============================================================
# Step 5. 构造初始 Messages
# ============================================================
messages = [
    {"role": "system", "content": "你是题库助手。请依据本地题库的真实记录回答，无法确认的内容请明确说明，不要编造。"},
    {"role": "user", "content": "查询 vote-count 的题目详情。"},
]


if __name__ == "__main__":
    # ============================================================
    # Step 6. 第一次调用模型
    # ============================================================
    print("========== 第一次模型请求 ==========")
    print("Model:", model)
    print("Messages:", json.dumps(messages, ensure_ascii=False, indent=2))
    print("Tools:", json.dumps(tools, ensure_ascii=False, indent=2))

    # auto 允许模型直接回答，也允许它提出工具调用请求。
    first_response = client.chat.completions.create(
        model=model,
        messages=messages,
        tools=tools,
        tool_choice="auto",
    )

    print("\n========== 第一次模型响应 ==========")
    if not first_response.choices:
        raise SystemExit("服务未返回可用的模型响应。")
    first_choice = first_response.choices[0]
    assistant_message = first_choice.message
    print(assistant_message.model_dump_json(indent=2, exclude_unset=True))
    print("Finish Reason:", first_choice.finish_reason or "不可用")

    # ============================================================
    # Step 7. 提取 Tool Calls、Tool Call ID 和 Arguments
    # ============================================================
    # 只执行一次是本实验的限制，不是 Chat Completions 的协议限制。
    if not assistant_message.tool_calls:
        print("[程序] 模型没有请求工具。本次没有查询本地题库，到此结束。")
        raise SystemExit(0)
    if len(assistant_message.tool_calls) > 1:
        print("[程序] 模型请求了多次调用。Lab 01 只研究单次调用，本次全部不执行。")
        raise SystemExit(0)
    if first_choice.finish_reason in ("length", "content_filter"):
        raise SystemExit("[程序] 响应可能不完整，不执行工具。")

    tool_call = assistant_message.tool_calls[0]
    if tool_call.type != "function" or not tool_call.id:
        raise SystemExit("[程序] 需要带 ID 的函数调用。")

    tool_name = tool_call.function.name
    tool_call_id = tool_call.id
    print("\n========== 工具调用请求（模型） ==========")
    print("工具名称:", tool_name)
    print("Tool Call ID:", tool_call_id)
    print("原始 Arguments:", tool_call.function.arguments)

    # 协议中的 arguments 是 JSON 字符串，不能直接当作 Python 函数参数。
    try:
        arguments = json.loads(tool_call.function.arguments)
    except (json.JSONDecodeError, TypeError):
        raise SystemExit("[程序] 工具参数不是有效的 JSON。") from None

    # ============================================================
    # Step 8. 执行本地工具函数
    # ============================================================
    # Schema 描述期望的输入；是否允许执行，仍由本地程序检查。
    if tool_name != "get_task":
        raise SystemExit("[程序] 本实验只开放 get_task。")
    if not isinstance(arguments, dict) or set(arguments) != {"task_id"}:
        raise SystemExit("[程序] 工具参数必须是只含 task_id 的对象。")
    if not isinstance(arguments["task_id"], str) or not arguments["task_id"].strip():
        raise SystemExit("[程序] task_id 必须是非空字符串。")

    print("[程序] 调用 get_task，参数:", json.dumps(arguments, ensure_ascii=False))
    result = get_task(**arguments)
    print("\n========== 工具执行结果（本地 Python） ==========")
    print(json.dumps(result, ensure_ascii=False, indent=2))

    # ============================================================
    # Step 9. 将 Assistant Message 和 Tool Message 追加到上下文
    # ============================================================
    # Assistant Message 保留模型刚才提出的调用，包括名称、参数和调用 ID。
    messages.append(assistant_message.model_dump(exclude_unset=True))

    # Tool Message 承载本地执行结果（Observation）。
    # 协议用 tool_call_id 对应上面的调用；这里选择把题目详情编码为 JSON 文本。
    tool_message = {
        "role": "tool",
        "tool_call_id": tool_call_id,
        "content": json.dumps(result, ensure_ascii=False),
    }
    messages.append(tool_message)

    print("\n========== 更新后的上下文（第二次模型请求） ==========")
    print("Messages:", json.dumps(messages, ensure_ascii=False, indent=2))

    # ============================================================
    # Step 10. 第二次调用模型并观察最终响应
    # ============================================================
    # 保持工具和选择方式不变，观察模型拿到新 Context 后实际返回什么。
    second_response = client.chat.completions.create(
        model=model,
        messages=messages,
        tools=tools,
        tool_choice="auto",
    )

    print("\n========== 第二次模型响应 ==========")
    if not second_response.choices:
        raise SystemExit("服务未返回可用的模型响应。")
    second_choice = second_response.choices[0]
    print(second_choice.message.model_dump_json(indent=2, exclude_unset=True))
    print("Finish Reason:", second_choice.finish_reason or "不可用")

    if second_choice.message.tool_calls:
        print("[程序] 模型仍请求调用工具。Lab 01 只执行一次工具，不再继续。")
    elif second_choice.finish_reason != "stop":
        print("[程序] 未收到正常结束标记，请勿把上面的内容当作完整回答。")
