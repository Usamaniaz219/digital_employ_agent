"""
Obsidian Vault Memory System for Autonomous Agents.

Provides structured memory storage with markdown files, YAML frontmatter,
keyword search, and context retrieval.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterator
import yaml


def utcnow() -> datetime:
    """Return current UTC time as timezone-aware datetime."""
    return datetime.now(timezone.utc)


class MemoryType(Enum):
    """Categories of long-term memory."""
    FACT = "fact"
    PREFERENCE = "preference"
    RULE = "rule"
    ENTITY = "entity"
    RELATIONSHIP = "relationship"


class TaskStatus(Enum):
    """Task lifecycle states."""
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class Frontmatter:
    """YAML frontmatter for Obsidian notes."""
    title: str
    created: str = field(default_factory=lambda: utcnow().isoformat())
    updated: str = field(default_factory=lambda: utcnow().isoformat())
    tags: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_yaml(self) -> str:
        """Convert to YAML frontmatter string."""
        data = {
            "title": self.title,
            "created": self.created,
            "updated": self.updated,
            "tags": self.tags,
            "aliases": self.aliases,
            **self.extra
        }
        # Remove empty lists/dicts
        data = {k: v for k, v in data.items() if v or isinstance(v, (bool, int, float))}
        return yaml.dump(data, default_flow_style=False, sort_keys=False, allow_unicode=True)

    @classmethod
    def from_yaml(cls, yaml_str: str) -> "Frontmatter":
        """Parse YAML frontmatter string."""
        data = yaml.safe_load(yaml_str) or {}
        return cls(
            title=data.get("title", "Untitled"),
            created=data.get("created", utcnow().isoformat()),
            updated=data.get("updated", utcnow().isoformat()),
            tags=data.get("tags", []),
            aliases=data.get("aliases", []),
            extra={k: v for k, v in data.items() 
                   if k not in ("title", "created", "updated", "tags", "aliases")}
        )


@dataclass
class MarkdownNote:
    """Structured markdown note with frontmatter."""
    frontmatter: Frontmatter
    content: str
    path: Path | None = None

    def to_markdown(self) -> str:
        """Convert to full markdown string with frontmatter."""
        return f"---\n{self.frontmatter.to_yaml()}---\n\n{self.content}"

    @classmethod
    def from_markdown(cls, markdown: str, path: Path | None = None) -> "MarkdownNote":
        """Parse markdown string with frontmatter."""
        pattern = r'^---\s*\n(.*?)\n---\s*\n(.*)$'
        match = re.match(pattern, markdown, re.DOTALL)
        if match:
            frontmatter = Frontmatter.from_yaml(match.group(1))
            content = match.group(2).strip()
        else:
            frontmatter = Frontmatter(title="Untitled")
            content = markdown.strip()
        return cls(frontmatter=frontmatter, content=content, path=path)

    @classmethod
    def from_file(cls, path: Path) -> "MarkdownNote":
        """Load note from file."""
        return cls.from_markdown(path.read_text(encoding="utf-8"), path)


@dataclass
class SearchResult:
    """Search result with relevance scoring."""
    note: MarkdownNote
    score: float
    matches: list[str]

    def __repr__(self) -> str:
        return f"SearchResult(title='{self.note.frontmatter.title}', score={self.score:.2f})"


class ObsidianVault:
    """
    Obsidian vault manager for agent memory.
    
    Structure:
    - memory/long_term/  - Facts, preferences, learned rules
    - memory/short_term/ - Current task context
    - tasks/             - Goal definitions and status
    - logs/              - Execution logs with rotation
    """

    STRUCTURE = {
        "memory/long_term/facts": "Permanent factual knowledge",
        "memory/long_term/preferences": "User and system preferences",
        "memory/long_term/rules": "Learned behavioral rules",
        "memory/long_term/entities": "Known entities and concepts",
        "memory/short_term": "Current session context",
        "tasks/active": "Currently active tasks",
        "tasks/completed": "Completed task history",
        "tasks/templates": "Task templates",
        "logs/daily": "Daily execution logs",
        "logs/errors": "Error logs",
    }

    def __init__(self, vault_path: str | Path, max_log_files: int = 30):
        self.vault_path = Path(vault_path)
        self.max_log_files = max_log_files
        self._init_vault()

    def _init_vault(self):
        """Initialize vault directory structure."""
        for subdir, description in self.STRUCTURE.items():
            dir_path = self.vault_path / subdir
            dir_path.mkdir(parents=True, exist_ok=True)
            
            # Create README for each directory
            readme = dir_path / "_README.md"
            if not readme.exists():
                note = MarkdownNote(
                    frontmatter=Frontmatter(
                        title=f"About {subdir.split('/')[-1].title()}",
                        tags=["meta", "readme"]
                    ),
                    content=f"# {subdir}\n\n{description}\n\n"
                           f"This directory is auto-managed by the agent memory system."
                )
                readme.write_text(note.to_markdown(), encoding="utf-8")

        # Create vault config
        obsidian_dir = self.vault_path / ".obsidian"
        obsidian_dir.mkdir(exist_ok=True)
        
        # Basic Obsidian settings
        app_json = obsidian_dir / "app.json"
        if not app_json.exists():
            app_json.write_text('{"alwaysUpdateLinks": true}', encoding="utf-8")

    # =========================================================================
    # Core Write Operations
    # =========================================================================

    def write_note(
        self,
        path: str | Path,
        title: str,
        content: str,
        tags: list[str] | None = None,
        extra_frontmatter: dict[str, Any] | None = None,
        update_if_exists: bool = True
    ) -> Path:
        """
        Write a structured markdown note with YAML frontmatter.
        
        Args:
            path: Relative path within vault (e.g., "memory/long_term/facts/python.md")
            title: Note title
            content: Markdown content
            tags: List of tags
            extra_frontmatter: Additional frontmatter fields
            update_if_exists: If True, update existing note; if False, raise error
            
        Returns:
            Absolute path to the created/updated note
        """
        full_path = self.vault_path / path
        full_path.parent.mkdir(parents=True, exist_ok=True)

        if full_path.exists() and not update_if_exists:
            raise FileExistsError(f"Note already exists: {full_path}")

        # Load existing frontmatter if updating
        if full_path.exists() and update_if_exists:
            existing = MarkdownNote.from_file(full_path)
            frontmatter = Frontmatter(
                title=title,
                created=existing.frontmatter.created,
                updated=utcnow().isoformat(),
                tags=tags or existing.frontmatter.tags,
                extra=extra_frontmatter or existing.frontmatter.extra
            )
        else:
            frontmatter = Frontmatter(
                title=title,
                tags=tags or [],
                extra=extra_frontmatter or {}
            )

        note = MarkdownNote(frontmatter=frontmatter, content=content, path=full_path)
        full_path.write_text(note.to_markdown(), encoding="utf-8")
        return full_path

    def append_to_note(self, path: str | Path, content: str, section: str | None = None) -> Path:
        """
        Append content to an existing note.
        
        Args:
            path: Relative path within vault
            content: Content to append
            section: If provided, append under this heading (creates if not exists)
        """
        full_path = self.vault_path / path
        if not full_path.exists():
            raise FileNotFoundError(f"Note not found: {full_path}")

        note = MarkdownNote.from_file(full_path)
        
        if section:
            # Find or create section
            section_pattern = rf'^(#{1,6})\s+{re.escape(section)}\s*$'
            match = re.search(section_pattern, note.content, re.MULTILINE)
            if match:
                # Insert after section heading
                insert_pos = match.end()
                note.content = note.content[:insert_pos] + f"\n\n{content}" + note.content[insert_pos:]
            else:
                # Create new section at end
                note.content += f"\n\n## {section}\n\n{content}"
        else:
            note.content += f"\n\n{content}"

        note.frontmatter.updated = utcnow().isoformat()
        full_path.write_text(note.to_markdown(), encoding="utf-8")
        return full_path

    # =========================================================================
    # Memory Operations
    # =========================================================================

    def store_long_term(
        self,
        memory_type: MemoryType,
        key: str,
        content: str,
        tags: list[str] | None = None,
        confidence: float = 1.0,
        source: str | None = None
    ) -> Path:
        """
        Store information in long-term memory.
        
        Args:
            memory_type: Type of memory (fact, preference, rule, etc.)
            key: Unique identifier (becomes filename)
            content: The memory content
            tags: Additional tags
            confidence: Confidence score (0-1)
            source: Where this information came from
        """
        type_dirs = {
            MemoryType.FACT: "memory/long_term/facts",
            MemoryType.PREFERENCE: "memory/long_term/preferences",
            MemoryType.RULE: "memory/long_term/rules",
            MemoryType.ENTITY: "memory/long_term/entities",
            MemoryType.RELATIONSHIP: "memory/long_term/entities",
        }
        
        filename = self._sanitize_filename(key) + ".md"
        path = f"{type_dirs[memory_type]}/{filename}"
        
        all_tags = [memory_type.value] + (tags or [])
        extra = {"confidence": confidence, "memory_type": memory_type.value}
        if source:
            extra["source"] = source

        return self.write_note(
            path=path,
            title=key,
            content=content,
            tags=all_tags,
            extra_frontmatter=extra
        )

    def store_short_term(
        self,
        key: str,
        content: str,
        context_type: str = "general",
        ttl_hours: int | None = 24
    ) -> Path:
        """
        Store information in short-term memory.
        
        Args:
            key: Context key
            content: Context content
            context_type: Type of context (task, conversation, observation)
            ttl_hours: Hours until this context expires (None = no expiry)
        """
        from datetime import timedelta
        
        filename = self._sanitize_filename(key) + ".md"
        path = f"memory/short_term/{filename}"
        
        extra = {"context_type": context_type}
        if ttl_hours:
            expiry = utcnow() + timedelta(hours=ttl_hours)
            extra["expires"] = expiry.isoformat()

        return self.write_note(
            path=path,
            title=key,
            content=content,
            tags=["short_term", context_type],
            extra_frontmatter=extra
        )

    def clear_expired_short_term(self) -> list[Path]:
        """Remove expired short-term memories. Returns list of removed files."""
        removed = []
        short_term_dir = self.vault_path / "memory/short_term"
        now = utcnow()

        for file in short_term_dir.glob("*.md"):
            if file.name.startswith("_"):
                continue
            try:
                note = MarkdownNote.from_file(file)
                expires = note.frontmatter.extra.get("expires")
                if expires:
                    expiry_time = datetime.fromisoformat(expires)
                    if now > expiry_time:
                        file.unlink()
                        removed.append(file)
            except Exception:
                continue
        return removed

    # =========================================================================
    # Task Operations
    # =========================================================================

    def create_task(
        self,
        task_id: str,
        title: str,
        description: str,
        goals: list[str],
        priority: int = 0,
        parent_task: str | None = None,
        metadata: dict[str, Any] | None = None
    ) -> Path:
        """
        Create a new task definition.
        
        Args:
            task_id: Unique task identifier
            title: Task title
            description: Task description
            goals: List of specific goals/acceptance criteria
            priority: Priority level (higher = more important)
            parent_task: Parent task ID if this is a subtask
            metadata: Additional task metadata
        """
        content = f"# {title}\n\n"
        content += f"{description}\n\n"
        content += "## Goals\n\n"
        for goal in goals:
            content += f"- [ ] {goal}\n"
        
        content += "\n## Progress Log\n\n"
        content += f"- **Created**: {utcnow().strftime('%Y-%m-%d %H:%M')} - Task initialized\n"

        extra = {
            "task_id": task_id,
            "status": TaskStatus.PLANNED.value,
            "priority": priority,
            "goals_total": len(goals),
            "goals_completed": 0,
        }
        if parent_task:
            extra["parent_task"] = parent_task
        if metadata:
            extra.update(metadata)

        filename = self._sanitize_filename(task_id) + ".md"
        return self.write_note(
            path=f"tasks/active/{filename}",
            title=title,
            content=content,
            tags=["task", TaskStatus.PLANNED.value, f"priority-{priority}"],
            extra_frontmatter=extra
        )

    def update_task_status(
        self,
        task_id: str,
        status: TaskStatus,
        note: str | None = None
    ) -> Path:
        """Update task status and optionally add a progress note."""
        # Find task file
        task_file = self._find_task(task_id)
        if not task_file:
            raise FileNotFoundError(f"Task not found: {task_id}")

        task_note = MarkdownNote.from_file(task_file)
        
        # Update frontmatter
        old_status = task_note.frontmatter.extra.get("status", "planned")
        task_note.frontmatter.extra["status"] = status.value
        task_note.frontmatter.updated = utcnow().isoformat()
        
        # Update tags
        task_note.frontmatter.tags = [
            t for t in task_note.frontmatter.tags 
            if not t.startswith(("planned", "in_progress", "completed", "failed", "cancelled"))
        ]
        task_note.frontmatter.tags.append(status.value)

        # Add progress log entry
        log_entry = f"- **{utcnow().strftime('%Y-%m-%d %H:%M')}** - Status: {old_status} → {status.value}"
        if note:
            log_entry += f"\n  - {note}"
        task_note.content += f"\n{log_entry}"

        # Move to appropriate directory
        if status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
            new_path = self.vault_path / "tasks/completed" / task_file.name
        else:
            new_path = self.vault_path / "tasks/active" / task_file.name

        new_path.write_text(task_note.to_markdown(), encoding="utf-8")
        
        if new_path != task_file:
            task_file.unlink()

        return new_path

    def get_recent_tasks(self, limit: int = 5, include_completed: bool = True) -> list[MarkdownNote]:
        """
        Retrieve recent tasks sorted by update time.
        
        Args:
            limit: Maximum number of tasks to return
            include_completed: Whether to include completed tasks
        """
        tasks = []
        
        # Collect from active tasks
        active_dir = self.vault_path / "tasks/active"
        for file in active_dir.glob("*.md"):
            if not file.name.startswith("_"):
                tasks.append(MarkdownNote.from_file(file))

        # Optionally collect from completed
        if include_completed:
            completed_dir = self.vault_path / "tasks/completed"
            for file in completed_dir.glob("*.md"):
                if not file.name.startswith("_"):
                    tasks.append(MarkdownNote.from_file(file))

        # Sort by updated timestamp (most recent first)
        tasks.sort(key=lambda t: t.frontmatter.updated, reverse=True)
        
        return tasks[:limit]

    def get_active_tasks(self) -> list[MarkdownNote]:
        """Get all active (non-completed) tasks sorted by priority."""
        tasks = []
        active_dir = self.vault_path / "tasks/active"
        
        for file in active_dir.glob("*.md"):
            if not file.name.startswith("_"):
                tasks.append(MarkdownNote.from_file(file))

        # Sort by priority (highest first), then by created date
        tasks.sort(
            key=lambda t: (
                -t.frontmatter.extra.get("priority", 0),
                t.frontmatter.created
            )
        )
        return tasks

    def _find_task(self, task_id: str) -> Path | None:
        """Find task file by task_id."""
        for subdir in ["active", "completed"]:
            dir_path = self.vault_path / "tasks" / subdir
            for file in dir_path.glob("*.md"):
                if file.name.startswith("_"):
                    continue
                note = MarkdownNote.from_file(file)
                if note.frontmatter.extra.get("task_id") == task_id:
                    return file
        return None

    # =========================================================================
    # Logging Operations
    # =========================================================================

    def log(
        self,
        message: str,
        level: str = "INFO",
        category: str = "general",
        metadata: dict[str, Any] | None = None
    ) -> Path:
        """
        Write to daily log file with automatic rotation.
        
        Args:
            message: Log message
            level: Log level (DEBUG, INFO, WARNING, ERROR)
            category: Log category for filtering
            metadata: Additional structured data
        """
        today = utcnow().strftime("%Y-%m-%d")
        log_file = f"logs/daily/{today}.md"
        full_path = self.vault_path / log_file

        timestamp = utcnow().strftime("%H:%M:%S")
        level_emoji = {
            "DEBUG": "🔍",
            "INFO": "ℹ️",
            "WARNING": "⚠️",
            "ERROR": "❌",
            "CRITICAL": "🔥"
        }.get(level.upper(), "📝")

        entry = f"\n### {level_emoji} [{timestamp}] {level.upper()}\n\n"
        entry += f"**Category:** `{category}`\n\n"
        entry += f"{message}\n"
        
        if metadata:
            entry += "\n```yaml\n"
            entry += yaml.dump(metadata, default_flow_style=False)
            entry += "```\n"

        if not full_path.exists():
            # Create new daily log
            self.write_note(
                path=log_file,
                title=f"Agent Log - {today}",
                content=f"# Execution Log: {today}\n\n---\n{entry}",
                tags=["log", "daily", today],
                extra_frontmatter={"date": today, "entries": 1}
            )
        else:
            # Append to existing log
            self.append_to_note(log_file, entry)
            # Update entry count
            note = MarkdownNote.from_file(full_path)
            note.frontmatter.extra["entries"] = note.frontmatter.extra.get("entries", 0) + 1
            note.frontmatter.updated = utcnow().isoformat()
            full_path.write_text(note.to_markdown(), encoding="utf-8")

        # Rotate old logs
        self._rotate_logs()
        
        return full_path

    def log_error(
        self,
        error: str,
        exception_type: str | None = None,
        stack_trace: str | None = None,
        context: dict[str, Any] | None = None
    ) -> Path:
        """Log an error with full context to the error log."""
        today = utcnow().strftime("%Y-%m-%d")
        timestamp = utcnow().strftime("%H:%M:%S")
        
        content = f"## ❌ Error at {timestamp}\n\n"
        content += f"**Error:** {error}\n\n"
        
        if exception_type:
            content += f"**Type:** `{exception_type}`\n\n"
        
        if stack_trace:
            content += "**Stack Trace:**\n```\n"
            content += stack_trace
            content += "\n```\n\n"
        
        if context:
            content += "**Context:**\n```yaml\n"
            content += yaml.dump(context, default_flow_style=False)
            content += "```\n"

        error_file = f"logs/errors/{today}-errors.md"
        full_path = self.vault_path / error_file

        if not full_path.exists():
            self.write_note(
                path=error_file,
                title=f"Error Log - {today}",
                content=f"# Error Log: {today}\n\n---\n{content}",
                tags=["log", "error", today]
            )
        else:
            self.append_to_note(error_file, f"\n---\n{content}")

        return full_path

    def _rotate_logs(self):
        """Remove old log files beyond retention limit."""
        log_dir = self.vault_path / "logs/daily"
        log_files = sorted(log_dir.glob("*.md"), key=lambda f: f.name, reverse=True)
        
        for old_file in log_files[self.max_log_files:]:
            if not old_file.name.startswith("_"):
                old_file.unlink()

    # =========================================================================
    # Search Operations
    # =========================================================================

    def search(
        self,
        keywords: list[str],
        directories: list[str] | None = None,
        tags: list[str] | None = None,
        limit: int = 10
    ) -> list[SearchResult]:
        """
        Search memory by keywords with relevance scoring.
        
        Args:
            keywords: List of keywords to search for
            directories: Limit search to specific directories (e.g., ["memory/long_term"])
            tags: Filter by tags
            limit: Maximum results to return
            
        Returns:
            List of SearchResult objects sorted by relevance
        """
        results = []
        search_dirs = directories or ["memory", "tasks"]
        
        for search_dir in search_dirs:
            dir_path = self.vault_path / search_dir
            if not dir_path.exists():
                continue
                
            for file in dir_path.rglob("*.md"):
                if file.name.startswith("_"):
                    continue
                    
                try:
                    note = MarkdownNote.from_file(file)
                    
                    # Filter by tags if specified
                    if tags:
                        if not any(t in note.frontmatter.tags for t in tags):
                            continue
                    
                    # Calculate relevance score
                    score, matches = self._calculate_relevance(note, keywords)
                    
                    if score > 0:
                        results.append(SearchResult(note=note, score=score, matches=matches))
                        
                except Exception:
                    continue

        # Sort by score descending
        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    def search_by_tag(self, tags: list[str], limit: int = 20) -> list[MarkdownNote]:
        """Find all notes with any of the specified tags."""
        results = []
        
        for file in self.vault_path.rglob("*.md"):
            if file.name.startswith("_"):
                continue
            try:
                note = MarkdownNote.from_file(file)
                if any(t in note.frontmatter.tags for t in tags):
                    results.append(note)
            except Exception:
                continue

        results.sort(key=lambda n: n.frontmatter.updated, reverse=True)
        return results[:limit]

    def _calculate_relevance(self, note: MarkdownNote, keywords: list[str]) -> tuple[float, list[str]]:
        """Calculate relevance score for a note given keywords."""
        score = 0.0
        matches = []
        
        # Combine searchable text
        title = note.frontmatter.title.lower()
        content = note.content.lower()
        tags = " ".join(note.frontmatter.tags).lower()
        
        for keyword in keywords:
            kw = keyword.lower()
            
            # Title match (highest weight)
            if kw in title:
                score += 10.0
                matches.append(f"title:{keyword}")
            
            # Tag match (high weight)
            if kw in tags:
                score += 5.0
                matches.append(f"tag:{keyword}")
            
            # Content match (weighted by frequency)
            content_count = content.count(kw)
            if content_count > 0:
                score += min(content_count * 1.0, 5.0)  # Cap at 5
                matches.append(f"content:{keyword}({content_count})")

        return score, matches

    # =========================================================================
    # Context Retrieval
    # =========================================================================

    def get_context(self, include_tasks: int = 5, include_memories: int = 10) -> dict[str, Any]:
        """
        Retrieve recent context for agent decision-making.
        
        Returns a structured context object with:
        - Recent tasks and their status
        - Active short-term memories
        - Summary statistics
        """
        context = {
            "timestamp": utcnow().isoformat(),
            "recent_tasks": [],
            "active_tasks": [],
            "short_term_memory": [],
            "stats": {}
        }

        # Get recent tasks
        recent = self.get_recent_tasks(limit=include_tasks)
        for task in recent:
            context["recent_tasks"].append({
                "task_id": task.frontmatter.extra.get("task_id"),
                "title": task.frontmatter.title,
                "status": task.frontmatter.extra.get("status"),
                "priority": task.frontmatter.extra.get("priority", 0),
                "updated": task.frontmatter.updated
            })

        # Get active tasks
        active = self.get_active_tasks()
        for task in active[:5]:
            context["active_tasks"].append({
                "task_id": task.frontmatter.extra.get("task_id"),
                "title": task.frontmatter.title,
                "priority": task.frontmatter.extra.get("priority", 0),
                "goals_completed": task.frontmatter.extra.get("goals_completed", 0),
                "goals_total": task.frontmatter.extra.get("goals_total", 0)
            })

        # Get short-term memories
        short_term_dir = self.vault_path / "memory/short_term"
        memories = []
        for file in short_term_dir.glob("*.md"):
            if file.name.startswith("_"):
                continue
            try:
                note = MarkdownNote.from_file(file)
                memories.append(note)
            except Exception:
                continue

        memories.sort(key=lambda n: n.frontmatter.updated, reverse=True)
        for mem in memories[:include_memories]:
            context["short_term_memory"].append({
                "key": mem.frontmatter.title,
                "context_type": mem.frontmatter.extra.get("context_type"),
                "updated": mem.frontmatter.updated,
                "content_preview": mem.content[:200] + "..." if len(mem.content) > 200 else mem.content
            })

        # Calculate stats
        context["stats"] = {
            "total_long_term_memories": sum(
                1 for _ in (self.vault_path / "memory/long_term").rglob("*.md")
                if not _.name.startswith("_")
            ),
            "total_short_term_memories": len(memories),
            "active_tasks": len(active),
            "completed_tasks": sum(
                1 for _ in (self.vault_path / "tasks/completed").glob("*.md")
                if not _.name.startswith("_")
            )
        }

        return context

    # =========================================================================
    # Utility Methods
    # =========================================================================

    def _sanitize_filename(self, name: str) -> str:
        """Convert string to safe filename."""
        # Replace problematic characters
        safe = re.sub(r'[<>:"/\\|?*]', '_', name)
        safe = re.sub(r'\s+', '_', safe)
        safe = safe.strip('._')
        return safe[:100]  # Limit length

    def list_memories(self, memory_type: MemoryType | None = None) -> Iterator[MarkdownNote]:
        """Iterate over long-term memories, optionally filtered by type."""
        long_term_dir = self.vault_path / "memory/long_term"
        
        for file in long_term_dir.rglob("*.md"):
            if file.name.startswith("_"):
                continue
            try:
                note = MarkdownNote.from_file(file)
                if memory_type is None or note.frontmatter.extra.get("memory_type") == memory_type.value:
                    yield note
            except Exception:
                continue

    def export_vault_structure(self) -> dict[str, Any]:
        """Export vault structure as a tree for visualization."""
        def build_tree(path: Path, depth: int = 0) -> dict:
            if depth > 5:  # Prevent infinite recursion
                return {}
            
            result = {"name": path.name, "type": "directory", "children": []}
            
            for item in sorted(path.iterdir()):
                if item.name.startswith("."):
                    continue
                if item.is_dir():
                    result["children"].append(build_tree(item, depth + 1))
                else:
                    result["children"].append({
                        "name": item.name,
                        "type": "file",
                        "size": item.stat().st_size
                    })
            
            return result

        return build_tree(self.vault_path)


# =============================================================================
# Convenience Functions
# =============================================================================

def create_vault(path: str | Path) -> ObsidianVault:
    """Create and initialize a new Obsidian vault for agent memory."""
    return ObsidianVault(path)


def write_memory(
    vault: ObsidianVault,
    key: str,
    content: str,
    memory_type: MemoryType = MemoryType.FACT,
    **kwargs
) -> Path:
    """Convenience function to write to long-term memory."""
    return vault.store_long_term(memory_type, key, content, **kwargs)


def search_memory(vault: ObsidianVault, query: str, limit: int = 10) -> list[SearchResult]:
    """Convenience function to search memory by query string."""
    keywords = query.lower().split()
    return vault.search(keywords, limit=limit)


def get_recent_context(vault: ObsidianVault, num_tasks: int = 5) -> dict[str, Any]:
    """Convenience function to get recent agent context."""
    return vault.get_context(include_tasks=num_tasks)


# =============================================================================
# Demo / Example Usage
# =============================================================================

if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import tempfile
    
    # Create a temporary vault for demonstration
    with tempfile.TemporaryDirectory() as tmpdir:
        vault_path = Path(tmpdir) / "agent_vault"
        
        print("=" * 60)
        print("Obsidian Memory System Demo")
        print("=" * 60)
        
        # Initialize vault
        vault = create_vault(vault_path)
        print(f"\n✓ Created vault at: {vault_path}")
        
        # Store long-term memories
        print("\n--- Storing Long-Term Memories ---")
        
        vault.store_long_term(
            MemoryType.FACT,
            "Python Best Practices",
            """# Python Best Practices

## Code Style
- Use PEP 8 formatting
- Type hints for function signatures
- Docstrings for public APIs

## Project Structure
- Use `src/` layout for packages
- Keep tests in `tests/` directory
- Use `pyproject.toml` for configuration
""",
            tags=["python", "programming", "best-practices"],
            confidence=0.95,
            source="documentation"
        )
        print("  ✓ Stored: Python Best Practices (fact)")

        vault.store_long_term(
            MemoryType.PREFERENCE,
            "User Code Style",
            """# User Preferences for Code

- Prefers type hints on all functions
- Uses Black formatter with 88 char line length
- Prefers dataclasses over dicts for structured data
- Likes comprehensive error messages
""",
            tags=["user", "preferences", "code-style"],
            confidence=0.9
        )
        print("  ✓ Stored: User Code Style (preference)")

        vault.store_long_term(
            MemoryType.RULE,
            "Error Handling Rule",
            """# Error Handling Guidelines

## Rule
Always catch specific exceptions, never bare `except:`.

## Examples
```python
# Good
try:
    result = process_data(data)
except ValueError as e:
    logger.error(f"Invalid data: {e}")
    raise

# Bad
try:
    result = process_data(data)
except:
    pass
```
""",
            tags=["rules", "error-handling", "python"],
            confidence=1.0
        )
        print("  ✓ Stored: Error Handling Rule (rule)")

        # Store short-term context
        print("\n--- Storing Short-Term Memory ---")
        
        vault.store_short_term(
            "current_project",
            "Working on autonomous agent system with event-driven architecture.",
            context_type="task",
            ttl_hours=48
        )
        print("  ✓ Stored: current_project context")

        vault.store_short_term(
            "user_request",
            "User asked for Obsidian vault memory system with search capabilities.",
            context_type="conversation",
            ttl_hours=24
        )
        print("  ✓ Stored: user_request context")

        # Create tasks
        print("\n--- Creating Tasks ---")
        
        vault.create_task(
            task_id="task-001",
            title="Implement Memory Search",
            description="Add keyword-based search functionality to the Obsidian memory system.",
            goals=[
                "Support multi-keyword search",
                "Implement relevance scoring",
                "Add tag filtering",
                "Return structured results"
            ],
            priority=2
        )
        print("  ✓ Created: task-001 (Implement Memory Search)")

        vault.create_task(
            task_id="task-002",
            title="Add Log Rotation",
            description="Implement automatic log file rotation to prevent unbounded growth.",
            goals=[
                "Rotate logs daily",
                "Keep last 30 days",
                "Archive old logs"
            ],
            priority=1
        )
        print("  ✓ Created: task-002 (Add Log Rotation)")

        # Update task status
        vault.update_task_status("task-001", TaskStatus.IN_PROGRESS, "Starting implementation")
        print("  ✓ Updated: task-001 → in_progress")

        # Log some entries
        print("\n--- Writing Logs ---")
        
        vault.log("Agent initialized successfully", level="INFO", category="startup")
        vault.log("Processing user request for memory system", level="INFO", category="task")
        vault.log("Memory search completed in 0.05s", level="DEBUG", category="performance",
                  metadata={"query": "python", "results": 3, "time_ms": 50})
        print("  ✓ Wrote 3 log entries")

        # Search memory
        print("\n--- Searching Memory ---")
        
        results = vault.search(["python", "code"], limit=5)
        print(f"  Found {len(results)} results for 'python code':")
        for r in results:
            print(f"    • {r.note.frontmatter.title} (score: {r.score:.1f})")
            print(f"      Matches: {', '.join(r.matches[:3])}")

        # Get recent context
        print("\n--- Retrieving Context ---")
        
        context = vault.get_context(include_tasks=5)
        print(f"  Recent tasks: {len(context['recent_tasks'])}")
        for task in context['recent_tasks']:
            print(f"    • [{task['status']}] {task['title']}")
        
        print(f"  Short-term memories: {len(context['short_term_memory'])}")
        for mem in context['short_term_memory']:
            print(f"    • {mem['key']} ({mem['context_type']})")

        print(f"  Stats: {context['stats']}")

        # Show vault structure
        print("\n--- Vault Structure ---")
        structure = vault.export_vault_structure()
        
        def print_tree(node, indent=0):
            prefix = "  " * indent
            icon = "📁" if node["type"] == "directory" else "📄"
            print(f"{prefix}{icon} {node['name']}")
            for child in node.get("children", []):
                print_tree(child, indent + 1)
        
        print_tree(structure)

        print("\n" + "=" * 60)
        print("Demo complete!")
        print("=" * 60)
