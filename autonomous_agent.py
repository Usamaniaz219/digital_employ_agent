"""
Autonomous Agent with event-driven architecture.

Runs continuously, polling an event queue and maintaining state in SQLite.
"""

import json
import logging
import sqlite3
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum, auto
from pathlib import Path
from typing import Any, Callable


def utcnow() -> datetime:
    """Return current UTC time as timezone-aware datetime."""
    return datetime.now(timezone.utc)


class EventType(Enum):
    """Standard event types the agent can process."""
    TASK_CREATED = auto()
    TASK_COMPLETED = auto()
    MEMORY_UPDATE = auto()
    SYSTEM_COMMAND = auto()
    HEARTBEAT = auto()
    CUSTOM = auto()


class TaskStatus(Enum):
    """Task lifecycle states."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class Event:
    """Structured event with JSON serialization support."""
    id: str
    source: str
    type: str
    data: dict
    timestamp: str = field(default_factory=lambda: utcnow().isoformat())

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, json_str: str) -> "Event":
        return cls(**json.loads(json_str))

    @classmethod
    def from_dict(cls, d: dict) -> "Event":
        return cls(**d)


class ObsidianLogger(logging.Handler):
    """Custom logging handler that writes to an Obsidian-compatible markdown file."""

    def __init__(self, log_path: Path, vault_name: str = "AgentVault"):
        super().__init__()
        self.log_path = Path(log_path)
        self.vault_name = vault_name
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_log_file()

    def _init_log_file(self):
        """Initialize the markdown log file with YAML frontmatter."""
        if not self.log_path.exists():
            header = f"""---
title: Agent Log
date: {utcnow().strftime('%Y-%m-%d')}
tags: [agent, log, autonomous]
---

# 🤖 Autonomous Agent Log

> Auto-generated log file for agent activity tracking.

---

"""
            self.log_path.write_text(header, encoding="utf-8")

    def emit(self, record: logging.LogRecord):
        """Format and write log entry as markdown."""
        try:
            timestamp = datetime.fromtimestamp(record.created).strftime('%Y-%m-%d %H:%M:%S')
            level_emoji = {
                'DEBUG': '🔍',
                'INFO': 'ℹ️',
                'WARNING': '⚠️',
                'ERROR': '❌',
                'CRITICAL': '🔥'
            }.get(record.levelname, '📝')

            entry = f"\n## {level_emoji} [{timestamp}] {record.levelname}\n\n"
            entry += f"**Source:** `{record.name}`\n\n"
            entry += f"```\n{record.getMessage()}\n```\n"
            entry += "\n---\n"

            with open(self.log_path, 'a', encoding='utf-8') as f:
                f.write(entry)
        except Exception:
            self.handleError(record)


class StateManager:
    """SQLite-backed state management for events, tasks, and memory."""

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS events (
        id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        type TEXT NOT NULL,
        data TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        processed_at TEXT,
        status TEXT DEFAULT 'pending'
    );

    CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT,
        status TEXT DEFAULT 'pending',
        priority INTEGER DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT,
        completed_at TEXT,
        metadata TEXT
    );

    CREATE TABLE IF NOT EXISTS memory (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        category TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT,
        ttl_seconds INTEGER
    );

    CREATE INDEX IF NOT EXISTS idx_events_status ON events(status);
    CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events(timestamp);
    CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
    CREATE INDEX IF NOT EXISTS idx_memory_category ON memory(category);
    """

    def __init__(self, db_path: str = ":memory:"):
        self.db_path = db_path
        self._local = threading.local()
        self._all_conns: list[sqlite3.Connection] = []
        self._conns_lock = threading.Lock()
        self._init_schema()

    @property
    def _conn(self) -> sqlite3.Connection:
        """Thread-local database connection."""
        if not hasattr(self._local, 'conn') or self._local.conn is None:
            self._local.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            with self._conns_lock:
                self._all_conns.append(self._local.conn)
            self._local.conn.row_factory = sqlite3.Row
        return self._local.conn

    def _init_schema(self):
        """Initialize database schema."""
        self._conn.executescript(self.SCHEMA)
        self._conn.commit()

    # Event operations
    def store_event(self, event: Event) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO events (id, source, type, data, timestamp, status) VALUES (?, ?, ?, ?, ?, ?)",
            (event.id, event.source, event.type, json.dumps(event.data), event.timestamp, 'pending')
        )
        self._conn.commit()

    def mark_event_processed(self, event_id: str) -> None:
        self._conn.execute(
            "UPDATE events SET status = 'processed', processed_at = ? WHERE id = ?",
            (utcnow().isoformat(), event_id)
        )
        self._conn.commit()

    def get_pending_events(self, limit: int = 100) -> list[Event]:
        cursor = self._conn.execute(
            "SELECT id, source, type, data, timestamp FROM events WHERE status = 'pending' ORDER BY timestamp LIMIT ?",
            (limit,)
        )
        return [Event(id=r['id'], source=r['source'], type=r['type'], 
                      data=json.loads(r['data']), timestamp=r['timestamp']) 
                for r in cursor.fetchall()]

    # Task operations
    def create_task(self, task_id: str, name: str, description: str = "", 
                    priority: int = 0, metadata: dict | None = None) -> None:
        now = utcnow().isoformat()
        self._conn.execute(
            "INSERT OR REPLACE INTO tasks (id, name, description, priority, created_at, metadata) VALUES (?, ?, ?, ?, ?, ?)",
            (task_id, name, description, priority, now, json.dumps(metadata or {}))
        )
        self._conn.commit()

    def update_task_status(self, task_id: str, status: TaskStatus) -> None:
        now = utcnow().isoformat()
        completed_at = now if status == TaskStatus.COMPLETED else None
        self._conn.execute(
            "UPDATE tasks SET status = ?, updated_at = ?, completed_at = COALESCE(?, completed_at) WHERE id = ?",
            (status.value, now, completed_at, task_id)
        )
        self._conn.commit()

    def get_tasks_by_status(self, status: TaskStatus) -> list[dict]:
        cursor = self._conn.execute(
            "SELECT * FROM tasks WHERE status = ? ORDER BY priority DESC, created_at",
            (status.value,)
        )
        return [dict(r) for r in cursor.fetchall()]

    # Memory operations
    def remember(self, key: str, value: Any, category: str = "general", ttl_seconds: int | None = None) -> None:
        now = utcnow().isoformat()
        self._conn.execute(
            "INSERT OR REPLACE INTO memory (key, value, category, created_at, updated_at, ttl_seconds) VALUES (?, ?, ?, ?, ?, ?)",
            (key, json.dumps(value), category, now, now, ttl_seconds)
        )
        self._conn.commit()

    def recall(self, key: str) -> Any | None:
        cursor = self._conn.execute("SELECT value, created_at, ttl_seconds FROM memory WHERE key = ?", (key,))
        row = cursor.fetchone()
        if row is None:
            return None
        if row['ttl_seconds'] is not None:
            created = datetime.fromisoformat(row['created_at'])
            if (utcnow() - created).total_seconds() > row['ttl_seconds']:
                self.forget(key)
                return None
        return json.loads(row['value'])

    def forget(self, key: str) -> None:
        self._conn.execute("DELETE FROM memory WHERE key = ?", (key,))
        self._conn.commit()

    def recall_by_category(self, category: str) -> dict[str, Any]:
        cursor = self._conn.execute("SELECT key, value FROM memory WHERE category = ?", (category,))
        return {r['key']: json.loads(r['value']) for r in cursor.fetchall()}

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


class EventProcessor(ABC):
    """Abstract base class for event processors."""

    @abstractmethod
    def can_process(self, event: Event) -> bool:
        """Return True if this processor can handle the event."""
        pass

    @abstractmethod
    def process(self, event: Event, state: StateManager) -> dict[str, Any]:
        """Process the event and return action results."""
        pass


class DefaultEventProcessor(EventProcessor):
    """Default processor that logs events and stores them in memory."""

    def can_process(self, event: Event) -> bool:
        return True

    def process(self, event: Event, state: StateManager) -> dict[str, Any]:
        state.remember(f"last_event_{event.type}", {
            "id": event.id,
            "source": event.source,
            "timestamp": event.timestamp
        }, category="events")
        return {"action": "logged", "event_id": event.id}


class AutonomousAgent:
    """
    Autonomous agent that runs continuously, processing events from a queue.
    
    Main loop: poll → process → act → update state
    """

    def __init__(
        self,
        name: str = "Agent",
        db_path: str = "agent_state.db",
        log_dir: str = "logs",
        poll_interval: float = 5.0,
        max_events_per_cycle: int = 10
    ):
        self.name = name
        self.poll_interval = poll_interval
        self.max_events_per_cycle = max_events_per_cycle
        self._running = False
        self._paused = False
        self._shutdown_event = threading.Event()

        # Event queue (thread-safe)
        self._event_queue: deque[Event] = deque()
        self._queue_lock = threading.Lock()

        # State management
        self.state = StateManager(db_path)

        # Event processors (chain of responsibility)
        self._processors: list[EventProcessor] = [DefaultEventProcessor()]

        # Lifecycle hooks
        self._on_cycle_start: list[Callable] = []
        self._on_cycle_end: list[Callable] = []
        self._on_event_processed: list[Callable[[Event, dict], None]] = []

        # Setup logging
        self._setup_logging(log_dir)
        self.logger.info(f"Agent '{name}' initialized")

    def _setup_logging(self, log_dir: str):
        """Configure dual logging to console and Obsidian markdown."""
        self.logger = logging.getLogger(f"agent.{self.name}")
        self.logger.setLevel(logging.DEBUG)
        self.logger.handlers.clear()

        # Console handler with colored output
        console = logging.StreamHandler()
        console.setLevel(logging.INFO)
        console_fmt = logging.Formatter(
            '%(asctime)s │ %(levelname)-8s │ %(message)s',
            datefmt='%H:%M:%S'
        )
        console.setFormatter(console_fmt)
        self.logger.addHandler(console)

        # Obsidian markdown handler
        log_path = Path(log_dir) / f"{self.name.lower()}_log.md"
        obsidian = ObsidianLogger(log_path)
        obsidian.setLevel(logging.DEBUG)
        self.logger.addHandler(obsidian)

    def register_processor(self, processor: EventProcessor, priority: int = 0) -> None:
        """Register an event processor. Higher priority processors are checked first."""
        self._processors.insert(priority, processor)
        self.logger.debug(f"Registered processor: {processor.__class__.__name__}")

    def on_cycle_start(self, callback: Callable) -> None:
        """Register a callback for cycle start."""
        self._on_cycle_start.append(callback)

    def on_cycle_end(self, callback: Callable) -> None:
        """Register a callback for cycle end."""
        self._on_cycle_end.append(callback)

    def on_event_processed(self, callback: Callable[[Event, dict], None]) -> None:
        """Register a callback for when an event is processed."""
        self._on_event_processed.append(callback)

    def enqueue_event(self, event: Event) -> None:
        """Add an event to the processing queue."""
        with self._queue_lock:
            self._event_queue.append(event)
        self.state.store_event(event)
        self.logger.debug(f"Enqueued event: {event.id} ({event.type})")

    def enqueue_event_dict(self, event_dict: dict) -> None:
        """Add an event from a dictionary."""
        self.enqueue_event(Event.from_dict(event_dict))

    def _poll(self) -> list[Event]:
        """Poll phase: retrieve events from queue."""
        events = []
        with self._queue_lock:
            while self._event_queue and len(events) < self.max_events_per_cycle:
                events.append(self._event_queue.popleft())
        return events

    def _process(self, event: Event) -> dict[str, Any]:
        """Process phase: find appropriate processor and handle event."""
        for processor in self._processors:
            if processor.can_process(event):
                self.logger.debug(f"Processing event {event.id} with {processor.__class__.__name__}")
                return processor.process(event, self.state)
        return {"action": "unhandled", "reason": "no matching processor"}

    def _act(self, event: Event, result: dict[str, Any]) -> None:
        """Act phase: execute actions based on processing result."""
        # Placeholder for action execution - to be extended
        self.logger.info(f"Action for event {event.id}: {result.get('action', 'none')}")

    def _update_state(self, event: Event, result: dict[str, Any]) -> None:
        """Update state phase: persist changes and mark event processed."""
        self.state.mark_event_processed(event.id)
        self.state.remember("last_processed_event", {
            "id": event.id,
            "type": event.type,
            "result": result,
            "timestamp": utcnow().isoformat()
        }, category="agent_state")

        # Trigger callbacks
        for callback in self._on_event_processed:
            try:
                callback(event, result)
            except Exception as e:
                self.logger.error(f"Callback error: {e}")

    def _run_cycle(self) -> int:
        """Execute one complete cycle: poll → process → act → update state."""
        # Cycle start hooks
        for callback in self._on_cycle_start:
            try:
                callback()
            except Exception as e:
                self.logger.error(f"Cycle start callback error: {e}")

        # Poll
        events = self._poll()
        if not events:
            self.logger.debug("No events to process")
            return 0

        self.logger.info(f"Processing {len(events)} event(s)")

        # Process each event
        processed_count = 0
        for event in events:
            try:
                # Process
                result = self._process(event)
                # Act
                self._act(event, result)
                # Update state
                self._update_state(event, result)
                processed_count += 1
            except Exception as e:
                self.logger.error(f"Error processing event {event.id}: {e}")
                self.state.remember(f"error_{event.id}", {
                    "error": str(e),
                    "event": asdict(event),
                    "timestamp": utcnow().isoformat()
                }, category="errors")

        # Cycle end hooks
        for callback in self._on_cycle_end:
            try:
                callback()
            except Exception as e:
                self.logger.error(f"Cycle end callback error: {e}")

        return processed_count

    def run(self) -> None:
        """Start the agent's main loop."""
        self._running = True
        self._shutdown_event.clear()
        self.logger.info(f"Agent '{self.name}' starting main loop (poll interval: {self.poll_interval}s)")

        cycle_count = 0
        total_processed = 0

        try:
            while self._running:
                if self._paused:
                    self.logger.debug("Agent paused, waiting...")
                    time.sleep(0.5)
                    continue

                cycle_count += 1
                cycle_start = time.time()

                processed = self._run_cycle()
                total_processed += processed

                # Update agent stats in memory
                self.state.remember("agent_stats", {
                    "cycles": cycle_count,
                    "total_processed": total_processed,
                    "last_cycle": utcnow().isoformat()
                }, category="agent_state")

                # Wait for next poll interval or shutdown signal
                elapsed = time.time() - cycle_start
                wait_time = max(0, self.poll_interval - elapsed)
                if self._shutdown_event.wait(timeout=wait_time):
                    break

        except KeyboardInterrupt:
            self.logger.info("Received interrupt signal")
        finally:
            self._running = False
            self.logger.info(f"Agent stopped. Cycles: {cycle_count}, Events processed: {total_processed}")

    def run_async(self) -> threading.Thread:
        """Start the agent in a background thread."""
        thread = threading.Thread(target=self.run, name=f"Agent-{self.name}", daemon=True)
        thread.start()
        self.logger.info(f"Agent '{self.name}' started in background thread")
        return thread

    def pause(self) -> None:
        """Pause event processing."""
        self._paused = True
        self.logger.info("Agent paused")

    def resume(self) -> None:
        """Resume event processing."""
        self._paused = False
        self.logger.info("Agent resumed")

    def stop(self) -> None:
        """Signal the agent to stop."""
        self._running = False
        self._shutdown_event.set()
        self.logger.info("Agent stop requested")

    def shutdown(self) -> None:
        """Gracefully shutdown the agent."""
        self.stop()
        self.state.close()
        self.logger.info("Agent shutdown complete")

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    def get_stats(self) -> dict[str, Any]:
        """Get agent statistics."""
        stats = self.state.recall("agent_stats") or {}
        stats["queue_size"] = len(self._event_queue)
        stats["running"] = self._running
        stats["paused"] = self._paused
        return stats


# Example usage and demonstration
if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import uuid

    # Create agent
    agent = AutonomousAgent(
        name="DemoAgent",
        db_path="demo_agent.db",
        log_dir="logs",
        poll_interval=5.0
    )

    # Register custom processor
    class TaskProcessor(EventProcessor):
        def can_process(self, event: Event) -> bool:
            return event.type in ["TASK_CREATED", "task_created"]

        def process(self, event: Event, state: StateManager) -> dict[str, Any]:
            task_data = event.data
            state.create_task(
                task_id=task_data.get("task_id", str(uuid.uuid4())),
                name=task_data.get("name", "Unnamed Task"),
                description=task_data.get("description", ""),
                priority=task_data.get("priority", 0)
            )
            return {"action": "task_created", "task_id": task_data.get("task_id")}

    agent.register_processor(TaskProcessor(), priority=0)

    # Add sample events
    for i in range(3):
        agent.enqueue_event(Event(
            id=f"evt-{uuid.uuid4().hex[:8]}",
            source="demo",
            type="TASK_CREATED",
            data={"task_id": f"task-{i}", "name": f"Demo Task {i}", "priority": i}
        ))

    # Add a heartbeat event
    agent.enqueue_event(Event(
        id=f"evt-{uuid.uuid4().hex[:8]}",
        source="system",
        type="HEARTBEAT",
        data={"status": "alive"}
    ))

    # Run for a limited time (demo)
    print("\n" + "="*60)
    print("Starting Autonomous Agent Demo")
    print("="*60 + "\n")

    thread = agent.run_async()

    # Let it run for 12 seconds (2+ cycles)
    time.sleep(12)

    # Check stats
    print("\n" + "-"*40)
    print("Agent Stats:", agent.get_stats())
    print("-"*40)

    # Check memory
    print("\nAgent State Memory:")
    for key, value in agent.state.recall_by_category("agent_state").items():
        print(f"  {key}: {value}")

    # Graceful shutdown
    agent.shutdown()
    print("\nDemo complete!")
