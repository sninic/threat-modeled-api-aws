import json
import threading
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

@dataclass
class LogEvent:
    timestamp: str
    user_id: str | None
    username: str | None
    action: str
    endpoint: str
    result: str
    details: dict = field(default_factory=dict)

_log_lock = threading.Lock()
LOG_PATH = Path(__file__).resolve().parent.parent / "audit.log"

def write_log(event: LogEvent) -> None:
    line = json.dumps(asdict(event))
    with _log_lock:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")