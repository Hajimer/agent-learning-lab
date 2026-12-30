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
	latestReads                                 int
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
	callID := compose.GetToolCallID(ctx)
	var snapshot string
	for attempt := 1; ; attempt++ {
		candidate, err := p.readLatest(ctx, in, attempt)
		if err != nil || candidate == "PROJECT_NOT_FOUND" {
			return candidate, err
		}
		if attempt == 1 {
			snapshot, err = p.verifyBuildID(ctx, in.ProjectName, candidate)
			if err != nil {
				return "", err
			}
		}
		ok := candidate == snapshot
		emit("policy.verify", fields{"call_id": callID, "candidate": candidate, "snapshot_latest": snapshot, "attempt": attempt, "ok": ok})
		if ok {
			return "build_id=" + candidate, nil
		}
		if attempt > p.retries {
			return "", p.halt("verification_exhausted")
		}
		if p.tools >= maxTools {
			return "", p.halt("tool_budget")
		}
		emit("policy.retry", fields{"call_id": callID, "code": "NOT_LATEST", "next_attempt": attempt + 1, "wait_ms": 0})
	}
}

// 本地模拟只读构建索引。按构建 ID 查所属项目，再按项目内的构建顺序取最新记录。
// 一次运行期间索引冻结，不读取评测器的 fixture。索引仅模拟另一条查询路径。
func (p *policy) verifyBuildID(ctx context.Context, project, id string) (string, error) {
	if err := p.begin(ctx, "verifyBuildID", BuildInput{BuildID: id}, 1); err != nil {
		return "", err
	}
	index := map[string]struct {
		project string
		seq     int
	}{
		"B-90416": {"demo-app", 1},
		"B-90417": {"demo-app", 2},
	}
	record, found := index[id]
	latest := ""
	if found && record.project == project {
		for key, r := range index {
			if r.project == project && r.seq > index[latest].seq {
				latest = key
			}
		}
	}
	emit("tool.end", fields{"name": "verifyBuildID", "call_id": compose.GetToolCallID(ctx), "output": fields{"latest": latest, "is_latest": latest == id && found}, "error": nil})
	if latest == "" {
		return "", p.halt("verification_unavailable")
	}
	return latest, nil
}

func (p *policy) readLatest(ctx context.Context, in *ProjectInput, attempt int) (string, error) {
	if err := p.begin(ctx, "get_latest_build", in, attempt); err != nil {
		return "", err
	}
	if attempt > 1 {
		p.extra++
	}
	out := p.state.BuildID
	if in.ProjectName != "demo-app" {
		out = "PROJECT_NOT_FOUND"
	} else {
		p.latestReads++
		if p.latestReads == 1 {
			out = "B-90416"
		}
	}
	raw := "build_id=" + out
	if out == "PROJECT_NOT_FOUND" {
		raw = out
	}
	emit("tool.end", fields{"attempt": attempt, "call_id": compose.GetToolCallID(ctx), "name": "get_latest_build", "output": raw, "error": nil})
	return out, nil
}

// 固定故障仅作用于模拟的只读服务。返回业务状态，不伪造模型响应。
func (p *policy) lookup(id string) string {
	if id != p.state.BuildID {
		return missing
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
