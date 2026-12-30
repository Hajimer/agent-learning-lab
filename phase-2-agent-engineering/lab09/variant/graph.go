package main

import (
	"context"
	"strings"

	"github.com/cloudwego/eino/compose"
	"github.com/cloudwego/eino/flow/agent/react"
	"github.com/cloudwego/eino/schema"
)

type check struct {
	Name string
	OK   bool
}

type result struct {
	Success  bool
	Artifact string
	Reason   string
}

func buildGraph(ctx context.Context, agent *react.Agent, state runState) (compose.Runnable[string, result], error) {
	query := func(ctx context.Context, question string) (string, error) {
		emit("agent.start", fields{})
		answer, err := agent.Generate(ctx, []*schema.Message{
			schema.SystemMessage("查询成功时只输出产物文件名，不加解释、引号或 Markdown。收到停止查询的通知时只说明失败原因。"),
			schema.UserMessage(question),
		})
		if err != nil {
			emit("agent.end", fields{"error": failure(err)})
			return "", err
		}
		emit("agent.end", fields{"candidate": answer.Content, "tool_calls": len(answer.ToolCalls), "no_tool_calls": len(answer.ToolCalls) == 0})
		return answer.Content, nil
	}

	g := compose.NewGraph[string, result]()
	if err := g.AddLambdaNode("query", compose.InvokableLambda(query)); err != nil {
		return nil, err
	}
	if err := g.AddLambdaNode("validate", compose.InvokableLambda(state.validate)); err != nil {
		return nil, err
	}
	if err := g.AddLambdaNode("accept", compose.InvokableLambda(accept)); err != nil {
		return nil, err
	}
	if err := g.AddLambdaNode("reject", compose.InvokableLambda(reject)); err != nil {
		return nil, err
	}

	if err := g.AddEdge(compose.START, "query"); err != nil {
		return nil, err
	}
	if err := g.AddEdge("query", "validate"); err != nil {
		return nil, err
	}
	branch := compose.NewGraphBranch(route, map[string]bool{"accept": true, "reject": true})
	if err := g.AddBranch("validate", branch); err != nil {
		return nil, err
	}
	if err := g.AddEdge("accept", compose.END); err != nil {
		return nil, err
	}
	if err := g.AddEdge("reject", compose.END); err != nil {
		return nil, err
	}
	return g.Compile(ctx)
}

func (s runState) validate(_ context.Context, raw string) (check, error) {
	name := strings.TrimSpace(raw)
	c := check{Name: name, OK: name == s.ExpectedArtifact}
	emit("validate", fields{"name": name, "expected": s.ExpectedArtifact, "ok": c.OK})
	return c, nil
}

func route(_ context.Context, c check) (string, error) {
	if c.OK {
		emit("route", fields{"to": "accept"})
		return "accept", nil
	}
	emit("route", fields{"to": "reject"})
	return "reject", nil
}

func accept(_ context.Context, c check) (result, error) {
	emit("node", fields{"name": "accept"})
	return result{Success: true, Artifact: c.Name}, nil
}

func reject(_ context.Context, _ check) (result, error) {
	emit("node", fields{"name": "reject"})
	return result{Reason: "回答与预期产物文件名不一致"}, nil
}
