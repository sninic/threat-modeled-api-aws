import json
import sys
import threading
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone

# Audit events go to stdout as one JSON object per line; in ECS the awslogs
# driver (execution role, mode="non-blocking") ships them to the audit log
# group (decided 2026-11-04, design decisions, Logging). Fails open: if
# CloudWatch is unreachable the driver drops events, the app keeps serving.


def utc_timestamp() -> str:
    # ISO 8601 in UTC with an explicit Z, e.g. 2026-12-10T03:16:18Z
    # (previously "2026-12-10 03:16:18", which only read as UTC).
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class LogEvent:
    timestamp: str
    user_id: str | None
    username: str | None
    action: str
    endpoint: str
    result: str
    details: dict = field(default_factory=dict)


# Marks audit events in a log group that also receives uvicorn's access log
# and any stray stdout, so Logs Insights / metric filters can select them:
# filter log_type = "audit".
LOG_TYPE = "audit"

# Usernames on failed logins come straight from the request body, which has
# no length limit; cap what reaches the log.
MAX_LOGGED_USERNAME = 64

_log_lock = threading.Lock()


def write_log(event: LogEvent) -> None:
    record = asdict(event)
    username = record.get("username")
    if username is not None and len(username) > MAX_LOGGED_USERNAME:
        record["username"] = username[:MAX_LOGGED_USERNAME]
        record["details"] = {**record["details"], "username_truncated": True}
    line = json.dumps({"log_type": LOG_TYPE, **record})
    # Lock: sync routes run in a threadpool, so keep each event on one line.
    # Flush: stdout is block-buffered when it isn't a terminal (as in a
    # container), which would hold events back until the buffer fills.
    with _log_lock:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()