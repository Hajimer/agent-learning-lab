package main

import (
	"context"
	"errors"
	"os"
	"sync"
	"time"

	"github.com/cloudwego/eino/compose"
)

const (
	maxModels   = 5
	maxTools    = 4
	taskTimeout = 60 * time.Second
	unavailable = "SERVICE_UNAVAILABLE"
	missing     = "BUILD_NOT_FOUND"
	denied      = "PERMISSION_DENIED"
)

var errPolicy = errors.New("policy stop")

// 每次进程执行一个任务。串行处理同一轮的多个工具请求，共享总预算。
type policy struct {
	sync.Mutex
	state                                       runState
	started                                     time.Time
	scenario                                    string
	retries                                     int
	tools, artifactAttempts, extra, corrections int
	reason                                      string
}

func (p *policy) halt(reason string) error {
	if p.reason == "" {
		p.reason = reason
		emit("policy.stop", fields{"reason": reason})
	}
	return errPolicy
}

func (p *policy) begin(ctx context.Context, name string, input any, attempt int) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if p.reason != "" {
		return errPolicy
	}
	if p.tools >= maxTools {
		return p.halt("tool_budget")
	}
	p.tools++
	emit("tool.start", fields{"call_id": compose.GetToolCallID(ctx), "name": name, "input": input, "attempt": attempt, "total": p.tools})
	return nil
}

func (p *policy) getLatestBuild(ctx context.Context, in *ProjectInput) (string, error) {
	p.Lock()
	defer p.Unlock()
	if err := p.begin(ctx, "get_latest_build", in, 1); err != nil {
		return "", err
	}
	out := "build_id=" + p.state.BuildID
	if in.ProjectName != "demo-app" {
		out = "PROJECT_NOT_FOUND"
	}
	emit("tool.end", fields{"call_id": compose.GetToolCallID(ctx), "name": "get_latest_build", "output": out, "error": nil})
	return out, nil
}

// 固定故障仅作用于模拟的只读服务。返回业务状态，不伪造模型响应。
func (p *policy) lookup(id string) string {
	if p.scenario == "denied" {
		return denied
	}
	if id != p.state.BuildID || p.scenario == "missing" {
		return missing
	}
	if p.scenario == "outage" || (p.scenario == "transient" && p.artifactAttempts == 1) {
		return unavailable
	}
	return "artifact_name=" + p.state.ExpectedArtifact
}

func (p *policy) getBuildArtifact(ctx context.Context, in *BuildInput) (string, error) {
	p.Lock()
	defer p.Unlock()
	id := compose.GetToolCallID(ctx)
	for attempt := 1; ; attempt++ {
		if err := p.begin(ctx, "get_build_artifact", in, attempt); err != nil {
			return "", err
		}
		p.artifactAttempts++
		if attempt > 1 {
			p.extra++
		}
		out := p.lookup(in.BuildID)
		emit("tool.end", fields{"call_id": id, "name": "get_build_artifact", "attempt": attempt, "output": out, "error": nil})
		switch out {
		case denied:
			return "", p.halt(denied)
		case missing:
			if p.tools >= maxTools {
				return "", p.halt("tool_budget: " + missing)
			}
			if p.corrections > 0 {
				return p.report(id, missing)
			}
			p.corrections++
			emit("policy.correct", fields{"call_id": id, "code": missing})
			return missing + "。请对照前一次 get_latest_build 的结果检查参数，仅在能纠正 ID 时再次查询，否则说明失败。", nil
		case unavailable:
			if attempt > p.retries {
				return p.report(id, unavailable)
			}
			if p.tools >= maxTools {
				return "", p.halt("tool_budget: " + unavailable)
			}
			delay := time.Duration(100*attempt) * time.Millisecond
			emit("policy.retry", fields{"call_id": id, "code": out, "wait_ms": delay.Milliseconds(), "next_attempt": attempt + 1})
			select {
			case <-ctx.Done():
				return "", ctx.Err()
			case <-time.After(delay):
			}
		default:
			return out, nil
		}
	}
}

// 允许最后一次模型说明，禁止再次发起工具操作或把说明作为候选产物。
func (p *policy) report(id, code string) (string, error) {
	p.reason = code + ": recovery_exhausted"
	emit("policy.report", fields{"call_id": id, "reason": p.reason})
	return p.reason + "。停止查询，仅说明失败原因。", nil
}

func (p *policy) finish(data fields) {
	data["model_calls"] = trace.calls.Load()
	data["tool_attempts"] = p.tools
	data["local_retries"] = p.extra
	data["elapsed_ms"] = time.Since(p.started).Milliseconds()
	if p.reason != "" {
		data["reason"] = p.reason
	} else if data["error"] != nil {
		data["reason"] = data["error"]
	} else if data["success"] == true {
		data["reason"] = "accepted"
	} else {
		data["reason"] = "validation_rejected"
	}
	emit("run.end", data)
}

func (p *policy) stop(err error) {
	status := "error"
	if errors.Is(err, errPolicy) {
		status = "stopped"
	}
	p.finish(fields{"status": status, "error": failure(err), "success": false})
	os.Exit(1)
}
