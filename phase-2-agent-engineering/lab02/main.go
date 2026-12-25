package main

import (
	"context"
	"fmt"
	"log"
	"os"
	"strings"
	"sync/atomic"
	"time"

	"github.com/cloudwego/eino-ext/components/model/openai"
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

func loadDotEnv(paths ...string) {
	for _, p := range paths {
		data, err := os.ReadFile(p)
		if err != nil {
			continue
		}
		for _, line := range strings.Split(string(data), "\n") {
			line = strings.TrimSpace(line)
			if line == "" || strings.HasPrefix(line, "#") {
				continue
			}
			line = strings.TrimPrefix(line, "export ")
			key, val, ok := strings.Cut(line, "=")
			if !ok {
				continue
			}
			key = strings.TrimSpace(key)
			val = strings.TrimSpace(val)
			if len(val) >= 2 && ((val[0] == '"' && val[len(val)-1] == '"') || (val[0] == '\'' && val[len(val)-1] == '\'')) {
				val = val[1 : len(val)-1]
			}
			if _, exists := os.LookupEnv(key); !exists {
				_ = os.Setenv(key, val)
			}
		}
		return
	}
}

func main() {
	loadDotEnv(".env", "../.env")
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	cfg := &openai.ChatModelConfig{
		APIKey:  strings.TrimSpace(os.Getenv("OPENAI_API_KEY")),
		BaseURL: strings.TrimSpace(os.Getenv("OPENAI_BASE_URL")),
		Model:   strings.TrimSpace(os.Getenv("OPENAI_MODEL")),
	}
	if cfg.APIKey == "" || cfg.BaseURL == "" || cfg.Model == "" {
		log.Fatal("请设置 OPENAI_API_KEY、OPENAI_BASE_URL 和 OPENAI_MODEL")
	}
	chat, err := openai.NewChatModel(ctx, cfg)
	if err != nil {
		log.Fatal(err)
	}
	dict, err := utils.InferTool("lookup", "从本地术语表查询英文术语的中文释义", lookup)
	if err != nil {
		log.Fatal(err)
	}
	node, err := compose.NewToolNode(ctx, &compose.ToolsNodeConfig{Tools: []tool.BaseTool{dict}})
	if err != nil {
		log.Fatal(err)
	}

	info, err := dict.Info(ctx)
	if err != nil {
		log.Fatal(err)
	}
	bound, err := chat.WithTools([]*schema.ToolInfo{info})
	if err != nil {
		log.Fatal(err)
	}
	fmt.Printf("WithTools executions=%d\n", executions.Load())

	history := []*schema.Message{schema.UserMessage("请调用 lookup 查询本地术语表中 trace 的意思。")}
	msg, err := bound.Generate(ctx, history)
	if err != nil {
		log.Fatal(err)
	}
	fmt.Printf("Generate role=%s content=%q calls=%d executions=%d\n", msg.Role, msg.Content, len(msg.ToolCalls), executions.Load())
	for _, call := range msg.ToolCalls {
		fmt.Printf("id=%q name=%q arguments=%q\n", call.ID, call.Function.Name, call.Function.Arguments)
	}
	if len(msg.ToolCalls) == 0 {
		return
	}

	results, err := node.Invoke(ctx, msg)
	if err != nil {
		log.Fatal(err)
	}
	fmt.Printf("Invoke executions=%d results=%d\n", executions.Load(), len(results))
	for _, r := range results {
		fmt.Printf("role=%s id=%q content=%q\n", r.Role, r.ToolCallID, r.Content)
	}
}
