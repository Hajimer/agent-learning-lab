package main

import (
	"context"
	"fmt"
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
		answer, err := agent.Generate(ctx, []*schema.Message{
			schema.SystemMessage("最终回答只输出产物文件名，不加解释、引号或 Markdown。"),
			schema.UserMessage(question),
		})
		if err != nil {
			return "", err
		}
		fmt.Printf("query candidate=%q\n", answer.Content)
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
	fmt.Printf("validate audit=%s name=%q ok=%t\n", s.AuditID, name, c.OK)
	return c, nil
}

func route(_ context.Context, c check) (string, error) {
	if c.OK {
		return "accept", nil
	}
	return "reject", nil
}

func accept(_ context.Context, c check) (result, error) {
	fmt.Println("node=accept")
	return result{Success: true, Artifact: c.Name}, nil
}

func reject(_ context.Context, _ check) (result, error) {
	fmt.Println("node=reject")
	return result{Reason: "回答与预期产物文件名不一致"}, nil
}
