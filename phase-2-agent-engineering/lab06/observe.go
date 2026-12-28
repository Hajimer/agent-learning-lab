package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
)

// 仅用于本实验的合成数据。观测发出前的 JSON，不打印 URL、请求头或密钥。
type requestObserver struct{}

func (requestObserver) RoundTrip(req *http.Request) (*http.Response, error) {
	if req.Body != nil {
		body, err := io.ReadAll(req.Body)
		req.Body.Close()
		if err != nil {
			return nil, err
		}
		req.Body = io.NopCloser(bytes.NewReader(body))
		var input struct {
			Messages []json.RawMessage `json:"messages"`
			Tools    json.RawMessage   `json:"tools"`
		}
		if err := json.Unmarshal(body, &input); err != nil || len(input.Messages) == 0 {
			fmt.Println("request: 无法观测 messages")
		} else {
			fmt.Printf("\nrequest messages=%d\n", len(input.Messages))
			for i, msg := range input.Messages {
				fmt.Printf("  [%d] %s\n", i, msg)
			}
			fmt.Printf("  tools=%s\n", input.Tools)
		}
	}
	return http.DefaultTransport.RoundTrip(req)
}
