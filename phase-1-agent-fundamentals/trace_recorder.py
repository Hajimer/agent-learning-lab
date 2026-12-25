"""最小 Execution Trace 记录器：负责 run_id、时间戳、JSONL 写入和密钥脱敏。"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path


class TraceRecorder:
    def __init__(self, api_key, directory):
        self.api_key = api_key
        self.run_id = uuid.uuid4().hex
        self.directory = Path(directory)
        self.path = self.directory / f"{self.run_id}.jsonl"

    def record(self, event, **fields):
        record = {
            "run_id": self.run_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            **fields,
        }
        line = json.dumps(record, ensure_ascii=False)
        if self.api_key:
            line = line.replace(self.api_key, "[REDACTED]")
        self.directory.mkdir(exist_ok=True)
        with self.path.open("a", encoding="utf-8") as trace_file:
            trace_file.write(line + "\n")
