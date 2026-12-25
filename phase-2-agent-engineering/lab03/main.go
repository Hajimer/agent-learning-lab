package main

import (
	"context"
	"crypto/rand"
	"fmt"
	"log"
	"os"
	"strings"
	"time"

	"github.com/cloudwego/eino-ext/components/model/openai"
	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/components/tool"
	"github.com/cloudwego/eino/components/tool/utils"
	"github.com/cloudwego/eino/compose"
	"github.com/cloudwego/eino/schema"
)

const maxModelCalls = 5

func runLoop(ctx context.Context, bound model.BaseChatModel, node *compose.ToolsNode) error {
	history := []*schema.Message{
		schema.UserMessage("帮我查询项目 demo-app 最近一次构建生成的产物名称。"),
	}

	for round := 1; round <= maxModelCalls; round++ {
		fmt.Printf("\nround=%d before_generate history=%d\n", round, len(history))
		msg, err := bound.Generate(ctx, history)
		if err != nil {
			return fmt.Errorf("stop=generate_error: %w", err)
		}
		history = append(history, msg)
		fmt.Printf("assistant calls=%d history=%d\n", len(msg.ToolCalls), len(history))
		for _, call := range msg.ToolCalls {
			fmt.Printf("request id=%q name=%s args=%s\n", call.ID, call.Function.Name, call.Function.Arguments)
		}

		if len(msg.ToolCalls) == 0 {
			fmt.Printf("final=%q\nstop=no_tool_calls\n", msg.Content)
			return nil
		}

		results, err := node.Invoke(ctx, msg)
		if err != nil {
			return fmt.Errorf("stop=invoke_error: %w", err)
		}
		history = append(history, results...)
		for _, result := range results {
			fmt.Printf("tool id=%q content=%q\n", result.ToolCallID, result.Content)
		}
		fmt.Printf("after_tools history=%d\n", len(history))
	}
	return fmt.Errorf("stop=max_model_calls limit=%d", maxModelCalls)
}

type ProjectInput struct {
	ProjectName string `json:"project_name"`
}

type BuildInput struct {
	BuildID string `json:"build_id"`
}

type buildStore struct {
	latest    map[string]string
	artifacts map[string]string
}

func (s *buildStore) getLatestBuild(_ context.Context, in *ProjectInput) (string, error) {
	fmt.Printf("execute get_latest_build project_name=%q\n", in.ProjectName)
	buildID, ok := s.latest[in.ProjectName]
	if !ok {
		return "未找到该项目的构建记录", nil
	}
	return "build_id=" + buildID, nil
}

func (s *buildStore) getBuildArtifact(_ context.Context, in *BuildInput) (string, error) {
	fmt.Printf("execute get_build_artifact build_id=%q\n", in.BuildID)
	name, ok := s.artifacts[in.BuildID]
	if !ok {
		return "未找到该构建的产物", nil
	}
	return "artifact_name=" + name, nil
}

func buildTools() ([]tool.BaseTool, error) {
	// 两个只读查询共享本次运行的构建记录。
	id := rand.Text()
	store := &buildStore{
		latest:    map[string]string{"demo-app": id},
		artifacts: map[string]string{id: "demo-app-linux-arm64.tar.gz"},
	}

	getLatest, err := utils.InferTool("get_latest_build", "按项目名称查询最近一次构建的 ID。", store.getLatestBuild)
	if err != nil {
		return nil, err
	}

	getArtifact, err := utils.InferTool("get_build_artifact", "按构建 ID 查询该构建生成的产物名称。", store.getBuildArtifact)
	if err != nil {
		return nil, err
	}
	return []tool.BaseTool{getLatest, getArtifact}, nil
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
	tools, err := buildTools()
	if err != nil {
		log.Fatal(err)
	}
	node, err := compose.NewToolNode(ctx, &compose.ToolsNodeConfig{Tools: tools})
	if err != nil {
		log.Fatal(err)
	}
	var infos []*schema.ToolInfo
	for _, t := range tools {
		info, err := t.Info(ctx)
		if err != nil {
			log.Fatal(err)
		}
		infos = append(infos, info)
	}
	bound, err := chat.WithTools(infos)
	if err != nil {
		log.Fatal(err)
	}
	if err := runLoop(ctx, bound, node); err != nil {
		log.Fatal(err)
	}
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
