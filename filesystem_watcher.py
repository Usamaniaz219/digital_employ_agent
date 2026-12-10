"""
FileSystem Watcher for Autonomous Agent.

Monitors a directory for new files and converts them to events
that the agent can process.
"""

import hashlib
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
import json
import uuid


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# =============================================================================
# Rate Limiter
# =============================================================================

class RateLimiter:
    """
    Token bucket rate limiter.
    
    Allows max_tokens events per time_window seconds.
    """

    def __init__(self, max_tokens: float = 1.0, time_window: float = 1.0):
        self.max_tokens = max_tokens
        self.time_window = time_window
        self.tokens = max_tokens
        self.last_update = time.monotonic()
        self._lock = threading.Lock()

    def acquire(self, blocking: bool = True, timeout: float | None = None) -> bool:
        """
        Try to acquire a token.
        
        Args:
            blocking: If True, wait until a token is available
            timeout: Max time to wait (None = wait forever)
            
        Returns:
            True if token acquired, False otherwise
        """
        start_time = time.monotonic()
        
        while True:
            with self._lock:
                self._refill()
                
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return True
                
                if not blocking:
                    return False
                
                # Calculate wait time for next token
                wait_time = (1.0 - self.tokens) * self.time_window / self.max_tokens
            
            # Check timeout
            if timeout is not None:
                elapsed = time.monotonic() - start_time
                if elapsed >= timeout:
                    return False
                wait_time = min(wait_time, timeout - elapsed)
            
            time.sleep(min(wait_time, 0.1))  # Sleep in small increments

    def _refill(self):
        """Refill tokens based on elapsed time."""
        now = time.monotonic()
        elapsed = now - self.last_update
        self.tokens = min(self.max_tokens, self.tokens + elapsed * self.max_tokens / self.time_window)
        self.last_update = now

    @property
    def available(self) -> float:
        """Current available tokens."""
        with self._lock:
            self._refill()
            return self.tokens


# =============================================================================
# SQLite Event Queue
# =============================================================================

class SQLiteEventQueue:
    """
    Persistent event queue backed by SQLite.
    
    Stores events for the agent to process, with support for
    acknowledgment and retry logic.
    """

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS event_queue (
        id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        type TEXT NOT NULL,
        data TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        status TEXT DEFAULT 'pending',
        attempts INTEGER DEFAULT 0,
        created_at TEXT NOT NULL,
        processed_at TEXT,
        error TEXT
    );
    
    CREATE INDEX IF NOT EXISTS idx_queue_status ON event_queue(status);
    CREATE INDEX IF NOT EXISTS idx_queue_timestamp ON event_queue(timestamp);
    """

    def __init__(self, db_path: str = "event_queue.db"):
        self.db_path = db_path
        self._local = threading.local()
        self._all_conns: list[sqlite3.Connection] = []
        self._conns_lock = threading.Lock()
        self._init_db()

    @property
    def _conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, 'conn') or self._local.conn is None:
            self._local.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            with self._conns_lock:
                self._all_conns.append(self._local.conn)
            self._local.conn.row_factory = sqlite3.Row
        return self._local.conn

    def _init_db(self):
        self._conn.executescript(self.SCHEMA)
        self._conn.commit()

    def push(self, event_id: str, source: str, event_type: str, data: dict, timestamp: str | None = None) -> str:
        """Push an event to the queue."""
        now = utcnow().isoformat()
        timestamp = timestamp or now
        
        self._conn.execute(
            """INSERT INTO event_queue (id, source, type, data, timestamp, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (event_id, source, event_type, json.dumps(data), timestamp, now)
        )
        self._conn.commit()
        return event_id

    def pop(self, limit: int = 1) -> list[dict]:
        """
        Get pending events and mark them as processing.
        
        Returns list of event dicts.
        """
        cursor = self._conn.execute(
            """SELECT id, source, type, data, timestamp 
               FROM event_queue 
               WHERE status = 'pending' 
               ORDER BY timestamp 
               LIMIT ?""",
            (limit,)
        )
        events = []
        for row in cursor.fetchall():
            events.append({
                "id": row["id"],
                "source": row["source"],
                "type": row["type"],
                "data": json.loads(row["data"]),
                "timestamp": row["timestamp"]
            })
            # Mark as processing
            self._conn.execute(
                "UPDATE event_queue SET status = 'processing', attempts = attempts + 1 WHERE id = ?",
                (row["id"],)
            )
        self._conn.commit()
        return events

    def ack(self, event_id: str) -> None:
        """Acknowledge successful processing of an event."""
        self._conn.execute(
            "UPDATE event_queue SET status = 'completed', processed_at = ? WHERE id = ?",
            (utcnow().isoformat(), event_id)
        )
        self._conn.commit()

    def nack(self, event_id: str, error: str | None = None, retry: bool = True) -> None:
        """Mark event as failed, optionally allowing retry."""
        status = 'pending' if retry else 'failed'
        self._conn.execute(
            "UPDATE event_queue SET status = ?, error = ? WHERE id = ?",
            (status, error, event_id)
        )
        self._conn.commit()

    def pending_count(self) -> int:
        """Get count of pending events."""
        cursor = self._conn.execute("SELECT COUNT(*) FROM event_queue WHERE status = 'pending'")
        return cursor.fetchone()[0]

    def clear_completed(self, older_than_hours: int = 24) -> int:
        """Remove completed events older than specified hours."""
        from datetime import timedelta
        cutoff = (utcnow() - timedelta(hours=older_than_hours)).isoformat()
        cursor = self._conn.execute(
            "DELETE FROM event_queue WHERE status = 'completed' AND processed_at < ?",
            (cutoff,)
        )
        self._conn.commit()
        return cursor.rowcount

    def close(self):
        """Close every thread's connection, not just the caller's."""
        with self._conns_lock:
            for conn in self._all_conns:
                try:
                    conn.close()
                except Exception:
                    pass
            self._all_conns.clear()
        self._local.conn = None


# =============================================================================
# File System Watcher
# =============================================================================

@dataclass
class FileEvent:
    """Represents a file system event."""
    path: Path
    event_type: str  # created, modified, deleted
    timestamp: datetime = field(default_factory=utcnow)
    content_sample: str = ""
    file_hash: str = ""
    size: int = 0


class FileSystemWatcher:
    """
    Watches a directory for new files and generates events.
    
    Features:
    - Monitors for new .txt files (configurable)
    - Rate limiting to prevent event flooding
    - Pushes events to SQLite queue
    - Deduplication via file hashing
    """

    def __init__(
        self,
        watch_dir: str | Path,
        queue: SQLiteEventQueue,
        extensions: list[str] | None = None,
        rate_limit: float = 1.0,  # events per second
        content_sample_size: int = 500,
        poll_interval: float = 1.0
    ):
        self.watch_dir = Path(watch_dir)
        self.watch_dir.mkdir(parents=True, exist_ok=True)
        
        self.queue = queue
        self.extensions = extensions or [".txt"]
        self.content_sample_size = content_sample_size
        self.poll_interval = poll_interval
        
        # Rate limiter
        self.rate_limiter = RateLimiter(max_tokens=rate_limit, time_window=1.0)
        
        # Track seen files to detect new ones
        self._seen_files: dict[Path, str] = {}  # path -> hash
        self._lock = threading.Lock()
        
        # Control flags
        self._running = False
        self._thread: threading.Thread | None = None
        
        # Callbacks
        self._on_event: list[Callable[[FileEvent], None]] = []
        
        # Initial scan
        self._scan_existing()

    def _scan_existing(self):
        """Scan for existing files to avoid triggering events on startup."""
        for ext in self.extensions:
            for file_path in self.watch_dir.glob(f"*{ext}"):
                if file_path.is_file():
                    self._seen_files[file_path] = self._hash_file(file_path)

    def _hash_file(self, path: Path) -> str:
        """Generate hash of file for deduplication."""
        try:
            content = path.read_bytes()
            return hashlib.md5(content).hexdigest()
        except Exception:
            return ""

    def _read_sample(self, path: Path) -> str:
        """Read a sample of file content."""
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
            if len(content) > self.content_sample_size:
                return content[:self.content_sample_size] + "..."
            return content
        except Exception as e:
            return f"[Error reading file: {e}]"

    def on_event(self, callback: Callable[[FileEvent], None]) -> None:
        """Register a callback for file events."""
        self._on_event.append(callback)

    def _check_for_changes(self) -> list[FileEvent]:
        """Check for new or modified files."""
        events = []
        current_files: dict[Path, str] = {}

        for ext in self.extensions:
            for file_path in self.watch_dir.glob(f"*{ext}"):
                if not file_path.is_file():
                    continue
                    
                file_hash = self._hash_file(file_path)
                current_files[file_path] = file_hash

                with self._lock:
                    if file_path not in self._seen_files:
                        # New file
                        events.append(FileEvent(
                            path=file_path,
                            event_type="created",
                            content_sample=self._read_sample(file_path),
                            file_hash=file_hash,
                            size=file_path.stat().st_size
                        ))
                    elif self._seen_files[file_path] != file_hash:
                        # Modified file
                        events.append(FileEvent(
                            path=file_path,
                            event_type="modified",
                            content_sample=self._read_sample(file_path),
                            file_hash=file_hash,
                            size=file_path.stat().st_size
                        ))

        # Update seen files
        with self._lock:
            self._seen_files = current_files

        return events

    def _process_event(self, file_event: FileEvent) -> None:
        """Process a file event: apply rate limiting and push to queue."""
        # Apply rate limiting
        if not self.rate_limiter.acquire(blocking=True, timeout=5.0):
            return  # Skip if rate limit exceeded

        # Generate event ID
        event_id = f"fs-{uuid.uuid4().hex[:12]}"

        # Create event data
        event_data = {
            "path": str(file_event.path),
            "filename": file_event.path.name,
            "content_sample": file_event.content_sample,
            "file_hash": file_event.file_hash,
            "size_bytes": file_event.size,
            "extension": file_event.path.suffix
        }

        # Map file event type to agent event type
        event_type_map = {
            "created": "new_document",
            "modified": "document_modified",
            "deleted": "document_deleted"
        }
        event_type = event_type_map.get(file_event.event_type, "filesystem_event")

        # Push to queue
        self.queue.push(
            event_id=event_id,
            source="filesystem",
            event_type=event_type,
            data=event_data,
            timestamp=file_event.timestamp.isoformat()
        )

        # Trigger callbacks
        for callback in self._on_event:
            try:
                callback(file_event)
            except Exception:
                pass

    def _watch_loop(self):
        """Main watching loop."""
        while self._running:
            try:
                events = self._check_for_changes()
                for event in events:
                    self._process_event(event)
            except Exception as e:
                print(f"Watcher error: {e}")
            
            time.sleep(self.poll_interval)

    def start(self) -> None:
        """Start watching in a background thread."""
        if self._running:
            return
            
        self._running = True
        self._thread = threading.Thread(target=self._watch_loop, daemon=True, name="FileWatcher")
        self._thread.start()

    def stop(self) -> None:
        """Stop watching."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None

    @property
    def is_running(self) -> bool:
        return self._running


# =============================================================================
# Document Processor for Agent Integration
# =============================================================================

from autonomous_agent import Event, EventProcessor, StateManager
from mcp_tools import FileEditor


class DocumentProcessor(EventProcessor):
    """
    Processes new_document events by creating summary notes in Obsidian.
    
    When a new document is detected:
    1. Reads the content sample
    2. Creates a summary note with metadata
    3. Links to the original file
    """

    def __init__(self, file_editor: FileEditor, summary_dir: str = "summaries"):
        self.file_editor = file_editor
        self.summary_dir = summary_dir

    def can_process(self, event: Event) -> bool:
        return event.type.lower() in ("new_document", "document_modified")

    def process(self, event: Event, state: StateManager) -> dict[str, Any]:
        data = event.data
        
        filename = data.get("filename", "unknown")
        content_sample = data.get("content_sample", "")
        file_path = data.get("path", "")
        file_hash = data.get("file_hash", "")
        size_bytes = data.get("size_bytes", 0)

        # Generate summary note path
        safe_filename = self._sanitize_filename(filename)
        note_path = f"{self.summary_dir}/{safe_filename}.md"

        # Create summary content
        summary_content = self._generate_summary(
            filename=filename,
            content_sample=content_sample,
            file_path=file_path,
            size_bytes=size_bytes
        )

        # Check if this is an update or new document
        is_update = event.type.lower() == "document_modified"
        
        if is_update:
            # Try to append to existing note
            result = self.file_editor.execute(
                operation="append",
                path=note_path,
                content=f"\n## Update ({utcnow().strftime('%Y-%m-%d %H:%M')})\n\n{content_sample[:300]}..."
            )
            if not result.ok:
                # Note doesn't exist, create it
                is_update = False

        if not is_update:
            # Create new summary note - write directly since we have full content
            full_path = self.file_editor.vault_path / note_path
            full_path.parent.mkdir(parents=True, exist_ok=True)
            
            # Build complete note with frontmatter
            import yaml
            frontmatter = {
                "title": f"Summary: {filename}",
                "created": utcnow().isoformat(),
                "updated": utcnow().isoformat(),
                "tags": ["summary", "auto-generated"],
                "source_file": file_path,
                "source_hash": file_hash
            }
            yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
            full_content = f"---\n{yaml_str}---\n\n{summary_content}"
            full_path.write_text(full_content, encoding="utf-8")
            
            result = type('Result', (), {'ok': True, 'data': {'path': note_path}, 'error': None})()

        # Store processing result in state
        state.remember(
            f"doc_processed_{file_hash[:8]}",
            {
                "filename": filename,
                "note_path": note_path,
                "processed_at": utcnow().isoformat(),
                "success": result.ok
            },
            category="document_processing"
        )

        if result.ok:
            return {
                "action": "document_summarized",
                "filename": filename,
                "note_path": note_path,
                "is_update": is_update
            }
        else:
            return {
                "action": "document_processing_failed",
                "filename": filename,
                "error": result.error
            }

    def _generate_summary(self, filename: str, content_sample: str, file_path: str, size_bytes: int) -> str:
        """Generate a summary note content."""
        # Extract key information
        word_count = len(content_sample.split())
        line_count = content_sample.count('\n') + 1
        
        # Simple keyword extraction (first few notable words)
        words = [w.lower() for w in content_sample.split() if len(w) > 4]
        keywords = list(dict.fromkeys(words))[:10]  # Unique, preserve order

        summary = f"""# Summary: {filename}

## Metadata

| Property | Value |
|----------|-------|
| **Source File** | `{file_path}` |
| **Size** | {size_bytes:,} bytes |
| **Words (sample)** | ~{word_count} |
| **Lines (sample)** | ~{line_count} |
| **Processed** | {utcnow().strftime('%Y-%m-%d %H:%M:%S')} |

## Keywords

{', '.join(f'`{kw}`' for kw in keywords) if keywords else '_No keywords extracted_'}

## Content Preview

```
{content_sample[:1000]}
```

## Notes

_Add your notes about this document here._

"""
        return summary

    def _sanitize_filename(self, name: str) -> str:
        """Convert to safe filename."""
        import re
        safe = re.sub(r'[<>:"/\\|?*]', '_', name)
        safe = re.sub(r'\s+', '_', safe)
        safe = safe.strip('._')
        # Remove extension if present
        if '.' in safe:
            safe = safe.rsplit('.', 1)[0]
        return safe[:100]


# =============================================================================
# Integration Helper
# =============================================================================

def create_watching_agent(
    agent_name: str = "WatcherAgent",
    watch_dir: str = "watched",
    vault_path: str = "agent_vault",
    db_path: str = "watcher_agent.db",
    queue_db_path: str = "event_queue.db",
    poll_interval: float = 5.0,
    rate_limit: float = 1.0
):
    """
    Create a complete watching agent setup.
    
    Returns:
        Tuple of (agent, watcher, queue, file_editor)
    """
    from autonomous_agent import AutonomousAgent
    from mcp_tools import FileEditor, MemoryUpdateProcessor

    # Create components
    queue = SQLiteEventQueue(queue_db_path)
    file_editor = FileEditor(vault_path)
    watcher = FileSystemWatcher(
        watch_dir=watch_dir,
        queue=queue,
        extensions=[".txt", ".md"],
        rate_limit=rate_limit,
        poll_interval=1.0
    )

    # Create agent
    agent = AutonomousAgent(
        name=agent_name,
        db_path=db_path,
        log_dir=f"{vault_path}/logs",
        poll_interval=poll_interval
    )

    # Register processors
    doc_processor = DocumentProcessor(file_editor, summary_dir="summaries")
    agent.register_processor(doc_processor, priority=0)

    # Also register memory update processor for other events
    memory_processor = MemoryUpdateProcessor(file_editor)
    agent.register_processor(memory_processor, priority=1)

    # Bridge: poll queue and feed to agent
    def queue_to_agent_bridge():
        """Background task to move events from queue to agent."""
        while agent.is_running:
            events = queue.pop(limit=5)
            for evt in events:
                agent.enqueue_event(Event(
                    id=evt["id"],
                    source=evt["source"],
                    type=evt["type"],
                    data=evt["data"],
                    timestamp=evt["timestamp"]
                ))
                queue.ack(evt["id"])
            time.sleep(1.0)

    # Store bridge reference for later
    agent._queue_bridge = queue_to_agent_bridge
    agent._queue = queue
    agent._watcher = watcher

    return agent, watcher, queue, file_editor


# =============================================================================
# Demo
# =============================================================================

if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import shutil

    print("=" * 60)
    print("FileSystem Watcher Demo")
    print("=" * 60)

    # Setup
    watch_dir = Path("watched")
    vault_path = Path("demo_vault")
    
    # Clean up from previous runs
    shutil.rmtree(watch_dir, ignore_errors=True)
    shutil.rmtree(vault_path, ignore_errors=True)
    Path("watcher_agent.db").unlink(missing_ok=True)
    Path("event_queue.db").unlink(missing_ok=True)

    # Create the integrated system
    agent, watcher, queue, file_editor = create_watching_agent(
        agent_name="DemoWatcher",
        watch_dir=str(watch_dir),
        vault_path=str(vault_path),
        poll_interval=2.0,
        rate_limit=1.0  # Max 1 event per second
    )

    print(f"\n✓ Agent: {agent.name}")
    print(f"✓ Watching: {watch_dir.absolute()}")
    print(f"✓ Vault: {vault_path.absolute()}")
    print("✓ Rate limit: 1 event/second")

    # Add event callback for logging
    def on_file_event(evt: FileEvent):
        print(f"  📄 Detected: {evt.path.name} ({evt.event_type})")
    
    watcher.on_event(on_file_event)

    # Start the watcher
    watcher.start()
    print("\n✓ Watcher started")

    # Start the agent
    agent_thread = agent.run_async()
    print("✓ Agent started")

    # Start queue bridge in background
    bridge_thread = threading.Thread(target=agent._queue_bridge, daemon=True)
    bridge_thread.start()
    print("✓ Queue bridge started")

    # Simulate file creation
    print("\n--- Creating test files ---")
    time.sleep(1)

    # Create first file
    test_file1 = watch_dir / "meeting_notes.txt"
    test_file1.write_text("""Meeting Notes - Project Alpha
Date: 2024-01-15
Attendees: Alice, Bob, Charlie

Key Discussion Points:
1. Timeline review - on track for Q2 delivery
2. Budget allocation for new features
3. Customer feedback integration

Action Items:
- Alice to prepare demo for stakeholders
- Bob to finalize API documentation
- Charlie to coordinate with QA team

Next meeting scheduled for January 22nd.
""", encoding="utf-8")
    print(f"  Created: {test_file1.name}")

    time.sleep(2)  # Wait for rate limiter

    # Create second file
    test_file2 = watch_dir / "research_summary.txt"
    test_file2.write_text("""Research Summary: Machine Learning Trends 2024

Overview:
The field of machine learning continues to evolve rapidly. Key trends include:

1. Large Language Models (LLMs)
   - Increased adoption in enterprise applications
   - Focus on efficiency and smaller models
   - Multi-modal capabilities becoming standard

2. Responsible AI
   - Bias detection and mitigation
   - Explainability requirements
   - Regulatory compliance

3. Edge Computing
   - On-device inference optimization
   - Privacy-preserving techniques
   - Real-time applications

Conclusion:
Organizations should focus on practical applications while maintaining
ethical standards and regulatory compliance.
""", encoding="utf-8")
    print(f"  Created: {test_file2.name}")

    time.sleep(2)  # Wait for rate limiter

    # Modify first file
    with open(test_file1, "a", encoding="utf-8") as f:
        f.write("\n\nUpdate: Demo rescheduled to January 20th.\n")
    print(f"  Modified: {test_file1.name}")

    # Wait for processing
    print("\n--- Waiting for processing ---")
    time.sleep(8)

    # Show results
    print("\n--- Results ---")
    
    print(f"\nQueue stats: {queue.pending_count()} pending events")
    print(f"Agent stats: {agent.get_stats()}")

    # Show created summaries
    print("\n--- Generated Summary Notes ---")
    summaries_dir = vault_path / "summaries"
    if summaries_dir.exists():
        for note_file in summaries_dir.glob("*.md"):
            print(f"\n📝 {note_file.name}")
            print("-" * 40)
            content = note_file.read_text(encoding="utf-8")
            # Show first part of the note
            lines = content.split('\n')[:25]
            print('\n'.join(lines))
            if len(content.split('\n')) > 25:
                print("...")
            print("-" * 40)
    else:
        print("No summaries generated yet")

    # Cleanup
    print("\n--- Cleanup ---")
    watcher.stop()
    agent.shutdown()
    queue.close()
    
    shutil.rmtree(watch_dir, ignore_errors=True)
    shutil.rmtree(vault_path, ignore_errors=True)
    Path("watcher_agent.db").unlink(missing_ok=True)
    Path("event_queue.db").unlink(missing_ok=True)
    
    print("✓ Cleaned up")

    print("\n" + "=" * 60)
    print("Demo complete!")
    print("=" * 60)
