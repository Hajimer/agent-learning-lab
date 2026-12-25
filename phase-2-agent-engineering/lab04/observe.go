package main

import (
	"context"
	"fmt"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
)

// 只记录本实验使用的非流式模型接口，不维护消息历史。
type observedModel struct {
	model.ToolCallingChatModel
}

func (m observedModel) WithTools(infos []*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	bound, err := m.ToolCallingChatModel.WithTools(infos)
	if err != nil {
		return nil, err
	}
	for _, info := range infos {
		fmt.Printf("WithTools name=%s description=%q\n", info.Name, info.Desc)
	}
	return observedModel{bound}, nil
}

func (m observedModel) Generate(ctx context.Context, input []*schema.Message, opts ...model.Option) (*schema.Message, error) {
	fmt.Printf("\nmodel input messages=%d\n", len(input))
	for i, msg := range input {
		fmt.Printf("  [%d] ", i)
		printMessage(msg)
	}
	output, err := m.ToolCallingChatModel.Generate(ctx, input, opts...)
	if err != nil {
		return nil, err
	}
	fmt.Print("model output ")
	printMessage(output)
	return output, nil
}

func printMessage(msg *schema.Message) {
	fmt.Printf("role=%s content=%q", msg.Role, msg.Content)
	if msg.Role == schema.Tool {
		fmt.Printf(" tool_call_id=%q", msg.ToolCallID)
	}
	fmt.Println()
	for _, call := range msg.ToolCalls {
		fmt.Printf("      request id=%q name=%s args=%s\n", call.ID, call.Function.Name, call.Function.Arguments)
	}
}
