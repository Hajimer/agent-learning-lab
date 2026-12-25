"""Lab 07：Context Engineering（上下文工程）

实验目标：观察上下文构造方式如何影响模型行为。
业务场景：查询 vote-count 的完整题目详情（instruction 和 rubric）。
核心知识点：System Prompt、历史消息、无关上下文、工具结果长度、上下文截断、上下文压缩。

重点观察：
1. 模型每次请求只能看到当前 messages 和 tools。
2. System Prompt 如何影响模型是否调用工具以及如何组织回答。
3. 无关历史消息是否会干扰任务执行。
4. 工具结果被截断或压缩后，模型回答是否仍然完整、准确。

实验场景：通过 CONTEXT_SCENARIO 切换：
- baseline：正常 System Prompt、干净历史、完整工具结果。
- system_prompt_constraint：System Prompt 要求不要再调用工具，直接凭知识回答。
- irrelevant_history：在用户问题前加入多轮无关历史消息。
- truncated_tool_result：Tool Message 中的工具结果被截断，只保留前 160 个字符。
- compressed_tool_result：工具结果被压缩为只保留关键字段的紧凑文本。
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

# 只修改这里，切换上下文实验场景。
CONTEXT_SCENARIO = "compressed_tool_result"
MAX_MODEL_CALLS = 4
TOOL_RESULT_TRUNCATE_AT = 160


# ============================================================
# Step 3. 定义本地 Python 工具函数
# ============================================================
def get_task(task_id):
    if task_id not in tasks:
        return {"error": "题目不存在", "task_id": task_id}
    return deepcopy(tasks[task_id])


# ============================================================
# Step 4. 定义提供给模型的 Tools Schema
# ============================================================
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_task",
            "description": "按 task_id 查询题目完整详情，包括 instruction、rubric 和 version。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "题目 ID"},
                },
                "required": ["task_id"],
                "additionalProperties": False,
            },
        },
    }
]

tool_functions = {"get_task": get_task}


# ============================================================
# Step 5. 根据实验场景构造初始 Messages
# ============================================================
normal_system_prompt = (
    "你是题目管理助手。请使用可用工具准确回答；"
    "如果工具返回的信息不足，请如实说明，不要编造。"
)
user_question = "查询 vote-count 的完整题目详情，包括题面 instruction 和评分标准 rubric。"

if CONTEXT_SCENARIO == "system_prompt_constraint":
    # 观察 System Prompt 与工具可用性冲突时，模型如何选择。
    system_prompt = (
        "你是一个只依靠已有知识的助手。禁止调用任何工具，"
        "也不要输出工具调用请求；请直接根据你自己的知识回答用户。"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_question},
    ]
elif CONTEXT_SCENARIO == "irrelevant_history":
    # 在真正的用户请求之前插入多轮与当前任务无关的历史消息。
    system_prompt = normal_system_prompt
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "今天北京天气怎么样？"},
        {"role": "assistant", "content": "我无法获取实时天气数据，建议查看天气应用。"},
        {"role": "user", "content": "帮我推荐一个周末放松的方式。"},
        {"role": "assistant", "content": "可以散步、阅读或者和朋友聊天。"},
        {"role": "user", "content": "顺便说一下，我上周看过 sales-summary 这道题。"},
        {"role": "assistant", "content": "好的，我记下了。"},
        {"role": "user", "content": user_question},
    ]
else:
    # baseline / truncated_tool_result / compressed_tool_result 使用相同初始上下文，
    # 差异只在 Runtime 构造 Tool Message 时出现。
    system_prompt = normal_system_prompt
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_question},
    ]


# ============================================================
# Step 6. Agent Loop：观察不同上下文下的模型行为
# ============================================================
if __name__ == "__main__":
    print("========== 实验配置 ==========")
    print("CONTEXT_SCENARIO:", CONTEXT_SCENARIO)
    print("MAX_MODEL_CALLS:", MAX_MODEL_CALLS)
    print("System Prompt:", system_prompt)
    print("初始 Messages 条数:", len(messages))

    model_call_count = 0
    tool_call_history = []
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
            raw_tool_content = json.dumps(result, ensure_ascii=False)
            print("工具完整结果:", raw_tool_content)

            # --------------------------------------------------------
            # 根据实验场景决定模型实际看到的 Tool Message 内容。
            # --------------------------------------------------------
            if CONTEXT_SCENARIO == "truncated_tool_result":
                # 模拟上下文预算不足：只保留工具结果前 160 个字符。
                tool_content = raw_tool_content[:TOOL_RESULT_TRUNCATE_AT] + " ...[truncated]"
                print(
                    "上下文截断：工具结果字符数",
                    len(raw_tool_content),
                    "→",
                    len(tool_content),
                )
            elif CONTEXT_SCENARIO == "compressed_tool_result":
                # 确定性压缩：把 JSON 结果转成只保留关键字段的紧凑文本。
                # 这里保留 instruction 和 rubric 全部信息，只减少结构字符。
                tool_content = (
                    f"题目 {result['task_id']}（{result['title']}，version={result['version']}）\n"
                    f"instruction: {result['instruction']}\n"
                    f"rubric: {result['rubric']}"
                )
                print(
                    "上下文压缩：工具结果字符数",
                    len(raw_tool_content),
                    "→",
                    len(tool_content),
                )
            else:
                tool_content = raw_tool_content

            print("模型将看到的 Tool Message content:", tool_content)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": tool_content,
                }
            )

    print("\n========== Agent Run 结束 ==========")
    print("CONTEXT_SCENARIO:", CONTEXT_SCENARIO)
    print("Agent Run Stop Reason:", stop_reason)
    print("模型调用次数:", model_call_count)
    print("每轮模型选择的工具:", json.dumps(tool_call_history, ensure_ascii=False))
    print("是否产生最终回答:", bool(final_answer.strip()))
    print("最终回答:", final_answer if final_answer.strip() else "无")
