package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"sync/atomic"

	"github.com/cloudwego/eino/components/tool"
	"github.com/cloudwego/eino/components/tool/utils"
	"github.com/cloudwego/eino/compose"
	"github.com/cloudwego/eino/schema"
)

type Input struct {
	Word string `json:"word"`
}

var executions atomic.Int32

func lookup(_ context.Context, in *Input) (string, error) {
	executions.Add(1)
	return map[string]string{"trace": "执行轨迹"}[in.Word], nil
}

func main() {
	twice := flag.Bool("twice", false, "在同一条消息中加入另一个调用")
	flag.Parse()
	ctx := context.Background()
	dict, err := utils.InferTool("lookup", "查询术语", lookup)
	if err != nil {
		log.Fatal(err)
	}
	node, err := compose.NewToolNode(ctx, &compose.ToolsNodeConfig{Tools: []tool.BaseTool{dict}})
	if err != nil {
		log.Fatal(err)
	}

	// 固定输入，代替模型本轮返回的消息。
	call := schema.ToolCall{ID: "A", Type: "function", Function: schema.FunctionCall{
		Name: "lookup", Arguments: `{"word":"trace"}`,
	}}
	calls := []schema.ToolCall{call}
	if *twice {
		call.ID = "B"
		calls = append(calls, call)
	}
	msg := schema.AssistantMessage("", calls)
	history := []*schema.Message{schema.UserMessage("查询 trace 的意思"), msg}
	fmt.Printf("before calls=%d executions=%d history=%d\n", len(msg.ToolCalls), executions.Load(), len(history))

	results, err := node.Invoke(ctx, msg)
	if err != nil {
		log.Fatal(err)
	}
	fmt.Printf("after executions=%d results=%d history=%d\n", executions.Load(), len(results), len(history))
	for _, r := range results {
		fmt.Printf("role=%s id=%s content=%s\n", r.Role, r.ToolCallID, r.Content)
	}
	history = append(history, results...)
	fmt.Printf("appended history=%d\n", len(history))
}
