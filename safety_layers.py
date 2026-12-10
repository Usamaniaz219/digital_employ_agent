"""
Safety Layers for Autonomous Agent.

Provides validation, timeouts, retries, error handling, and monitoring.
"""

import concurrent.futures
import functools
import json
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, TypeVar
import re


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# =============================================================================
# JSON Schema Validation
# =============================================================================

class SchemaValidationError(Exception):
    """Raised when action data fails schema validation."""
    def __init__(self, message: str, errors: list[str]):
        super().__init__(message)
        self.errors = errors


class ActionSchema:
    """
    JSON Schema validator for agent actions.
    
    Validates action parameters before execution to prevent
    malformed data from causing errors downstream.
    """

    # Schema definitions for each action type
    SCHEMAS = {
        "summarize": {
            "type": "object",
            "required": ["filename", "content_sample"],
            "properties": {
                "filename": {"type": "string", "minLength": 1, "maxLength": 255},
                "filepath": {"type": "string", "maxLength": 1024},
                "content_sample": {"type": "string", "maxLength": 50000},
                "detected_type": {"type": "string", "enum": ["meeting", "research", "log", "task_list", "documentation", "config", "general"]},
                "importance": {"type": "number", "minimum": 0, "maximum": 1},
                "keywords": {"type": "array", "items": {"type": "string"}, "maxItems": 50}
            }
        },
        "categorize": {
            "type": "object",
            "required": ["filename"],
            "properties": {
                "filename": {"type": "string", "minLength": 1, "maxLength": 255},
                "filepath": {"type": "string", "maxLength": 1024},
                "category": {"type": "string", "maxLength": 100},
                "content_sample": {"type": "string", "maxLength": 50000}
            }
        },
        "ignore": {
            "type": "object",
            "required": ["filename"],
            "properties": {
                "filename": {"type": "string", "minLength": 1, "maxLength": 255},
                "reason": {"type": "string", "maxLength": 500}
            }
        },
        "flag_review": {
            "type": "object",
            "required": ["filename"],
            "properties": {
                "filename": {"type": "string", "minLength": 1, "maxLength": 255},
                "filepath": {"type": "string", "maxLength": 1024},
                "reason": {"type": "string", "maxLength": 1000},
                "urgency": {"type": "string", "enum": ["low", "normal", "high", "critical"]}
            }
        },
        "memory_update": {
            "type": "object",
            "required": ["action", "path"],
            "properties": {
                "action": {"type": "string", "enum": ["read", "append", "create"]},
                "path": {"type": "string", "minLength": 1, "maxLength": 1024, "pattern": "^[^<>:|?*]+$"},
                "content": {"type": "string", "maxLength": 100000},
                "template": {"type": "string", "enum": ["memory", "task", "log", "blank"]},
                "variables": {"type": "object"}
            }
        },
        "approval_request": {
            "type": "object",
            "required": ["request_id", "action_type"],
            "properties": {
                "request_id": {"type": "string", "pattern": "^[a-zA-Z0-9_-]+$", "maxLength": 100},
                "action_type": {"type": "string", "maxLength": 50},
                "description": {"type": "string", "maxLength": 5000},
                "urgency": {"type": "string", "enum": ["low", "normal", "high", "critical"]},
                "timeout_seconds": {"type": "integer", "minimum": 10, "maximum": 86400}
            }
        }
    }

    # Path patterns that are never allowed (security)
    FORBIDDEN_PATHS = [
        r'\.\./',           # Directory traversal
        r'^/',              # Absolute paths
        r'~',               # Home directory
        r'\$',              # Variable expansion
        r'\.env',           # Environment files
        r'\.git/',          # Git directory
        r'__pycache__',     # Python cache
        r'\.ssh',           # SSH keys
        r'id_rsa',          # Private keys
        r'\.aws',           # AWS credentials
    ]

    @classmethod
    def validate(cls, action_type: str, data: dict) -> tuple[bool, list[str]]:
        """
        Validate action data against schema.
        
        Returns:
            Tuple of (is_valid, list of error messages)
        """
        errors = []
        
        # Get schema
        schema = cls.SCHEMAS.get(action_type.lower())
        if not schema:
            # Unknown action types pass through with basic validation
            return cls._basic_validation(data)
        
        # Validate against schema
        errors.extend(cls._validate_object(data, schema, ""))
        
        # Security checks for paths
        for key in ["path", "filepath"]:
            if key in data and data[key]:
                path_errors = cls._validate_path_security(data[key])
                errors.extend(path_errors)
        
        return len(errors) == 0, errors

    @classmethod
    def _validate_object(cls, data: Any, schema: dict, path: str) -> list[str]:
        """Recursively validate object against schema."""
        errors = []
        
        # Type check
        expected_type = schema.get("type")
        if expected_type:
            if not cls._check_type(data, expected_type):
                errors.append(f"{path or 'root'}: expected {expected_type}, got {type(data).__name__}")
                return errors
        
        if expected_type == "object" and isinstance(data, dict):
            # Check required fields
            for req in schema.get("required", []):
                if req not in data:
                    errors.append(f"{path}.{req}: required field missing")
            
            # Validate properties
            properties = schema.get("properties", {})
            for key, value in data.items():
                if key in properties:
                    prop_path = f"{path}.{key}" if path else key
                    errors.extend(cls._validate_object(value, properties[key], prop_path))
        
        elif expected_type == "array" and isinstance(data, list):
            items_schema = schema.get("items", {})
            max_items = schema.get("maxItems")
            if max_items and len(data) > max_items:
                errors.append(f"{path}: array has {len(data)} items, max is {max_items}")
            for i, item in enumerate(data):
                errors.extend(cls._validate_object(item, items_schema, f"{path}[{i}]"))
        
        elif expected_type == "string" and isinstance(data, str):
            min_len = schema.get("minLength", 0)
            max_len = schema.get("maxLength")
            pattern = schema.get("pattern")
            enum = schema.get("enum")
            
            if len(data) < min_len:
                errors.append(f"{path}: string too short (min {min_len})")
            if max_len and len(data) > max_len:
                errors.append(f"{path}: string too long (max {max_len})")
            if pattern and not re.match(pattern, data):
                errors.append(f"{path}: string doesn't match pattern {pattern}")
            if enum and data not in enum:
                errors.append(f"{path}: value '{data}' not in allowed values {enum}")
        
        elif expected_type == "number" and isinstance(data, (int, float)):
            min_val = schema.get("minimum")
            max_val = schema.get("maximum")
            if min_val is not None and data < min_val:
                errors.append(f"{path}: value {data} below minimum {min_val}")
            if max_val is not None and data > max_val:
                errors.append(f"{path}: value {data} above maximum {max_val}")
        
        elif expected_type == "integer" and isinstance(data, int):
            min_val = schema.get("minimum")
            max_val = schema.get("maximum")
            if min_val is not None and data < min_val:
                errors.append(f"{path}: value {data} below minimum {min_val}")
            if max_val is not None and data > max_val:
                errors.append(f"{path}: value {data} above maximum {max_val}")
        
        return errors

    @classmethod
    def _check_type(cls, value: Any, expected: str) -> bool:
        """Check if value matches expected JSON Schema type."""
        type_map = {
            "string": str,
            "number": (int, float),
            "integer": int,
            "boolean": bool,
            "array": list,
            "object": dict,
            "null": type(None)
        }
        return isinstance(value, type_map.get(expected, object))

    @classmethod
    def _validate_path_security(cls, path: str) -> list[str]:
        """Check path for security issues."""
        errors = []
        for pattern in cls.FORBIDDEN_PATHS:
            if re.search(pattern, path, re.IGNORECASE):
                errors.append(f"path: forbidden pattern detected ({pattern})")
        return errors

    @classmethod
    def _basic_validation(cls, data: dict) -> tuple[bool, list[str]]:
        """Basic validation for unknown action types."""
        errors = []
        if not isinstance(data, dict):
            errors.append("data must be an object")
        elif len(json.dumps(data)) > 1000000:  # 1MB limit
            errors.append("data exceeds maximum size (1MB)")
        return len(errors) == 0, errors


# =============================================================================
# Execution Timeout
# =============================================================================

class ExecutionTimeoutError(Exception):
    """Raised when execution exceeds timeout."""
    pass


T = TypeVar('T')


def with_timeout(seconds: float = 30.0):
    """
    Decorator to add timeout to function execution.
    
    Usage:
        @with_timeout(30)
        def slow_function():
            ...
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> T:
            # Not a `with` block: its exit waits for the worker, which would
            # delay the timeout until the slow call finished anyway.
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            future = executor.submit(func, *args, **kwargs)
            try:
                return future.result(timeout=seconds)
            except concurrent.futures.TimeoutError as e:
                raise ExecutionTimeoutError(
                    f"Execution timed out after {seconds} seconds"
                ) from e
            finally:
                executor.shutdown(wait=False, cancel_futures=True)
        return wrapper
    return decorator


class TimeoutExecutor:
    """
    Execute functions with configurable timeout.
    """

    def __init__(self, default_timeout: float = 30.0):
        self.default_timeout = default_timeout
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=4)

    def execute(
        self,
        func: Callable[..., T],
        *args,
        timeout: float | None = None,
        **kwargs
    ) -> T:
        """
        Execute function with timeout.
        
        Raises:
            ExecutionTimeoutError: If execution exceeds timeout
        """
        timeout = timeout or self.default_timeout
        future = self._executor.submit(func, *args, **kwargs)
        
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as e:
            future.cancel()
            raise ExecutionTimeoutError(
                f"Execution timed out after {timeout} seconds"
            ) from e

    def shutdown(self):
        """Shutdown the executor."""
        self._executor.shutdown(wait=False)


# =============================================================================
# Retry Logic
# =============================================================================

class RetryExhaustedError(Exception):
    """Raised when all retry attempts fail."""
    def __init__(self, message: str, last_error: Exception, attempts: int):
        super().__init__(message)
        self.last_error = last_error
        self.attempts = attempts


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_attempts: int = 3
    initial_delay: float = 1.0
    max_delay: float = 30.0
    exponential_base: float = 2.0
    retryable_exceptions: tuple = (Exception,)
    non_retryable_exceptions: tuple = (KeyboardInterrupt, SystemExit)

    def get_delay(self, attempt: int) -> float:
        """Calculate delay for given attempt number (1-indexed)."""
        delay = self.initial_delay * (self.exponential_base ** (attempt - 1))
        return min(delay, self.max_delay)


class RetryExecutor:
    """
    Execute functions with retry logic and exponential backoff.
    """

    def __init__(self, config: RetryConfig | None = None):
        self.config = config or RetryConfig()
        self._retry_history: list[dict] = []

    def execute(
        self,
        func: Callable[..., T],
        *args,
        on_retry: Callable[[int, Exception], None] | None = None,
        **kwargs
    ) -> T:
        """
        Execute function with retries.
        
        Args:
            func: Function to execute
            on_retry: Optional callback called on each retry with (attempt, exception)
            
        Returns:
            Function result
            
        Raises:
            RetryExhaustedError: If all attempts fail
        """
        last_error = None
        
        for attempt in range(1, self.config.max_attempts + 1):
            try:
                result = func(*args, **kwargs)
                
                # Record success
                self._retry_history.append({
                    "func": func.__name__,
                    "attempt": attempt,
                    "success": True,
                    "timestamp": utcnow().isoformat()
                })
                
                return result
                
            except self.config.non_retryable_exceptions:
                raise
                
            except self.config.retryable_exceptions as e:
                last_error = e
                
                # Record failure
                self._retry_history.append({
                    "func": func.__name__,
                    "attempt": attempt,
                    "success": False,
                    "error": str(e),
                    "timestamp": utcnow().isoformat()
                })
                
                if attempt < self.config.max_attempts:
                    delay = self.config.get_delay(attempt)
                    
                    if on_retry:
                        on_retry(attempt, e)
                    
                    time.sleep(delay)
        
        raise RetryExhaustedError(
            f"All {self.config.max_attempts} attempts failed",
            last_error,
            self.config.max_attempts
        )

    def get_history(self, limit: int = 50) -> list[dict]:
        """Get recent retry history."""
        return self._retry_history[-limit:]


def with_retry(config: RetryConfig | None = None):
    """
    Decorator to add retry logic to function.
    
    Usage:
        @with_retry(RetryConfig(max_attempts=3))
        def flaky_function():
            ...
    """
    config = config or RetryConfig()
    executor = RetryExecutor(config)
    
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> T:
            return executor.execute(func, *args, **kwargs)
        return wrapper
    return decorator


# =============================================================================
# Critical Error Notification
# =============================================================================

class ErrorSeverity(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class ErrorRecord:
    """Record of an error occurrence."""
    error_id: str
    severity: ErrorSeverity
    error_type: str
    message: str
    stack_trace: str
    context: dict[str, Any]
    timestamp: str = field(default_factory=lambda: utcnow().isoformat())
    acknowledged: bool = False
    acknowledged_at: str | None = None
    acknowledged_by: str | None = None


class CriticalErrorNotifier:
    """
    Manages critical error notifications via file system.
    
    Creates notification files for critical errors that require
    human attention.
    """

    def __init__(self, vault_path: str | Path):
        self.vault_path = Path(vault_path)
        self.errors_dir = self.vault_path / "errors"
        self.critical_dir = self.errors_dir / "critical"
        self.archive_dir = self.errors_dir / "archive"
        
        # Create directories
        for d in [self.errors_dir, self.critical_dir, self.archive_dir]:
            d.mkdir(parents=True, exist_ok=True)
        
        # Error tracking
        self._error_counts: dict[str, int] = {}
        self._recent_errors: list[ErrorRecord] = []
        self._lock = threading.Lock()

    def notify(
        self,
        error: Exception,
        severity: ErrorSeverity = ErrorSeverity.MEDIUM,
        context: dict[str, Any] | None = None
    ) -> ErrorRecord:
        """
        Record an error and create notification if critical.
        
        Returns:
            ErrorRecord with details
        """
        import uuid
        
        error_id = f"err-{uuid.uuid4().hex[:12]}"
        error_type = type(error).__name__
        
        record = ErrorRecord(
            error_id=error_id,
            severity=severity,
            error_type=error_type,
            message=str(error),
            stack_trace=traceback.format_exc(),
            context=context or {}
        )
        
        # Track error
        with self._lock:
            self._error_counts[error_type] = self._error_counts.get(error_type, 0) + 1
            self._recent_errors.append(record)
            if len(self._recent_errors) > 100:
                self._recent_errors = self._recent_errors[-50:]
        
        # Create notification file for high/critical errors
        if severity in (ErrorSeverity.HIGH, ErrorSeverity.CRITICAL):
            self._create_notification_file(record)
        
        # Log all errors
        self._log_error(record)
        
        return record

    def _create_notification_file(self, record: ErrorRecord) -> Path:
        """Create a critical error notification file."""
        import yaml
        
        severity_emoji = {
            ErrorSeverity.CRITICAL: "🔴",
            ErrorSeverity.HIGH: "🟠",
            ErrorSeverity.MEDIUM: "🟡",
            ErrorSeverity.LOW: "🟢"
        }
        
        filepath = self.critical_dir / f"{record.error_id}.md"
        
        frontmatter = {
            "title": f"Critical Error: {record.error_type}",
            "error_id": record.error_id,
            "severity": record.severity.value,
            "error_type": record.error_type,
            "timestamp": record.timestamp,
            "acknowledged": False
        }
        
        yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
        
        content = f"""---
{yaml_str}---

# {severity_emoji[record.severity]} Critical Error Alert

**Error ID:** `{record.error_id}`  
**Type:** `{record.error_type}`  
**Severity:** {record.severity.value.upper()}  
**Time:** {record.timestamp}

---

## Error Message

```
{record.message}
```

## Stack Trace

```python
{record.stack_trace}
```

## Context

```yaml
{yaml.dump(record.context, default_flow_style=False, allow_unicode=True) if record.context else "No additional context"}
```

---

## ✅ To Acknowledge

Edit the frontmatter and set:
```yaml
acknowledged: true
acknowledged_by: "your name"
```

---

## Recommended Actions

1. Review the stack trace to identify the root cause
2. Check if this error is recurring (see error logs)
3. Implement a fix or add error handling
4. Acknowledge this notification once addressed

"""
        filepath.write_text(content, encoding="utf-8")
        return filepath

    def _log_error(self, record: ErrorRecord) -> None:
        """Log error to daily error log."""
        
        today = utcnow().strftime("%Y-%m-%d")
        log_file = self.errors_dir / f"{today}-errors.md"
        
        timestamp = datetime.fromisoformat(record.timestamp).strftime("%H:%M:%S")
        
        severity_emoji = {
            ErrorSeverity.CRITICAL: "🔴",
            ErrorSeverity.HIGH: "🟠",
            ErrorSeverity.MEDIUM: "🟡",
            ErrorSeverity.LOW: "🟢"
        }
        
        entry = f"""
### {severity_emoji[record.severity]} [{timestamp}] {record.error_type}

| Field | Value |
|-------|-------|
| Error ID | `{record.error_id}` |
| Severity | {record.severity.value} |
| Message | {record.message[:100]}{'...' if len(record.message) > 100 else ''} |

<details>
<summary>Stack Trace</summary>

```
{record.stack_trace}
```

</details>

---
"""
        
        if not log_file.exists():
            header = f"""---
title: Error Log - {today}
date: {today}
tags: [errors, log]
---

# Error Log: {today}

---
"""
            log_file.write_text(header + entry, encoding="utf-8")
        else:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(entry)

    def get_unacknowledged(self) -> list[ErrorRecord]:
        """Get list of unacknowledged critical errors."""
        import yaml
        
        unacked = []
        for filepath in self.critical_dir.glob("*.md"):
            try:
                content = filepath.read_text(encoding="utf-8")
                match = re.match(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
                if match:
                    fm = yaml.safe_load(match.group(1)) or {}
                    if not fm.get("acknowledged"):
                        unacked.append(ErrorRecord(
                            error_id=fm.get("error_id", filepath.stem),
                            severity=ErrorSeverity(fm.get("severity", "medium")),
                            error_type=fm.get("error_type", "Unknown"),
                            message="",
                            stack_trace="",
                            context={},
                            timestamp=fm.get("timestamp", "")
                        ))
            except Exception:
                continue
        
        return unacked

    def acknowledge(self, error_id: str, acknowledged_by: str = "system") -> bool:
        """Acknowledge an error and move to archive."""
        import yaml
        
        filepath = self.critical_dir / f"{error_id}.md"
        if not filepath.exists():
            return False
        
        content = filepath.read_text(encoding="utf-8")
        match = re.match(r'^---\s*\n(.*?)\n---(.*)$', content, re.DOTALL)
        
        if match:
            fm = yaml.safe_load(match.group(1)) or {}
            fm["acknowledged"] = True
            fm["acknowledged_at"] = utcnow().isoformat()
            fm["acknowledged_by"] = acknowledged_by
            
            yaml_str = yaml.dump(fm, default_flow_style=False, allow_unicode=True)
            new_content = f"---\n{yaml_str}---{match.group(2)}"
            
            # Move to archive
            archive_path = self.archive_dir / filepath.name
            archive_path.write_text(new_content, encoding="utf-8")
            filepath.unlink()
            
            return True
        
        return False

    def get_error_stats(self) -> dict[str, Any]:
        """Get error statistics."""
        with self._lock:
            return {
                "by_type": dict(self._error_counts),
                "total": sum(self._error_counts.values()),
                "unacknowledged_critical": len(self.get_unacknowledged()),
                "recent_count": len(self._recent_errors)
            }


# =============================================================================
# Status Dashboard
# =============================================================================

class StatusDashboard:
    """
    Auto-updating status dashboard for agent monitoring.
    
    Creates and maintains `status.md` with real-time agent metrics.
    """

    def __init__(
        self,
        vault_path: str | Path,
        update_interval: float = 60.0  # seconds
    ):
        self.vault_path = Path(vault_path)
        self.vault_path.mkdir(parents=True, exist_ok=True)
        self.status_file = self.vault_path / "status.md"
        self.update_interval = update_interval
        
        # Data sources
        self._metrics: dict[str, Any] = {}
        self._components: dict[str, dict] = {}
        self._recent_events: list[dict] = []
        self._lock = threading.Lock()
        
        # Update thread
        self._running = False
        self._thread: threading.Thread | None = None
        
        # Initialize
        self._last_update = None
        self._update_count = 0

    def register_component(self, name: str, status_fn: Callable[[], dict]) -> None:
        """Register a component that provides status information."""
        with self._lock:
            self._components[name] = {"status_fn": status_fn, "last_status": {}}

    def update_metric(self, name: str, value: Any) -> None:
        """Update a metric value."""
        with self._lock:
            self._metrics[name] = {
                "value": value,
                "updated": utcnow().isoformat()
            }

    def record_event(self, event_type: str, details: dict) -> None:
        """Record an event for the dashboard."""
        with self._lock:
            self._recent_events.append({
                "type": event_type,
                "details": details,
                "timestamp": utcnow().isoformat()
            })
            # Keep only recent events
            if len(self._recent_events) > 50:
                self._recent_events = self._recent_events[-30:]

    def _collect_status(self) -> dict[str, Any]:
        """Collect status from all sources."""
        status = {
            "timestamp": utcnow().isoformat(),
            "update_count": self._update_count,
            "metrics": {},
            "components": {},
            "recent_events": []
        }
        
        with self._lock:
            # Collect metrics
            status["metrics"] = dict(self._metrics)
            
            # Collect component status
            for name, comp in self._components.items():
                try:
                    comp_status = comp["status_fn"]()
                    comp["last_status"] = comp_status
                    status["components"][name] = {
                        "status": "healthy",
                        "data": comp_status
                    }
                except Exception as e:
                    status["components"][name] = {
                        "status": "error",
                        "error": str(e)
                    }
            
            # Recent events
            status["recent_events"] = list(self._recent_events[-10:])
        
        return status

    def _generate_dashboard(self, status: dict) -> str:
        """Generate markdown dashboard content."""
        import yaml
        
        now = datetime.fromisoformat(status["timestamp"])
        
        # Determine overall health
        component_statuses = [c.get("status") for c in status["components"].values()]
        if all(s == "healthy" for s in component_statuses):
            overall_health = "🟢 Healthy"
        elif any(s == "error" for s in component_statuses):
            overall_health = "🔴 Degraded"
        else:
            overall_health = "🟡 Unknown"
        
        frontmatter = {
            "title": "Agent Status Dashboard",
            "updated": status["timestamp"],
            "update_count": status["update_count"],
            "tags": ["status", "dashboard", "auto-generated"]
        }
        
        yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
        
        content = f"""---
{yaml_str}---

# 🤖 Agent Status Dashboard

> Auto-updated every {self.update_interval:.0f} seconds

**Last Update:** {now.strftime('%Y-%m-%d %H:%M:%S')} UTC  
**Overall Health:** {overall_health}  
**Updates:** #{status['update_count']}

---

## 📊 System Metrics

| Metric | Value | Updated |
|--------|-------|---------|
"""
        
        for name, metric in status["metrics"].items():
            value = metric["value"]
            if isinstance(value, float):
                value = f"{value:.2f}"
            updated = datetime.fromisoformat(metric["updated"]).strftime("%H:%M:%S")
            content += f"| {name} | `{value}` | {updated} |\n"
        
        if not status["metrics"]:
            content += "| _No metrics_ | - | - |\n"
        
        content += """
---

## 🔧 Components

"""
        
        for name, comp in status["components"].items():
            if comp["status"] == "healthy":
                icon = "✅"
            else:
                icon = "❌"
            
            content += f"### {icon} {name}\n\n"
            
            if comp["status"] == "error":
                content += f"**Error:** {comp.get('error', 'Unknown')}\n\n"
            else:
                comp_data = comp.get("data", {})
                if comp_data:
                    content += "| Property | Value |\n|----------|-------|\n"
                    for k, v in comp_data.items():
                        if isinstance(v, dict):
                            v = json.dumps(v)[:50] + "..."
                        content += f"| {k} | `{v}` |\n"
                    content += "\n"
        
        if not status["components"]:
            content += "_No components registered_\n"
        
        content += """
---

## 📜 Recent Events

| Time | Type | Details |
|------|------|---------|
"""
        
        for event in reversed(status["recent_events"]):
            ts = datetime.fromisoformat(event["timestamp"]).strftime("%H:%M:%S")
            details = json.dumps(event["details"])[:40] + "..." if len(json.dumps(event["details"])) > 40 else json.dumps(event["details"])
            content += f"| {ts} | {event['type']} | `{details}` |\n"
        
        if not status["recent_events"]:
            content += "| - | _No recent events_ | - |\n"
        
        content += f"""
---

## 📈 Health History

```
Update #{status['update_count']} at {now.strftime('%H:%M:%S')}
Components: {len(status['components'])} registered
Metrics: {len(status['metrics'])} tracked
Events: {len(status['recent_events'])} recent
```

---

_This dashboard is automatically generated. Do not edit manually._
"""
        
        return content

    def _update_loop(self):
        """Background update loop."""
        while self._running:
            try:
                self._update_count += 1
                status = self._collect_status()
                content = self._generate_dashboard(status)
                self.status_file.write_text(content, encoding="utf-8")
                self._last_update = utcnow()
            except Exception as e:
                print(f"Dashboard update error: {e}")
            
            # Sleep in small increments for faster shutdown
            for _ in range(int(self.update_interval)):
                if not self._running:
                    break
                time.sleep(1)

    def start(self) -> None:
        """Start auto-updating dashboard."""
        if self._running:
            return
        
        self._running = True
        self._thread = threading.Thread(target=self._update_loop, daemon=True, name="Dashboard")
        self._thread.start()

    def stop(self) -> None:
        """Stop auto-updating."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None

    def force_update(self) -> None:
        """Force an immediate dashboard update."""
        self._update_count += 1
        status = self._collect_status()
        content = self._generate_dashboard(status)
        self.status_file.write_text(content, encoding="utf-8")
        self._last_update = utcnow()


# =============================================================================
# Safe Executor (Combines All Safety Layers)
# =============================================================================

@dataclass
class ExecutionResult:
    """Result of a safe execution."""
    success: bool
    result: Any = None
    error: Exception | None = None
    error_record: ErrorRecord | None = None
    attempts: int = 1
    execution_time: float = 0.0
    validated: bool = True
    validation_errors: list[str] = field(default_factory=list)


class SafeExecutor:
    """
    Combines all safety layers into a single executor.
    
    - Schema validation
    - Execution timeout
    - Retry with exponential backoff
    - Error notification
    - Dashboard integration
    """

    def __init__(
        self,
        vault_path: str | Path,
        timeout: float = 30.0,
        max_retries: int = 3,
        dashboard_interval: float = 60.0
    ):
        self.vault_path = Path(vault_path)
        self.timeout = timeout
        
        # Components
        self.timeout_executor = TimeoutExecutor(default_timeout=timeout)
        self.retry_executor = RetryExecutor(RetryConfig(
            max_attempts=max_retries,
            initial_delay=1.0,
            exponential_base=2.0,
            retryable_exceptions=(Exception,),
            non_retryable_exceptions=(KeyboardInterrupt, SystemExit, SchemaValidationError)
        ))
        self.error_notifier = CriticalErrorNotifier(vault_path)
        self.dashboard = StatusDashboard(vault_path, update_interval=dashboard_interval)
        
        # Register self as component
        self.dashboard.register_component("SafeExecutor", self._get_status)
        
        # Metrics
        self._execution_count = 0
        self._success_count = 0
        self._failure_count = 0
        self._total_time = 0.0
        self._lock = threading.Lock()

    def _get_status(self) -> dict:
        """Get executor status for dashboard."""
        with self._lock:
            return {
                "executions": self._execution_count,
                "successes": self._success_count,
                "failures": self._failure_count,
                "success_rate": f"{self._success_count / max(1, self._execution_count) * 100:.1f}%",
                "avg_time": f"{self._total_time / max(1, self._execution_count):.2f}s"
            }

    def execute(
        self,
        func: Callable[..., T],
        action_type: str,
        action_data: dict,
        *args,
        **kwargs
    ) -> ExecutionResult:
        """
        Execute function with all safety layers.
        
        Args:
            func: Function to execute
            action_type: Type of action (for validation)
            action_data: Action data (for validation)
            *args, **kwargs: Arguments to pass to func
            
        Returns:
            ExecutionResult with outcome details
        """
        start_time = time.time()
        result = ExecutionResult(success=False)
        
        with self._lock:
            self._execution_count += 1
        
        # Step 1: Validate action data
        is_valid, errors = ActionSchema.validate(action_type, action_data)
        result.validated = is_valid
        result.validation_errors = errors
        
        if not is_valid:
            result.error = SchemaValidationError(
                f"Validation failed for {action_type}",
                errors
            )
            self._record_failure(result, start_time)
            return result
        
        # Step 2: Execute with timeout and retry
        attempts = 0
        
        def on_retry(attempt: int, error: Exception):
            nonlocal attempts
            attempts = attempt
            self.dashboard.record_event("retry", {
                "action": action_type,
                "attempt": attempt,
                "error": str(error)[:100]
            })
        
        try:
            # Wrap with timeout
            def timed_func():
                return self.timeout_executor.execute(func, *args, timeout=self.timeout, **kwargs)
            
            # Execute with retry
            result.result = self.retry_executor.execute(timed_func, on_retry=on_retry)
            result.success = True
            result.attempts = attempts + 1
            
            self._record_success(result, start_time)
            
        except RetryExhaustedError as e:
            result.error = e.last_error
            result.attempts = e.attempts
            self._record_failure(result, start_time, severity=ErrorSeverity.HIGH)
            
        except ExecutionTimeoutError as e:
            result.error = e
            result.attempts = attempts + 1
            self._record_failure(result, start_time, severity=ErrorSeverity.HIGH)
            
        except SchemaValidationError as e:
            result.error = e
            result.validation_errors = e.errors
            self._record_failure(result, start_time, severity=ErrorSeverity.MEDIUM)
            
        except Exception as e:
            result.error = e
            result.attempts = attempts + 1
            self._record_failure(result, start_time, severity=ErrorSeverity.CRITICAL)
        
        result.execution_time = time.time() - start_time
        return result

    def _record_success(self, result: ExecutionResult, start_time: float):
        """Record successful execution."""
        with self._lock:
            self._success_count += 1
            self._total_time += time.time() - start_time
        
        self.dashboard.record_event("execution_success", {
            "attempts": result.attempts,
            "time": f"{time.time() - start_time:.2f}s"
        })

    def _record_failure(
        self,
        result: ExecutionResult,
        start_time: float,
        severity: ErrorSeverity = ErrorSeverity.MEDIUM
    ):
        """Record failed execution."""
        with self._lock:
            self._failure_count += 1
            self._total_time += time.time() - start_time
        
        if result.error:
            result.error_record = self.error_notifier.notify(
                result.error,
                severity=severity,
                context={
                    "attempts": result.attempts,
                    "validation_errors": result.validation_errors
                }
            )
        
        self.dashboard.record_event("execution_failure", {
            "error": str(result.error)[:100] if result.error else "unknown",
            "attempts": result.attempts,
            "severity": severity.value
        })

    def start(self):
        """Start the dashboard."""
        self.dashboard.start()

    def stop(self):
        """Stop all components."""
        self.dashboard.stop()
        self.timeout_executor.shutdown()

    def get_stats(self) -> dict:
        """Get comprehensive stats."""
        return {
            "executor": self._get_status(),
            "errors": self.error_notifier.get_error_stats(),
            "retries": self.retry_executor.get_history(limit=10)
        }


# =============================================================================
# Demo
# =============================================================================

if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import shutil
    
    print("=" * 60)
    print("Safety Layers Demo")
    print("=" * 60)

    # Setup
    vault_path = Path("demo_vault")
    shutil.rmtree(vault_path, ignore_errors=True)

    # Create safe executor
    executor = SafeExecutor(
        vault_path=vault_path,
        timeout=5.0,
        max_retries=3,
        dashboard_interval=10.0  # 10 seconds for demo
    )
    executor.start()

    print("\n✓ SafeExecutor initialized")
    print(f"  Timeout: {executor.timeout}s")
    print("  Max retries: 3")
    print(f"  Dashboard: {executor.dashboard.status_file}")

    # Test 1: Schema Validation
    print("\n--- Test 1: Schema Validation ---\n")

    # Valid data
    valid_data = {
        "filename": "test.txt",
        "content_sample": "This is test content.",
        "detected_type": "general",
        "importance": 0.5
    }
    is_valid, errors = ActionSchema.validate("summarize", valid_data)
    print(f"Valid data: {'✅ Passed' if is_valid else '❌ Failed'}")

    # Invalid data
    invalid_data = {
        "filename": "",  # Too short
        "content_sample": "x" * 60000,  # Too long
        "detected_type": "invalid_type",  # Not in enum
        "importance": 1.5  # Above max
    }
    is_valid, errors = ActionSchema.validate("summarize", invalid_data)
    print(f"Invalid data: {'✅ Passed' if is_valid else '❌ Failed'}")
    for err in errors[:3]:
        print(f"  - {err}")

    # Security check
    dangerous_data = {"filename": "test.txt", "path": "../../../etc/passwd"}
    is_valid, errors = ActionSchema.validate("summarize", dangerous_data)
    print(f"Dangerous path: {'✅ Blocked' if not is_valid else '❌ Allowed!'}")

    # Test 2: Timeout
    print("\n--- Test 2: Execution Timeout ---\n")

    def slow_function():
        time.sleep(10)
        return "done"

    result = executor.execute(
        slow_function,
        action_type="summarize",
        action_data={"filename": "test.txt", "content_sample": "test"}
    )
    print(f"Slow function: {'✅ Timed out' if not result.success else '❌ Completed'}")
    print(f"  Error: {type(result.error).__name__ if result.error else 'None'}")

    # Test 3: Retry
    print("\n--- Test 3: Retry Logic ---\n")

    attempt_count = 0
    def flaky_function():
        global attempt_count
        attempt_count += 1
        if attempt_count < 3:
            raise ValueError(f"Flaky error on attempt {attempt_count}")
        return f"Success on attempt {attempt_count}"

    attempt_count = 0
    result = executor.execute(
        flaky_function,
        action_type="summarize",
        action_data={"filename": "test.txt", "content_sample": "test"}
    )
    print(f"Flaky function: {'✅ Succeeded' if result.success else '❌ Failed'}")
    print(f"  Attempts: {result.attempts}")
    print(f"  Result: {result.result}")

    # Test 4: Critical Error
    print("\n--- Test 4: Critical Error Notification ---\n")

    def critical_failure():
        raise RuntimeError("Database connection lost!")

    result = executor.execute(
        critical_failure,
        action_type="summarize",
        action_data={"filename": "test.txt", "content_sample": "test"}
    )
    print(f"Critical failure: {'✅ Notified' if result.error_record else '❌ Not notified'}")
    if result.error_record:
        print(f"  Error ID: {result.error_record.error_id}")
        print(f"  Severity: {result.error_record.severity.value}")

    # Check for notification file
    critical_files = list((vault_path / "errors" / "critical").glob("*.md"))
    print(f"  Notification files: {len(critical_files)}")

    # Test 5: Dashboard
    print("\n--- Test 5: Status Dashboard ---\n")

    # Add some metrics
    executor.dashboard.update_metric("documents_processed", 42)
    executor.dashboard.update_metric("queue_size", 5)
    executor.dashboard.update_metric("uptime_hours", 2.5)

    # Force update
    executor.dashboard.force_update()

    print(f"Dashboard created: {executor.dashboard.status_file}")
    print("\nDashboard content preview:")
    print("-" * 40)
    content = executor.dashboard.status_file.read_text(encoding="utf-8")
    print(content[:1500])
    print("...")
    print("-" * 40)

    # Show stats
    print("\n--- Final Stats ---\n")
    stats = executor.get_stats()
    print(f"Executor stats: {stats['executor']}")
    print(f"Error stats: {stats['errors']}")

    # Cleanup
    executor.stop()
    shutil.rmtree(vault_path, ignore_errors=True)

    print("\n" + "=" * 60)
    print("Demo complete!")
    print("=" * 60)
