"""
Approval Workflow for Autonomous Agent Actions.

Implements human-in-the-loop approval for agent decisions.
"""

import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable
import yaml
import re


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# =============================================================================
# Approval Models
# =============================================================================

class ApprovalStatus(Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class ApprovalUrgency(Enum):
    LOW = "low"           # Can wait hours
    NORMAL = "normal"     # Should be reviewed within an hour
    HIGH = "high"         # Needs attention within minutes
    CRITICAL = "critical" # Immediate attention required


@dataclass
class ApprovalRequest:
    """A request for human approval."""
    request_id: str
    action_type: str
    description: str
    context: dict[str, Any]
    urgency: ApprovalUrgency = ApprovalUrgency.NORMAL
    status: ApprovalStatus = ApprovalStatus.PENDING
    
    # Timing
    created_at: str = field(default_factory=lambda: utcnow().isoformat())
    timeout_seconds: int = 300  # 5 minutes default
    resolved_at: str | None = None
    
    # Response
    approved_by: str | None = None
    rejection_reason: str | None = None
    notes: str | None = None
    
    def is_expired(self) -> bool:
        """Check if request has timed out."""
        if self.status != ApprovalStatus.PENDING:
            return False
        created = datetime.fromisoformat(self.created_at)
        elapsed = (utcnow() - created).total_seconds()
        return elapsed > self.timeout_seconds
    
    def time_remaining(self) -> float:
        """Seconds remaining before timeout."""
        created = datetime.fromisoformat(self.created_at)
        elapsed = (utcnow() - created).total_seconds()
        return max(0, self.timeout_seconds - elapsed)
    
    def to_dict(self) -> dict:
        return {
            "request_id": self.request_id,
            "action_type": self.action_type,
            "description": self.description,
            "context": self.context,
            "urgency": self.urgency.value,
            "status": self.status.value,
            "created_at": self.created_at,
            "timeout_seconds": self.timeout_seconds,
            "resolved_at": self.resolved_at,
            "approved_by": self.approved_by,
            "rejection_reason": self.rejection_reason,
            "notes": self.notes
        }


@dataclass
class ApprovalPolicy:
    """
    Policy for determining which actions need approval.
    
    Can be configured from strict (all actions) to relaxed (only high-risk).
    """
    
    # Actions that always need approval
    always_require: set[str] = field(default_factory=set)
    
    # Actions that never need approval
    never_require: set[str] = field(default_factory=set)
    
    # Default behavior for unlisted actions
    default_requires_approval: bool = True
    
    # Thresholds
    importance_threshold: float = 0.0  # Require approval if importance >= threshold
    
    # Auto-approve conditions
    auto_approve_after_n_similar: int = 0  # Auto-approve after N similar approved actions (0 = disabled)
    
    @classmethod
    def strict(cls) -> "ApprovalPolicy":
        """All actions require approval."""
        return cls(
            always_require=set(),
            never_require=set(),
            default_requires_approval=True,
            importance_threshold=0.0
        )
    
    @classmethod
    def moderate(cls) -> "ApprovalPolicy":
        """Only significant actions require approval."""
        return cls(
            always_require={"summarize", "flag_review"},
            never_require={"ignore"},
            default_requires_approval=True,
            importance_threshold=0.5
        )
    
    @classmethod
    def relaxed(cls) -> "ApprovalPolicy":
        """Only high-risk actions require approval."""
        return cls(
            always_require={"flag_review"},
            never_require={"ignore", "categorize"},
            default_requires_approval=False,
            importance_threshold=0.8
        )
    
    @classmethod
    def autonomous(cls) -> "ApprovalPolicy":
        """No actions require approval (fully autonomous)."""
        return cls(
            always_require=set(),
            never_require=set(),
            default_requires_approval=False,
            importance_threshold=1.1  # Never met
        )
    
    def requires_approval(self, action_type: str, importance: float = 0.5) -> bool:
        """Check if an action requires approval."""
        action_lower = action_type.lower()
        
        # Check explicit lists first
        if action_lower in self.never_require:
            return False
        if action_lower in self.always_require:
            return True
        
        # Check importance threshold
        if importance >= self.importance_threshold:
            return True
        
        # Fall back to default
        return self.default_requires_approval


# =============================================================================
# Approval Manager
# =============================================================================

class ApprovalManager:
    """
    Manages approval requests with file-based human interaction.
    
    Creates approval request files in Obsidian-compatible markdown format.
    Polls for human responses by checking if `approved: true` or `approved: false`
    is added to the frontmatter.
    """

    def __init__(
        self,
        vault_path: str | Path,
        policy: ApprovalPolicy | None = None,
        poll_interval: float = 2.0,
        default_timeout: int = 300  # 5 minutes
    ):
        self.vault_path = Path(vault_path)
        self.policy = policy or ApprovalPolicy.strict()
        self.poll_interval = poll_interval
        self.default_timeout = default_timeout
        
        # Directories
        self.pending_dir = self.vault_path / "approval" / "pending"
        self.approved_dir = self.vault_path / "approval" / "approved"
        self.rejected_dir = self.vault_path / "approval" / "rejected"
        self.log_dir = self.vault_path / "approval" / "logs"
        
        # Create directories
        for d in [self.pending_dir, self.approved_dir, self.rejected_dir, self.log_dir]:
            d.mkdir(parents=True, exist_ok=True)
        
        # Tracking
        self._pending_requests: dict[str, ApprovalRequest] = {}
        self._approval_history: list[ApprovalRequest] = []
        self._lock = threading.Lock()
        
        # Callbacks
        self._on_approved: list[Callable[[ApprovalRequest], None]] = []
        self._on_rejected: list[Callable[[ApprovalRequest], None]] = []
        self._on_timeout: list[Callable[[ApprovalRequest], None]] = []
        
        # Statistics for auto-approval learning
        self._approval_stats: dict[str, dict] = {}  # action_type -> {approved: N, rejected: N}

    def on_approved(self, callback: Callable[[ApprovalRequest], None]) -> None:
        """Register callback for when a request is approved."""
        self._on_approved.append(callback)

    def on_rejected(self, callback: Callable[[ApprovalRequest], None]) -> None:
        """Register callback for when a request is rejected."""
        self._on_rejected.append(callback)

    def on_timeout(self, callback: Callable[[ApprovalRequest], None]) -> None:
        """Register callback for when a request times out."""
        self._on_timeout.append(callback)

    def needs_approval(self, action_type: str, importance: float = 0.5) -> bool:
        """Check if an action needs approval based on policy."""
        # Check auto-approve based on history
        if self.policy.auto_approve_after_n_similar > 0:
            stats = self._approval_stats.get(action_type.lower(), {})
            approved_count = stats.get("approved", 0)
            if approved_count >= self.policy.auto_approve_after_n_similar:
                return False
        
        return self.policy.requires_approval(action_type, importance)

    def request_approval(
        self,
        request_id: str,
        action_type: str,
        description: str,
        context: dict[str, Any],
        urgency: ApprovalUrgency = ApprovalUrgency.NORMAL,
        timeout_seconds: int | None = None
    ) -> ApprovalRequest:
        """
        Create an approval request and wait for human response.
        
        This method blocks until approved, rejected, or timeout.
        """
        timeout = timeout_seconds or self.default_timeout
        
        request = ApprovalRequest(
            request_id=request_id,
            action_type=action_type,
            description=description,
            context=context,
            urgency=urgency,
            timeout_seconds=timeout
        )
        
        # Create the approval file
        self._create_approval_file(request)
        
        # Track the request
        with self._lock:
            self._pending_requests[request_id] = request
        
        # Log the request
        self._log_event("request_created", request)
        
        # Poll for response
        request = self._wait_for_response(request)
        
        # Clean up and log
        with self._lock:
            self._pending_requests.pop(request_id, None)
            self._approval_history.append(request)
        
        self._log_event("request_resolved", request)
        self._update_stats(request)
        
        return request

    def request_approval_async(
        self,
        request_id: str,
        action_type: str,
        description: str,
        context: dict[str, Any],
        callback: Callable[[ApprovalRequest], None],
        urgency: ApprovalUrgency = ApprovalUrgency.NORMAL,
        timeout_seconds: int | None = None
    ) -> ApprovalRequest:
        """
        Create an approval request without blocking.
        
        Callback is called when the request is resolved.
        """
        timeout = timeout_seconds or self.default_timeout
        
        request = ApprovalRequest(
            request_id=request_id,
            action_type=action_type,
            description=description,
            context=context,
            urgency=urgency,
            timeout_seconds=timeout
        )
        
        # Create the approval file
        self._create_approval_file(request)
        
        # Track the request
        with self._lock:
            self._pending_requests[request_id] = request
        
        # Log the request
        self._log_event("request_created", request)
        
        # Start polling in background
        def poll_and_callback():
            result = self._wait_for_response(request)
            with self._lock:
                self._pending_requests.pop(request_id, None)
                self._approval_history.append(result)
            self._log_event("request_resolved", result)
            self._update_stats(result)
            callback(result)
        
        thread = threading.Thread(target=poll_and_callback, daemon=True)
        thread.start()
        
        return request

    def _create_approval_file(self, request: ApprovalRequest) -> Path:
        """Create the approval request markdown file."""
        filepath = self.pending_dir / f"{request.request_id}.md"
        
        urgency_emoji = {
            ApprovalUrgency.LOW: "🟢",
            ApprovalUrgency.NORMAL: "🟡",
            ApprovalUrgency.HIGH: "🟠",
            ApprovalUrgency.CRITICAL: "🔴"
        }
        
        frontmatter = {
            "title": f"Approval Request: {request.action_type}",
            "request_id": request.request_id,
            "action_type": request.action_type,
            "urgency": request.urgency.value,
            "status": "pending",
            "created_at": request.created_at,
            "timeout_seconds": request.timeout_seconds,
            "approved": None,  # Human sets this to true or false
        }
        
        yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
        
        # Calculate deadline
        from datetime import timedelta
        created = datetime.fromisoformat(request.created_at)
        deadline = created + timedelta(seconds=request.timeout_seconds)
        deadline_str = deadline.strftime("%Y-%m-%d %H:%M:%S")
        
        content = f"""---
{yaml_str}---

# {urgency_emoji[request.urgency]} Approval Request

**Action:** `{request.action_type}`  
**Urgency:** {request.urgency.value.upper()}  
**Deadline:** {deadline_str} ({request.timeout_seconds}s timeout)

---

## Description

{request.description}

## Context

```yaml
{yaml.dump(request.context, default_flow_style=False, allow_unicode=True)}```

---

## ✅ To Approve

Edit the frontmatter above and set:
```yaml
approved: true
```

## ❌ To Reject

Edit the frontmatter above and set:
```yaml
approved: false
rejection_reason: "Your reason here"
```

---

**Note:** This request will automatically timeout and be cancelled if not reviewed within {request.timeout_seconds} seconds.

"""
        filepath.write_text(content, encoding="utf-8")
        return filepath

    def _wait_for_response(self, request: ApprovalRequest) -> ApprovalRequest:
        """Poll for human response until approved, rejected, or timeout."""
        filepath = self.pending_dir / f"{request.request_id}.md"
        
        while True:
            # Check timeout
            if request.is_expired():
                request.status = ApprovalStatus.TIMEOUT
                request.resolved_at = utcnow().isoformat()
                self._move_approval_file(request, self.rejected_dir)
                for cb in self._on_timeout:
                    try:
                        cb(request)
                    except Exception:
                        pass
                return request
            
            # Check file for response
            if filepath.exists():
                try:
                    content = filepath.read_text(encoding="utf-8")
                    response = self._parse_response(content)
                    
                    if response.get("approved") is True:
                        request.status = ApprovalStatus.APPROVED
                        request.resolved_at = utcnow().isoformat()
                        request.approved_by = response.get("approved_by", "human")
                        request.notes = response.get("notes")
                        self._move_approval_file(request, self.approved_dir)
                        for cb in self._on_approved:
                            try:
                                cb(request)
                            except Exception:
                                pass
                        return request
                    
                    elif response.get("approved") is False:
                        request.status = ApprovalStatus.REJECTED
                        request.resolved_at = utcnow().isoformat()
                        request.rejection_reason = response.get("rejection_reason", "No reason provided")
                        request.notes = response.get("notes")
                        self._move_approval_file(request, self.rejected_dir)
                        for cb in self._on_rejected:
                            try:
                                cb(request)
                            except Exception:
                                pass
                        return request
                        
                except Exception:
                    pass
            
            time.sleep(self.poll_interval)

    def _parse_response(self, content: str) -> dict:
        """Parse the approval file for response."""
        match = re.match(r'^---\s*\n(.*?)\n---', content, re.DOTALL)
        if not match:
            return {}
        
        try:
            frontmatter = yaml.safe_load(match.group(1))
            return frontmatter or {}
        except Exception:
            return {}

    def _move_approval_file(self, request: ApprovalRequest, target_dir: Path) -> None:
        """Move approval file to resolved directory."""
        source = self.pending_dir / f"{request.request_id}.md"
        target = target_dir / f"{request.request_id}.md"
        
        if source.exists():
            # Update the file with resolution info
            content = source.read_text(encoding="utf-8")
            
            # Update frontmatter
            match = re.match(r'^---\s*\n(.*?)\n---(.*)$', content, re.DOTALL)
            if match:
                try:
                    frontmatter = yaml.safe_load(match.group(1)) or {}
                    frontmatter["status"] = request.status.value
                    frontmatter["resolved_at"] = request.resolved_at
                    if request.approved_by:
                        frontmatter["approved_by"] = request.approved_by
                    if request.rejection_reason:
                        frontmatter["rejection_reason"] = request.rejection_reason
                    
                    yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
                    content = f"---\n{yaml_str}---{match.group(2)}"
                except Exception:
                    pass
            
            target.write_text(content, encoding="utf-8")
            source.unlink()

    def _log_event(self, event_type: str, request: ApprovalRequest) -> None:
        """Log an approval event."""
        today = utcnow().strftime("%Y-%m-%d")
        log_file = self.log_dir / f"{today}.md"
        
        timestamp = utcnow().strftime("%H:%M:%S")
        
        status_emoji = {
            ApprovalStatus.PENDING: "⏳",
            ApprovalStatus.APPROVED: "✅",
            ApprovalStatus.REJECTED: "❌",
            ApprovalStatus.TIMEOUT: "⏰",
            ApprovalStatus.CANCELLED: "🚫"
        }
        
        entry = f"""
### {status_emoji.get(request.status, "📝")} [{timestamp}] {event_type.replace("_", " ").title()}

| Field | Value |
|-------|-------|
| Request ID | `{request.request_id}` |
| Action | `{request.action_type}` |
| Status | {request.status.value} |
| Urgency | {request.urgency.value} |
"""
        
        if request.status == ApprovalStatus.APPROVED:
            entry += f"| Approved By | {request.approved_by or 'unknown'} |\n"
        elif request.status == ApprovalStatus.REJECTED:
            entry += f"| Rejection Reason | {request.rejection_reason or 'none'} |\n"
        elif request.status == ApprovalStatus.TIMEOUT:
            entry += f"| Timeout | {request.timeout_seconds}s |\n"
        
        entry += "\n---\n"
        
        if not log_file.exists():
            header = f"""---
title: Approval Log - {today}
date: {today}
tags: [approval, log]
---

# Approval Decisions Log: {today}

---
"""
            log_file.write_text(header + entry, encoding="utf-8")
        else:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(entry)

    def _update_stats(self, request: ApprovalRequest) -> None:
        """Update approval statistics for learning."""
        action = request.action_type.lower()
        
        if action not in self._approval_stats:
            self._approval_stats[action] = {"approved": 0, "rejected": 0, "timeout": 0}
        
        if request.status == ApprovalStatus.APPROVED:
            self._approval_stats[action]["approved"] += 1
        elif request.status == ApprovalStatus.REJECTED:
            self._approval_stats[action]["rejected"] += 1
        elif request.status == ApprovalStatus.TIMEOUT:
            self._approval_stats[action]["timeout"] += 1

    def get_pending_requests(self) -> list[ApprovalRequest]:
        """Get all pending approval requests."""
        with self._lock:
            return list(self._pending_requests.values())

    def get_approval_history(self, limit: int = 50) -> list[ApprovalRequest]:
        """Get recent approval history."""
        return self._approval_history[-limit:]

    def get_stats(self) -> dict[str, Any]:
        """Get approval statistics."""
        total_approved = sum(s["approved"] for s in self._approval_stats.values())
        total_rejected = sum(s["rejected"] for s in self._approval_stats.values())
        total_timeout = sum(s["timeout"] for s in self._approval_stats.values())
        
        return {
            "by_action": self._approval_stats,
            "totals": {
                "approved": total_approved,
                "rejected": total_rejected,
                "timeout": total_timeout,
                "total": total_approved + total_rejected + total_timeout
            },
            "pending": len(self._pending_requests)
        }

    def cancel_request(self, request_id: str) -> bool:
        """Cancel a pending request."""
        with self._lock:
            request = self._pending_requests.get(request_id)
            if not request:
                return False
            
            request.status = ApprovalStatus.CANCELLED
            request.resolved_at = utcnow().isoformat()
            self._move_approval_file(request, self.rejected_dir)
            self._pending_requests.pop(request_id, None)
            
        self._log_event("request_cancelled", request)
        return True


# =============================================================================
# Approval-Aware Task Executor
# =============================================================================

from task_decomposition import (
    Task, SubTask, TaskStatus, ActionType, DocumentContext,
    DocumentProcessingTask
)


class ApprovalAwareTaskExecutor:
    """
    Task executor that integrates approval workflow.
    
    Wraps DocumentProcessingTask to add approval gates.
    """

    def __init__(
        self,
        file_editor,
        vault_path: str = "agent_vault",
        policy: ApprovalPolicy | None = None,
        approval_timeout: int = 300
    ):
        self.task_engine = DocumentProcessingTask(file_editor, vault_path)
        self.approval_manager = ApprovalManager(
            vault_path=vault_path,
            policy=policy or ApprovalPolicy.strict(),
            default_timeout=approval_timeout
        )
        self.vault_path = Path(vault_path)

    def create_task(self, event_data: dict) -> Task:
        """Create a task with approval subtask if needed."""
        task = self.task_engine.create_task(event_data)
        
        # Insert approval subtask after 'decide' and before 'execute'
        # Find the position
        execute_idx = next(
            (i for i, st in enumerate(task.subtasks) if st.task_id == "execute"),
            len(task.subtasks)
        )
        
        approval_subtask = SubTask(
            task_id="approval",
            name="Request Approval",
            description="Wait for human approval of the decided action"
        )
        task.subtasks.insert(execute_idx, approval_subtask)
        
        return task

    def execute_task(self, task: Task, blocking: bool = True) -> Task:
        """
        Execute task with approval workflow.
        
        Args:
            task: The task to execute
            blocking: If True, wait for approval. If False, return pending task.
        """
        task.status = TaskStatus.IN_PROGRESS
        
        # Step 1: Detect Document
        detect_result = self._step_detect(task)
        if not detect_result:
            task.status = TaskStatus.FAILED
            return task
        
        # Step 2: Extract Information
        context = self._step_extract(task)
        if not context:
            task.status = TaskStatus.FAILED
            return task
        
        # Step 3: Decide Action
        action, rule_id, reason = self._step_decide(task, context)
        
        # Step 4: Request Approval (if needed)
        approved = self._step_approval(task, context, action, reason, blocking)
        
        if not blocking and task.get_subtask("approval").status == TaskStatus.IN_PROGRESS:
            # Return early, approval pending
            return task
        
        if not approved:
            # Not approved or timed out
            task.status = TaskStatus.FAILED
            task.completed_at = utcnow().isoformat()
            return task
        
        # Step 5: Execute Action
        output_path = self._step_execute(task, context, action)
        
        # Step 6: Verify Completion
        self._step_verify(task, output_path, action)
        
        # Update overall status
        if task.is_complete():
            failed = any(st.status == TaskStatus.FAILED for st in task.subtasks)
            task.status = TaskStatus.FAILED if failed else TaskStatus.COMPLETED
            task.completed_at = utcnow().isoformat()
        
        return task

    def _step_detect(self, task: Task) -> bool:
        """Step 1: Detect and validate the document."""
        subtask = task.get_subtask("detect")
        subtask.start()
        
        event_data = task.context.get("event_data", {})
        filepath = event_data.get("path", "")
        
        if not filepath:
            subtask.fail("No file path in event data")
            return False
        
        if not Path(filepath).exists():
            subtask.fail(f"File no longer exists: {filepath}")
            return False
        
        subtask.complete({
            "filepath": filepath,
            "filename": event_data.get("filename", Path(filepath).name),
            "detected_at": utcnow().isoformat()
        })
        return True

    def _step_extract(self, task: Task) -> DocumentContext | None:
        """Step 2: Extract key information."""
        subtask = task.get_subtask("extract")
        subtask.start()
        
        event_data = task.context.get("event_data", {})
        
        try:
            context = DocumentContext.from_event_data(event_data)
            
            task.context["document_context"] = {
                "filename": context.filename,
                "type": context.detected_type,
                "importance": context.importance_score,
                "word_count": context.word_count,
                "keywords": context.keywords[:5]
            }
            
            subtask.complete({
                "detected_type": context.detected_type,
                "importance_score": round(context.importance_score, 2),
                "word_count": context.word_count
            })
            return context
            
        except Exception as e:
            subtask.fail(f"Failed to extract information: {e}")
            return None

    def _step_decide(self, task: Task, context: DocumentContext) -> tuple[ActionType, str, str]:
        """Step 3: Decide what action to take."""
        subtask = task.get_subtask("decide")
        subtask.start()
        
        action, rule_id, reason = self.task_engine.reasoning_engine.decide(context)
        
        task.context["decision"] = {
            "action": action.value,
            "rule_id": rule_id,
            "reason": reason
        }
        
        subtask.complete({
            "action": action.value,
            "rule_id": rule_id,
            "reason": reason
        })
        
        return action, rule_id, reason

    def _step_approval(
        self,
        task: Task,
        context: DocumentContext,
        action: ActionType,
        reason: str,
        blocking: bool
    ) -> bool:
        """Step 4: Request approval if needed."""
        subtask = task.get_subtask("approval")
        subtask.start()
        
        # Check if approval is needed
        needs_approval = self.approval_manager.needs_approval(
            action.value,
            context.importance_score
        )
        
        if not needs_approval:
            subtask.skip("Approval not required by policy")
            return True
        
        # Create approval request
        request_id = f"apr-{task.task_id}"
        
        description = f"""
**Document:** {context.filename}
**Detected Type:** {context.detected_type}
**Importance:** {context.importance_score:.0%}

**Proposed Action:** {action.value.upper()}
**Reason:** {reason}

**Content Preview:**
```
{context.content_sample[:300]}...
```
"""
        
        approval_context = {
            "filename": context.filename,
            "filepath": context.filepath,
            "detected_type": context.detected_type,
            "importance": context.importance_score,
            "keywords": context.keywords[:10],
            "proposed_action": action.value,
            "rule_applied": task.context.get("decision", {}).get("rule_id")
        }
        
        # Determine urgency based on importance
        if context.importance_score >= 0.8:
            urgency = ApprovalUrgency.HIGH
        elif context.importance_score >= 0.6:
            urgency = ApprovalUrgency.NORMAL
        else:
            urgency = ApprovalUrgency.LOW
        
        if blocking:
            # Synchronous approval
            request = self.approval_manager.request_approval(
                request_id=request_id,
                action_type=action.value,
                description=description,
                context=approval_context,
                urgency=urgency
            )
            
            task.context["approval"] = request.to_dict()
            
            if request.status == ApprovalStatus.APPROVED:
                subtask.complete({
                    "approved": True,
                    "approved_by": request.approved_by,
                    "time_taken": (
                        datetime.fromisoformat(request.resolved_at) -
                        datetime.fromisoformat(request.created_at)
                    ).total_seconds()
                })
                return True
            else:
                subtask.fail(f"Not approved: {request.status.value} - {request.rejection_reason or 'timeout'}")
                return False
        else:
            # Async - just create the request and return
            def on_resolved(request: ApprovalRequest):
                task.context["approval"] = request.to_dict()
                if request.status == ApprovalStatus.APPROVED:
                    subtask.complete({"approved": True, "approved_by": request.approved_by})
                else:
                    subtask.fail(f"Not approved: {request.status.value}")
            
            self.approval_manager.request_approval_async(
                request_id=request_id,
                action_type=action.value,
                description=description,
                context=approval_context,
                callback=on_resolved,
                urgency=urgency
            )
            
            return False  # Still pending

    def _step_execute(self, task: Task, context: DocumentContext, action: ActionType) -> str | None:
        """Step 5: Execute the decided action."""
        subtask = task.get_subtask("execute")
        subtask.start()
        
        try:
            if action == ActionType.IGNORE:
                subtask.skip("Document ignored per rules")
                return None
            
            # Delegate to task engine's execution methods
            if action == ActionType.SUMMARIZE:
                output_path = self.task_engine._execute_summarize(context)
            elif action == ActionType.CATEGORIZE:
                output_path = self.task_engine._execute_categorize(context)
            elif action == ActionType.FLAG_REVIEW:
                output_path = self.task_engine._execute_flag(context)
            elif action == ActionType.ARCHIVE:
                output_path = self.task_engine._execute_archive(context)
            else:
                subtask.fail(f"Unknown action: {action.value}")
                return None
            
            subtask.complete({"output_path": output_path, "action": action.value})
            task.context["output_path"] = output_path
            return output_path
            
        except Exception as e:
            subtask.fail(f"Execution failed: {e}")
            return None

    def _step_verify(self, task: Task, output_path: str | None, action: ActionType) -> bool:
        """Step 6: Verify completion."""
        subtask = task.get_subtask("verify")
        subtask.start()
        
        if action == ActionType.IGNORE:
            subtask.skip("No output to verify (document was ignored)")
            return True
        
        if not output_path:
            subtask.fail("No output path to verify")
            return False
        
        full_path = self.vault_path / output_path
        
        if not full_path.exists():
            subtask.fail(f"Output file not found: {output_path}")
            return False
        
        content = full_path.read_text(encoding="utf-8")
        if len(content) < 50:
            subtask.fail(f"Output file too small: {len(content)} chars")
            return False
        
        if not content.startswith("---"):
            subtask.fail("Output file missing YAML frontmatter")
            return False
        
        subtask.complete({
            "verified": True,
            "output_path": output_path,
            "file_size": len(content)
        })
        return True


# =============================================================================
# Demo
# =============================================================================

if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import shutil
    
    print("=" * 60)
    print("Approval Workflow Demo")
    print("=" * 60)

    # Setup
    vault_path = Path("demo_vault")
    watched_path = Path("watched")
    shutil.rmtree(vault_path, ignore_errors=True)
    shutil.rmtree(watched_path, ignore_errors=True)
    
    watched_path.mkdir(exist_ok=True)
    
    # Create test document
    test_doc = watched_path / "important_meeting.txt"
    test_doc.write_text("""Important Meeting Notes - Budget Review
Date: 2024-01-15
Attendees: CEO, CFO, CTO

URGENT: Budget decisions needed by EOD

Key Discussion:
1. Q1 budget allocation - APPROVED $2.5M
2. New hiring plan - 15 engineers
3. Infrastructure upgrade deadline: March 1

Action Items:
- CFO to finalize numbers
- CTO to prepare technical roadmap
- CEO decision required on expansion

Next steps require immediate attention.
""", encoding="utf-8")
    
    # Create FileEditor
    from mcp_tools import FileEditor
    file_editor = FileEditor(vault_path)
    
    # Test 1: Strict Policy (all actions need approval)
    print("\n--- Test 1: Strict Policy (All Actions Need Approval) ---\n")
    
    executor = ApprovalAwareTaskExecutor(
        file_editor=file_editor,
        vault_path=str(vault_path),
        policy=ApprovalPolicy.strict(),
        approval_timeout=10  # 10 seconds for demo
    )
    
    event_data = {
        "filename": "important_meeting.txt",
        "path": str(test_doc),
        "content_sample": test_doc.read_text(encoding="utf-8"),
        "size_bytes": test_doc.stat().st_size,
        "file_hash": "demo123"
    }
    
    task = executor.create_task(event_data)
    print(f"Created task: {task.task_id}")
    print(f"Subtasks: {[st.name for st in task.subtasks]}")
    
    # Show pending approval file location
    print("\n⏳ Approval file will be created at:")
    print(f"   {vault_path}/approval/pending/apr-{task.task_id}.md")
    print("\n   Edit frontmatter to set 'approved: true' or 'approved: false'")
    print("   (Demo will timeout in 10 seconds)\n")
    
    # Execute (will wait for approval or timeout)
    task = executor.execute_task(task, blocking=True)
    
    print("\nExecution Results:")
    print("-" * 40)
    for st in task.subtasks:
        status_icon = {"completed": "✅", "failed": "❌", "skipped": "⏭️", "pending": "⏳", "in_progress": "🔄"}.get(st.status.value, "?")
        print(f"  {status_icon} {st.name}: {st.status.value}")
        if st.result and st.status.value != "skipped":
            if isinstance(st.result, dict):
                for k, v in st.result.items():
                    print(f"      {k}: {v}")
        if st.error:
            print(f"      Error: {st.error}")
    print("-" * 40)
    print(f"Task status: {task.status.value}")
    
    # Show approval stats
    print(f"\nApproval stats: {executor.approval_manager.get_stats()}")
    
    # Test 2: Auto-approve simulation
    print("\n\n--- Test 2: Policy Relaxation Demo ---\n")
    
    # Show different policies
    policies = [
        ("Strict", ApprovalPolicy.strict()),
        ("Moderate", ApprovalPolicy.moderate()),
        ("Relaxed", ApprovalPolicy.relaxed()),
        ("Autonomous", ApprovalPolicy.autonomous())
    ]
    
    test_actions = [
        ("summarize", 0.9),
        ("summarize", 0.5),
        ("categorize", 0.7),
        ("ignore", 0.3),
        ("flag_review", 0.8)
    ]
    
    print(f"{'Action':<15} {'Importance':<12} {'Strict':<10} {'Moderate':<10} {'Relaxed':<10} {'Autonomous':<10}")
    print("-" * 70)
    
    for action, importance in test_actions:
        row = f"{action:<15} {importance:<12.0%}"
        for _name, policy in policies:
            needs = policy.requires_approval(action, importance)
            row += f" {'Yes':<10}" if needs else f" {'No':<10}"
        print(row)
    
    # Show approval log
    print("\n--- Approval Log ---")
    log_dir = vault_path / "approval" / "logs"
    if log_dir.exists():
        for log_file in log_dir.glob("*.md"):
            print(f"\n📋 {log_file.name}:")
            print(log_file.read_text(encoding="utf-8")[:1000])
    
    # Cleanup
    print("\n--- Cleanup ---")
    shutil.rmtree(vault_path, ignore_errors=True)
    shutil.rmtree(watched_path, ignore_errors=True)
    print("✓ Done")
    
    print("\n" + "=" * 60)
    print("Demo complete!")
    print("=" * 60)
