"""
Task Decomposition Engine for Document Processing.

Implements goal-oriented task breakdown with rule-based reasoning.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# =============================================================================
# Task Model
# =============================================================================

class TaskStatus(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ActionType(Enum):
    """Actions the agent can take on documents."""
    SUMMARIZE = "summarize"
    CATEGORIZE = "categorize"
    IGNORE = "ignore"
    ARCHIVE = "archive"
    FLAG_REVIEW = "flag_review"


@dataclass
class ReasoningStep:
    """A single reasoning step with condition and conclusion."""
    step_id: str
    description: str
    condition: Callable[["DocumentContext"], bool]
    conclusion: str
    metadata: dict[str, Any] = field(default_factory=dict)
    
    def evaluate(self, context: "DocumentContext") -> bool:
        """Evaluate the condition against the context."""
        try:
            return self.condition(context)
        except Exception:
            return False


@dataclass
class SubTask:
    """A subtask within a larger task."""
    task_id: str
    name: str
    description: str
    status: TaskStatus = TaskStatus.PENDING
    result: Any = None
    error: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    
    def start(self):
        self.status = TaskStatus.IN_PROGRESS
        self.started_at = utcnow().isoformat()
    
    def complete(self, result: Any = None):
        self.status = TaskStatus.COMPLETED
        self.result = result
        self.completed_at = utcnow().isoformat()
    
    def fail(self, error: str):
        self.status = TaskStatus.FAILED
        self.error = error
        self.completed_at = utcnow().isoformat()
    
    def skip(self, reason: str = ""):
        self.status = TaskStatus.SKIPPED
        self.result = reason
        self.completed_at = utcnow().isoformat()


@dataclass
class Task:
    """A decomposable task with subtasks and execution tracking."""
    task_id: str
    goal: str
    subtasks: list[SubTask] = field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING
    context: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: utcnow().isoformat())
    completed_at: str | None = None
    
    def add_subtask(self, task_id: str, name: str, description: str) -> SubTask:
        subtask = SubTask(task_id=task_id, name=name, description=description)
        self.subtasks.append(subtask)
        return subtask
    
    def get_subtask(self, task_id: str) -> SubTask | None:
        for st in self.subtasks:
            if st.task_id == task_id:
                return st
        return None
    
    def current_subtask(self) -> SubTask | None:
        """Get the next pending subtask."""
        for st in self.subtasks:
            if st.status == TaskStatus.PENDING:
                return st
        return None
    
    def progress(self) -> tuple[int, int]:
        """Return (completed, total) subtask counts."""
        completed = sum(1 for st in self.subtasks 
                       if st.status in (TaskStatus.COMPLETED, TaskStatus.SKIPPED))
        return completed, len(self.subtasks)
    
    def is_complete(self) -> bool:
        return all(st.status in (TaskStatus.COMPLETED, TaskStatus.SKIPPED, TaskStatus.FAILED) 
                   for st in self.subtasks)
    
    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "goal": self.goal,
            "status": self.status.value,
            "progress": f"{self.progress()[0]}/{self.progress()[1]}",
            "subtasks": [
                {
                    "id": st.task_id,
                    "name": st.name,
                    "status": st.status.value,
                    "result": st.result,
                    "error": st.error
                }
                for st in self.subtasks
            ],
            "context": self.context
        }


# =============================================================================
# Document Context (for reasoning)
# =============================================================================

@dataclass
class DocumentContext:
    """Context extracted from a document for reasoning."""
    # Basic metadata
    filename: str
    filepath: str
    extension: str
    size_bytes: int
    
    # Content analysis
    content_sample: str
    word_count: int
    line_count: int
    
    # Extracted features
    keywords: list[str] = field(default_factory=list)
    has_dates: bool = False
    has_numbers: bool = False
    has_code: bool = False
    has_urls: bool = False
    has_emails: bool = False
    
    # Classification hints
    detected_type: str = "unknown"  # meeting, research, code, log, etc.
    importance_score: float = 0.5  # 0-1
    
    # Processing state
    file_hash: str = ""
    
    @classmethod
    def from_event_data(cls, data: dict) -> "DocumentContext":
        """Create context from a file event's data."""
        content = data.get("content_sample", "")
        filepath = data.get("path", "")
        filename = data.get("filename", Path(filepath).name if filepath else "unknown")
        
        # Analyze content
        words = content.split()
        lines = content.split('\n')
        
        # Extract keywords (simple: words > 4 chars, not common)
        common_words = {'this', 'that', 'with', 'from', 'have', 'been', 'were', 'their', 'which', 'would', 'could', 'should', 'about', 'there', 'these', 'other'}
        keywords = [w.lower().strip('.,!?:;()[]{}') for w in words 
                   if len(w) > 4 and w.lower() not in common_words]
        keywords = list(dict.fromkeys(keywords))[:20]  # Unique, max 20
        
        # Detect patterns
        has_dates = bool(re.search(r'\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|January|February|March|April|May|June|July|August|September|October|November|December', content, re.I))
        has_numbers = bool(re.search(r'\$[\d,]+|\d+%|\d{3,}', content))
        has_code = bool(re.search(r'def |class |function |import |const |var |let |=>|{|}|;$', content, re.M))
        has_urls = bool(re.search(r'https?://|www\.', content, re.I))
        has_emails = bool(re.search(r'[\w.-]+@[\w.-]+\.\w+', content))
        
        # Detect document type
        detected_type = cls._detect_type(filename, content, keywords)
        
        # Calculate importance (simple heuristic)
        importance = cls._calculate_importance(content, keywords, detected_type)
        
        return cls(
            filename=filename,
            filepath=filepath,
            extension=Path(filename).suffix.lower(),
            size_bytes=data.get("size_bytes", len(content)),
            content_sample=content,
            word_count=len(words),
            line_count=len(lines),
            keywords=keywords,
            has_dates=has_dates,
            has_numbers=has_numbers,
            has_code=has_code,
            has_urls=has_urls,
            has_emails=has_emails,
            detected_type=detected_type,
            importance_score=importance,
            file_hash=data.get("file_hash", "")
        )
    
    @staticmethod
    def _detect_type(filename: str, content: str, keywords: list[str]) -> str:
        """Detect document type from content patterns."""
        filename_lower = filename.lower()
        content_lower = content.lower()
        
        # Check filename patterns
        if any(x in filename_lower for x in ['meeting', 'minutes', 'notes']):
            return "meeting"
        if any(x in filename_lower for x in ['research', 'study', 'analysis']):
            return "research"
        if any(x in filename_lower for x in ['log', 'debug', 'error']):
            return "log"
        if any(x in filename_lower for x in ['readme', 'doc', 'guide']):
            return "documentation"
        if any(x in filename_lower for x in ['config', 'settings', '.conf']):
            return "config"
        
        # Check content patterns
        if 'meeting' in content_lower and ('attendees' in content_lower or 'agenda' in content_lower):
            return "meeting"
        if 'abstract' in content_lower or 'conclusion' in content_lower:
            return "research"
        if re.search(r'\[ERROR\]|\[WARN\]|\[INFO\]|\[DEBUG\]', content):
            return "log"
        if 'action items' in content_lower or 'todo' in content_lower:
            return "task_list"
        
        return "general"
    
    @staticmethod
    def _calculate_importance(content: str, keywords: list[str], doc_type: str) -> float:
        """Calculate importance score (0-1)."""
        score = 0.5  # Base score
        
        # Boost for certain document types
        type_boosts = {
            "meeting": 0.2,
            "research": 0.15,
            "task_list": 0.2,
            "documentation": 0.1,
            "log": -0.1,
            "config": -0.1
        }
        score += type_boosts.get(doc_type, 0)
        
        # Boost for important keywords
        important_keywords = ['urgent', 'important', 'deadline', 'critical', 'asap', 'priority', 'decision', 'approved', 'action']
        if any(kw in content.lower() for kw in important_keywords):
            score += 0.2
        
        # Boost for reasonable length (not too short, not too long)
        word_count = len(content.split())
        if 50 < word_count < 2000:
            score += 0.1
        elif word_count < 20:
            score -= 0.2
        
        return max(0.0, min(1.0, score))


# =============================================================================
# Rule-Based Reasoning Engine
# =============================================================================

class ReasoningEngine:
    """
    Rule-based reasoning engine for document processing decisions.
    
    Uses if-then rules to determine actions based on document context.
    """

    def __init__(self):
        self.rules: list[tuple[str, Callable[[DocumentContext], bool], ActionType, str]] = []
        self._setup_default_rules()
    
    def _setup_default_rules(self):
        """Setup default processing rules."""
        
        # Rule 1: Ignore very small files (likely empty or trivial)
        self.add_rule(
            "ignore_tiny_files",
            lambda ctx: ctx.word_count < 10,
            ActionType.IGNORE,
            "File has fewer than 10 words"
        )
        
        # Rule 2: Ignore config/system files
        self.add_rule(
            "ignore_config_files",
            lambda ctx: ctx.detected_type == "config" or ctx.extension in ['.conf', '.ini', '.env'],
            ActionType.IGNORE,
            "Config/system file detected"
        )
        
        # Rule 3: Flag log files for review (don't auto-summarize)
        self.add_rule(
            "flag_log_files",
            lambda ctx: ctx.detected_type == "log",
            ActionType.FLAG_REVIEW,
            "Log file detected - needs manual review"
        )
        
        # Rule 4: Categorize code-heavy files
        self.add_rule(
            "categorize_code",
            lambda ctx: ctx.has_code and ctx.detected_type not in ["meeting", "research"],
            ActionType.CATEGORIZE,
            "Code content detected"
        )
        
        # Rule 5: Summarize meeting notes (high priority)
        self.add_rule(
            "summarize_meetings",
            lambda ctx: ctx.detected_type == "meeting",
            ActionType.SUMMARIZE,
            "Meeting notes should be summarized"
        )
        
        # Rule 6: Summarize research documents
        self.add_rule(
            "summarize_research",
            lambda ctx: ctx.detected_type == "research",
            ActionType.SUMMARIZE,
            "Research document should be summarized"
        )
        
        # Rule 7: Summarize task lists
        self.add_rule(
            "summarize_tasks",
            lambda ctx: ctx.detected_type == "task_list",
            ActionType.SUMMARIZE,
            "Task list should be summarized"
        )
        
        # Rule 8: Summarize important documents
        self.add_rule(
            "summarize_important",
            lambda ctx: ctx.importance_score >= 0.7,
            ActionType.SUMMARIZE,
            "High importance document"
        )
        
        # Rule 9: Categorize documents with URLs/links (reference material)
        self.add_rule(
            "categorize_references",
            lambda ctx: ctx.has_urls and ctx.word_count > 50,
            ActionType.CATEGORIZE,
            "Contains URLs - likely reference material"
        )
        
        # Rule 10: Default - summarize medium+ sized general documents
        self.add_rule(
            "default_summarize",
            lambda ctx: ctx.word_count >= 50 and ctx.detected_type == "general",
            ActionType.SUMMARIZE,
            "General document with sufficient content"
        )
        
        # Rule 11: Fallback - categorize anything else
        self.add_rule(
            "fallback_categorize",
            lambda ctx: True,  # Always matches
            ActionType.CATEGORIZE,
            "Default: categorize for later review"
        )
    
    def add_rule(
        self,
        rule_id: str,
        condition: Callable[[DocumentContext], bool],
        action: ActionType,
        reason: str
    ):
        """Add a rule to the engine. Rules are evaluated in order."""
        self.rules.append((rule_id, condition, action, reason))
    
    def clear_rules(self):
        """Clear all rules."""
        self.rules.clear()
    
    def decide(self, context: DocumentContext) -> tuple[ActionType, str, str]:
        """
        Decide what action to take based on context.
        
        Returns:
            Tuple of (action, rule_id, reason)
        """
        for rule_id, condition, action, reason in self.rules:
            try:
                if condition(context):
                    return action, rule_id, reason
            except Exception:
                continue  # Skip broken rules
        
        # Should never reach here if fallback rule exists
        return ActionType.IGNORE, "no_match", "No matching rule"
    
    def explain(self, context: DocumentContext) -> list[dict]:
        """
        Explain which rules match and their results.
        
        Returns list of all rule evaluations for transparency.
        """
        evaluations = []
        for rule_id, condition, action, reason in self.rules:
            try:
                matches = condition(context)
            except Exception as e:
                matches = False
                reason = f"Error: {e}"
            
            evaluations.append({
                "rule_id": rule_id,
                "matches": matches,
                "action": action.value,
                "reason": reason
            })
        
        return evaluations


# =============================================================================
# Task Decomposition Engine
# =============================================================================

class DocumentProcessingTask:
    """
    Decomposes the goal "Process new documents in watched folder" into subtasks.
    
    Subtasks:
    1. Detect document (from watcher event)
    2. Extract key information
    3. Decide action (summarize, categorize, ignore)
    4. Execute via FileEditor
    5. Verify completion
    """

    def __init__(self, file_editor, vault_path: str = "agent_vault"):
        self.file_editor = file_editor
        self.vault_path = Path(vault_path)
        self.reasoning_engine = ReasoningEngine()
        
        # Output directories
        self.summaries_dir = "summaries"
        self.categories_dir = "categories"
        self.flagged_dir = "flagged"
    
    def create_task(self, event_data: dict) -> Task:
        """Create a new document processing task from event data."""
        task_id = f"doc-{event_data.get('file_hash', 'unknown')[:8]}-{utcnow().strftime('%H%M%S')}"
        
        task = Task(
            task_id=task_id,
            goal="Process new document in watched folder",
            context={"event_data": event_data}
        )
        
        # Define subtasks
        task.add_subtask("detect", "Detect Document", "Validate and acknowledge the new document")
        task.add_subtask("extract", "Extract Information", "Analyze document and extract key features")
        task.add_subtask("decide", "Decide Action", "Apply rules to determine processing action")
        task.add_subtask("execute", "Execute Action", "Perform the decided action via FileEditor")
        task.add_subtask("verify", "Verify Completion", "Check that output file was created correctly")
        
        return task
    
    def execute_task(self, task: Task) -> Task:
        """Execute all subtasks in sequence."""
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
        
        # Step 4: Execute Action
        output_path = self._step_execute(task, context, action)
        
        # Step 5: Verify Completion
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
        
        # Check if file still exists (it might have been deleted)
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
        """Step 2: Extract key information from document."""
        subtask = task.get_subtask("extract")
        subtask.start()
        
        event_data = task.context.get("event_data", {})
        
        try:
            context = DocumentContext.from_event_data(event_data)
            
            # Store context in task
            task.context["document_context"] = {
                "filename": context.filename,
                "type": context.detected_type,
                "importance": context.importance_score,
                "word_count": context.word_count,
                "keywords": context.keywords[:5],
                "features": {
                    "has_dates": context.has_dates,
                    "has_code": context.has_code,
                    "has_urls": context.has_urls
                }
            }
            
            subtask.complete({
                "detected_type": context.detected_type,
                "importance_score": round(context.importance_score, 2),
                "word_count": context.word_count,
                "keywords_found": len(context.keywords)
            })
            return context
            
        except Exception as e:
            subtask.fail(f"Failed to extract information: {e}")
            return None
    
    def _step_decide(self, task: Task, context: DocumentContext) -> tuple[ActionType, str, str]:
        """Step 3: Decide what action to take."""
        subtask = task.get_subtask("decide")
        subtask.start()
        
        # Get decision from reasoning engine
        action, rule_id, reason = self.reasoning_engine.decide(context)
        
        # Get full explanation for transparency
        explanation = self.reasoning_engine.explain(context)
        matching_rules = [e for e in explanation if e["matches"]]
        
        task.context["decision"] = {
            "action": action.value,
            "rule_id": rule_id,
            "reason": reason,
            "rules_evaluated": len(explanation),
            "rules_matched": len(matching_rules)
        }
        
        subtask.complete({
            "action": action.value,
            "rule_id": rule_id,
            "reason": reason,
            "confidence": "high" if len(matching_rules) <= 2 else "medium"
        })
        
        return action, rule_id, reason
    
    def _step_execute(self, task: Task, context: DocumentContext, action: ActionType) -> str | None:
        """Step 4: Execute the decided action."""
        subtask = task.get_subtask("execute")
        subtask.start()
        
        output_path = None
        
        try:
            if action == ActionType.IGNORE:
                subtask.skip("Document ignored per rules")
                return None
            
            elif action == ActionType.SUMMARIZE:
                output_path = self._execute_summarize(context)
                subtask.complete({"output_path": output_path, "action": "summarized"})
            
            elif action == ActionType.CATEGORIZE:
                output_path = self._execute_categorize(context)
                subtask.complete({"output_path": output_path, "action": "categorized"})
            
            elif action == ActionType.FLAG_REVIEW:
                output_path = self._execute_flag(context)
                subtask.complete({"output_path": output_path, "action": "flagged"})
            
            elif action == ActionType.ARCHIVE:
                output_path = self._execute_archive(context)
                subtask.complete({"output_path": output_path, "action": "archived"})
            
            task.context["output_path"] = output_path
            return output_path
            
        except Exception as e:
            subtask.fail(f"Execution failed: {e}")
            return None
    
    def _step_verify(self, task: Task, output_path: str | None, action: ActionType) -> bool:
        """Step 5: Verify the output file was created correctly."""
        subtask = task.get_subtask("verify")
        subtask.start()
        
        # If action was ignore, nothing to verify
        if action == ActionType.IGNORE:
            subtask.skip("No output to verify (document was ignored)")
            return True
        
        if not output_path:
            subtask.fail("No output path to verify")
            return False
        
        full_path = self.vault_path / output_path
        
        # Check file exists
        if not full_path.exists():
            subtask.fail(f"Output file not found: {output_path}")
            return False
        
        # Check file has content
        content = full_path.read_text(encoding="utf-8")
        if len(content) < 50:
            subtask.fail(f"Output file too small: {len(content)} chars")
            return False
        
        # Check frontmatter exists
        if not content.startswith("---"):
            subtask.fail("Output file missing YAML frontmatter")
            return False
        
        subtask.complete({
            "verified": True,
            "output_path": output_path,
            "file_size": len(content),
            "verified_at": utcnow().isoformat()
        })
        return True
    
    # Execution helpers
    
    def _execute_summarize(self, context: DocumentContext) -> str:
        """Create a summary note."""
        safe_name = self._safe_filename(context.filename)
        output_path = f"{self.summaries_dir}/{safe_name}.md"
        full_path = self.vault_path / output_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        
        content = self._generate_summary(context)
        full_path.write_text(content, encoding="utf-8")
        
        return output_path
    
    def _execute_categorize(self, context: DocumentContext) -> str:
        """Create a categorized reference note."""
        category = context.detected_type if context.detected_type != "general" else "uncategorized"
        safe_name = self._safe_filename(context.filename)
        output_path = f"{self.categories_dir}/{category}/{safe_name}.md"
        full_path = self.vault_path / output_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        
        content = self._generate_category_note(context, category)
        full_path.write_text(content, encoding="utf-8")
        
        return output_path
    
    def _execute_flag(self, context: DocumentContext) -> str:
        """Create a flagged-for-review note."""
        safe_name = self._safe_filename(context.filename)
        output_path = f"{self.flagged_dir}/{safe_name}.md"
        full_path = self.vault_path / output_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        
        content = self._generate_flag_note(context)
        full_path.write_text(content, encoding="utf-8")
        
        return output_path
    
    def _execute_archive(self, context: DocumentContext) -> str:
        """Create an archive reference."""
        safe_name = self._safe_filename(context.filename)
        output_path = f"archive/{utcnow().strftime('%Y-%m')}/{safe_name}.md"
        full_path = self.vault_path / output_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        
        content = self._generate_archive_note(context)
        full_path.write_text(content, encoding="utf-8")
        
        return output_path
    
    # Content generators
    
    def _generate_summary(self, ctx: DocumentContext) -> str:
        """Generate a full summary note."""
        import yaml
        
        frontmatter = {
            "title": f"Summary: {ctx.filename}",
            "created": utcnow().isoformat(),
            "updated": utcnow().isoformat(),
            "tags": ["summary", ctx.detected_type, "auto-generated"],
            "source_file": ctx.filepath,
            "source_hash": ctx.file_hash,
            "importance": round(ctx.importance_score, 2)
        }
        
        yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
        
        # Build summary content
        content = f"""---
{yaml_str}---

# 📄 Summary: {ctx.filename}

## Overview

| Property | Value |
|----------|-------|
| **Type** | {ctx.detected_type.title()} |
| **Importance** | {'⭐' * int(ctx.importance_score * 5)} ({ctx.importance_score:.0%}) |
| **Words** | {ctx.word_count:,} |
| **Source** | `{ctx.filepath}` |

## Key Points

"""
        # Extract "key points" from content (sentences with important keywords)
        sentences = re.split(r'[.!?]\s+', ctx.content_sample)
        key_sentences = []
        for sent in sentences:
            if any(kw in sent.lower() for kw in ['important', 'key', 'must', 'should', 'deadline', 'action', 'decision', 'conclusion']):
                key_sentences.append(sent.strip())
        
        if key_sentences:
            for sent in key_sentences[:5]:
                content += f"- {sent}\n"
        else:
            content += "_No key points automatically extracted._\n"
        
        content += f"""
## Keywords

{', '.join(f'`{kw}`' for kw in ctx.keywords[:10]) or '_None extracted_'}

## Content Preview

```
{ctx.content_sample[:800]}{'...' if len(ctx.content_sample) > 800 else ''}
```

## Notes

_Add your analysis and notes here._

"""
        return content
    
    def _generate_category_note(self, ctx: DocumentContext, category: str) -> str:
        """Generate a categorized reference note."""
        import yaml
        
        frontmatter = {
            "title": ctx.filename,
            "created": utcnow().isoformat(),
            "tags": ["reference", category, "auto-categorized"],
            "source_file": ctx.filepath,
            "category": category
        }
        
        yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
        
        return f"""---
{yaml_str}---

# 🏷️ {ctx.filename}

**Category:** {category.title()}  
**Source:** `{ctx.filepath}`

## Quick Reference

- **Words:** {ctx.word_count}
- **Keywords:** {', '.join(ctx.keywords[:5]) or 'None'}
- **Contains Code:** {'Yes' if ctx.has_code else 'No'}
- **Contains URLs:** {'Yes' if ctx.has_urls else 'No'}

## Preview

```
{ctx.content_sample[:500]}{'...' if len(ctx.content_sample) > 500 else ''}
```

"""
    
    def _generate_flag_note(self, ctx: DocumentContext) -> str:
        """Generate a flagged-for-review note."""
        import yaml
        
        frontmatter = {
            "title": f"⚠️ Review: {ctx.filename}",
            "created": utcnow().isoformat(),
            "tags": ["flagged", "needs-review", ctx.detected_type],
            "source_file": ctx.filepath,
            "status": "pending_review"
        }
        
        yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
        
        return f"""---
{yaml_str}---

# ⚠️ Flagged for Review: {ctx.filename}

This document was automatically flagged for manual review.

## Reason

This appears to be a **{ctx.detected_type}** file that requires human judgment before processing.

## Document Info

- **Source:** `{ctx.filepath}`
- **Size:** {ctx.size_bytes:,} bytes
- **Type Detected:** {ctx.detected_type}

## Preview

```
{ctx.content_sample[:600]}{'...' if len(ctx.content_sample) > 600 else ''}
```

## Review Actions

- [ ] Review content manually
- [ ] Decide on appropriate action
- [ ] Update status when complete

"""
    
    def _generate_archive_note(self, ctx: DocumentContext) -> str:
        """Generate a minimal archive reference."""
        import yaml
        
        frontmatter = {
            "title": ctx.filename,
            "archived": utcnow().isoformat(),
            "tags": ["archive"],
            "source_file": ctx.filepath
        }
        
        yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
        
        return f"""---
{yaml_str}---

# 📦 Archived: {ctx.filename}

**Source:** `{ctx.filepath}`  
**Archived:** {utcnow().strftime('%Y-%m-%d %H:%M')}

## Preview

```
{ctx.content_sample[:300]}...
```

"""
    
    def _safe_filename(self, name: str) -> str:
        """Convert to safe filename."""
        safe = re.sub(r'[<>:"/\\|?*]', '_', name)
        safe = re.sub(r'\s+', '_', safe)
        safe = safe.strip('._')
        if '.' in safe:
            safe = safe.rsplit('.', 1)[0]
        return safe[:80]


# =============================================================================
# Integration with Agent
# =============================================================================

from autonomous_agent import Event, EventProcessor, StateManager


class TaskDecompositionProcessor(EventProcessor):
    """
    Event processor that uses task decomposition for document processing.
    """

    def __init__(self, file_editor, vault_path: str = "agent_vault", task_engine=None):
        # task_engine can be any object with create_task() and execute_task(),
        # e.g. approval_workflow.ApprovalAwareTaskExecutor to add a human
        # approval gate before actions run.
        self.task_engine = task_engine or DocumentProcessingTask(file_editor, vault_path)
        self.processed_tasks: list[Task] = []

    def can_process(self, event: Event) -> bool:
        return event.type.lower() in ("new_document", "document_modified")

    def process(self, event: Event, state: StateManager) -> dict[str, Any]:
        # Create and execute task
        task = self.task_engine.create_task(event.data)
        task = self.task_engine.execute_task(task)
        
        # Store task in history
        self.processed_tasks.append(task)
        if len(self.processed_tasks) > 100:
            self.processed_tasks = self.processed_tasks[-50:]
        
        # Store in agent state
        state.remember(
            f"task_{task.task_id}",
            task.to_dict(),
            category="completed_tasks"
        )
        
        # Return summary
        completed, total = task.progress()
        return {
            "action": "task_completed" if task.status == TaskStatus.COMPLETED else "task_failed",
            "task_id": task.task_id,
            "goal": task.goal,
            "progress": f"{completed}/{total}",
            "decision": task.context.get("decision", {}),
            "output_path": task.context.get("output_path"),
            "subtasks": [
                {"name": st.name, "status": st.status.value}
                for st in task.subtasks
            ]
        }


# =============================================================================
# Demo
# =============================================================================

if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("=" * 60)
    print("Task Decomposition Demo")
    print("=" * 60)

    # Test document contexts
    test_docs = [
        {
            "filename": "meeting_notes_q1.txt",
            "path": "watched/meeting_notes_q1.txt",
            "content_sample": """Meeting Notes - Q1 Planning
Date: 2024-01-15
Attendees: Alice, Bob, Charlie, Diana

Agenda:
1. Review Q4 results
2. Set Q1 objectives
3. Budget allocation

Key Decisions:
- Approved budget increase of 15%
- New product launch deadline: March 15
- Action item: Bob to prepare marketing plan

Next meeting: January 22nd
""",
            "size_bytes": 350,
            "file_hash": "abc123"
        },
        {
            "filename": "debug.log",
            "path": "watched/debug.log",
            "content_sample": """[2024-01-15 10:23:45] [INFO] Application started
[2024-01-15 10:23:46] [DEBUG] Loading configuration
[2024-01-15 10:23:47] [ERROR] Failed to connect to database
[2024-01-15 10:23:48] [WARN] Retrying connection...
""",
            "size_bytes": 200,
            "file_hash": "def456"
        },
        {
            "filename": "research_ml_trends.txt",
            "path": "watched/research_ml_trends.txt",
            "content_sample": """Research Summary: Machine Learning Trends 2024

Abstract:
This document summarizes key trends in machine learning for the coming year.

Key Findings:
1. Large Language Models continue to dominate
2. Edge computing adoption increasing
3. Focus on responsible AI practices

Conclusion:
Organizations should invest in practical ML applications while maintaining
ethical standards. The important thing is to balance innovation with responsibility.
""",
            "size_bytes": 450,
            "file_hash": "ghi789"
        },
        {
            "filename": "tiny.txt",
            "path": "watched/tiny.txt",
            "content_sample": "Hello world",
            "size_bytes": 11,
            "file_hash": "jkl012"
        },
        {
            "filename": "links_collection.txt",
            "path": "watched/links_collection.txt",
            "content_sample": """Useful Resources

Machine Learning:
- https://pytorch.org - PyTorch documentation
- https://tensorflow.org - TensorFlow docs
- https://scikit-learn.org - Scikit-learn

Data Science:
- https://pandas.pydata.org
- https://numpy.org

Contact: research@example.com
""",
            "size_bytes": 280,
            "file_hash": "mno345"
        }
    ]

    # Test the reasoning engine directly
    print("\n--- Reasoning Engine Tests ---\n")
    
    engine = ReasoningEngine()
    
    for doc in test_docs:
        ctx = DocumentContext.from_event_data(doc)
        action, rule_id, reason = engine.decide(ctx)
        
        print(f"📄 {doc['filename']}")
        print(f"   Type: {ctx.detected_type}, Importance: {ctx.importance_score:.0%}")
        print(f"   → Action: {action.value.upper()}")
        print(f"   → Rule: {rule_id}")
        print(f"   → Reason: {reason}")
        print()

    # Test full task decomposition
    print("\n--- Full Task Decomposition Test ---\n")
    
    from mcp_tools import FileEditor
    import shutil
    
    # Setup
    vault_path = Path("demo_vault")
    shutil.rmtree(vault_path, ignore_errors=True)
    
    file_editor = FileEditor(vault_path)
    task_engine = DocumentProcessingTask(file_editor, str(vault_path))
    
    # Process a meeting document
    meeting_doc = test_docs[0]
    
    # Create watched directory and file for verification step
    Path("watched").mkdir(exist_ok=True)
    Path(meeting_doc["path"]).write_text(meeting_doc["content_sample"], encoding="utf-8")
    
    task = task_engine.create_task(meeting_doc)
    print(f"Created task: {task.task_id}")
    print(f"Goal: {task.goal}")
    print(f"Subtasks: {[st.name for st in task.subtasks]}")
    print()
    
    # Execute
    task = task_engine.execute_task(task)
    
    print("Execution Results:")
    print("-" * 40)
    for st in task.subtasks:
        status_icon = {"completed": "✅", "failed": "❌", "skipped": "⏭️", "pending": "⏳"}.get(st.status.value, "?")
        print(f"  {status_icon} {st.name}: {st.status.value}")
        if st.result:
            print(f"      Result: {st.result}")
        if st.error:
            print(f"      Error: {st.error}")
    print("-" * 40)
    print(f"Overall status: {task.status.value}")
    print(f"Decision: {task.context.get('decision', {})}")
    print(f"Output: {task.context.get('output_path')}")
    
    # Show generated file
    output_path = task.context.get('output_path')
    if output_path:
        full_path = vault_path / output_path
        if full_path.exists():
            print(f"\n--- Generated Output ({output_path}) ---")
            print(full_path.read_text(encoding="utf-8")[:1000])
            if len(full_path.read_text(encoding="utf-8")) > 1000:
                print("...")
    
    # Cleanup
    shutil.rmtree(vault_path, ignore_errors=True)
    shutil.rmtree("watched", ignore_errors=True)
    
    print("\n" + "=" * 60)
    print("Demo complete!")
    print("=" * 60)
