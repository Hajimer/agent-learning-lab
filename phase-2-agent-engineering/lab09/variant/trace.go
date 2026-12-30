package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"os"
	"sync"
	"sync/atomic"
	"time"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/compose"
	"github.com/cloudwego/eino/schema"
)

type fields map[string]any

// 本实验每个进程一个任务。工具可并发运行，按记录顺序分配序号。
var trace struct {
	sync.Mutex
	id    string
	seq   int
	calls atomic.Int32
}

func emit(event string, data fields) {
	trace.Lock()
	defer trace.Unlock()
	trace.seq++
	if err := json.NewEncoder(os.Stdout).Encode(fields{"run_id": trace.id, "seq": trace.seq, "time": time.Now().UTC(), "event": event, "data": data}); err != nil {
		log.Fatal(err)
	}
}

// 不输出可能带请求内容或凭据的原始服务错误。
func failure(err error) any {
	switch {
	case err == nil:
		return nil
	case errors.Is(err, errPolicy):
		return "policy_stop"
	case errors.Is(err, compose.ErrExceedMaxSteps):
		return "step_limit"
	case errors.Is(err, context.DeadlineExceeded):
		return "deadline"
	case errors.Is(err, context.Canceled):
		return "canceled"
	default:
		return fmt.Sprintf("unclassified (%T)", err)
	}
}

// 只选取本实验的文本和工具调用字段，不记录模型内部推理或传输层信息。
func message(m *schema.Message) fields {
	v := fields{"role": m.Role, "content": m.Content}
	if m.ToolCallID != "" {
		v["tool_call_id"] = m.ToolCallID
	}
	if len(m.ToolCalls) > 0 {
		v["tool_calls"] = m.ToolCalls
	}
	return v
}

type observedModel struct {
	model.ToolCallingChatModel
	run *policy
}

func (m observedModel) WithTools(infos []*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	bound, err := m.ToolCallingChatModel.WithTools(infos)
	var tools []fields
	for _, info := range infos {
		t := fields{"name": info.Name, "description": info.Desc}
		if info.ParamsOneOf != nil {
			if params, e := info.ParamsOneOf.ToJSONSchema(); e == nil {
				t["parameters"] = params
			} else {
				t["schema_unavailable"] = true
			}
		}
		tools = append(tools, t)
	}
	emit("model.bind", fields{"tools": tools, "error": failure(err)})
	if err != nil {
		return nil, err
	}
	return observedModel{bound, m.run}, nil
}

func (m observedModel) Generate(ctx context.Context, input []*schema.Message, opts ...model.Option) (*schema.Message, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if trace.calls.Load() >= maxModels {
		return nil, m.run.halt("model_budget")
	}
	id := trace.calls.Add(1)
	var messages []fields
	for _, msg := range input {
		messages = append(messages, message(msg))
	}
	emit("model.start", fields{"round": id, "messages": messages})
	out, err := m.ToolCallingChatModel.Generate(ctx, input, opts...)
	data := fields{"round": id, "error": failure(err)}
	if out != nil {
		data["response"] = message(out)
	}
	emit("model.end", data)
	if err == nil && m.run.reason != "" {
		return nil, errPolicy
	}
	return out, err
}
