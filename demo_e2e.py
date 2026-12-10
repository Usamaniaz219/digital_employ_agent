#!/usr/bin/env python3
"""
End-to-End Demo: Autonomous Document Processing Agent

Demonstrates the complete flow:
1. User drops "todo.txt" in watched folder
2. Agent detects, creates task
3. Processes: extracts items, creates organized note
4. Asks approval (optional, can be auto-approved for demo)
5. Creates "processed/" folder with result

All steps are logged with timestamps.
"""

import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def timestamp() -> str:
    return utcnow().strftime("%H:%M:%S.%f")[:-3]


def log(message: str, indent: int = 0):
    """Print timestamped log message."""
    prefix = "  " * indent
    print(f"[{timestamp()}] {prefix}{message}")


# =============================================================================
# Todo Processor (Specialized for this demo)
# =============================================================================

@dataclass
class TodoItem:
    """A single todo item."""
    text: str
    priority: str = "normal"  # low, normal, high, urgent
    category: str = "general"
    due_date: str | None = None
    completed: bool = False


class TodoExtractor:
    """Extracts and organizes todo items from text."""

    # Priority keywords
    PRIORITY_PATTERNS = {
        "urgent": r'\b(urgent|asap|immediately|critical)\b',
        "high": r'\b(important|priority|must|need to)\b',
        "low": r'\b(maybe|someday|eventually|when possible)\b'
    }

    # Category keywords
    CATEGORY_PATTERNS = {
        "work": r'\b(work|office|meeting|project|client|deadline)\b',
        "personal": r'\b(personal|home|family|health|doctor)\b',
        "shopping": r'\b(buy|shop|purchase|order|groceries)\b',
        "finance": r'\b(pay|bill|bank|money|budget|invoice)\b',
        "learning": r'\b(learn|study|read|course|book)\b'
    }

    # Date patterns
    DATE_PATTERNS = [
        r'by (\d{1,2}/\d{1,2}(?:/\d{2,4})?)',
        r'due:?\s*(\d{1,2}/\d{1,2}(?:/\d{2,4})?)',
        r'deadline:?\s*(\d{1,2}/\d{1,2}(?:/\d{2,4})?)',
        r'(tomorrow|today|next week|next month)',
        r'by (monday|tuesday|wednesday|thursday|friday|saturday|sunday)',
    ]

    @classmethod
    def extract(cls, content: str) -> list[TodoItem]:
        """Extract todo items from content."""
        items = []
        lines = content.split('\n')

        for line in lines:
            line = line.strip()
            if not line:
                continue

            # Skip headers and metadata
            if line.startswith('#') or line.startswith('---') or ':' in line[:20] and len(line) < 30:
                continue

            # Check if it looks like a todo item
            is_todo = (
                line.startswith(('-', '*', '•', '☐', '□', '[ ]', '[x]', '[X]')) or
                re.match(r'^\d+[.)]\s', line) or
                any(word in line.lower() for word in ['todo', 'task', 'need to', 'must', 'should'])
            )

            if is_todo or len(line) > 10:  # Include substantial lines
                # Clean the line
                text = re.sub(r'^[-*•☐□\[\]xX\d.)\s]+', '', line).strip()
                if len(text) < 5:
                    continue

                # Detect priority
                priority = "normal"
                for prio, pattern in cls.PRIORITY_PATTERNS.items():
                    if re.search(pattern, text, re.I):
                        priority = prio
                        break

                # Detect category
                category = "general"
                for cat, pattern in cls.CATEGORY_PATTERNS.items():
                    if re.search(pattern, text, re.I):
                        category = cat
                        break

                # Detect due date
                due_date = None
                for pattern in cls.DATE_PATTERNS:
                    match = re.search(pattern, text, re.I)
                    if match:
                        due_date = match.group(1)
                        break

                # Check if completed
                completed = bool(re.match(r'^\s*\[x\]', line, re.I))

                items.append(TodoItem(
                    text=text,
                    priority=priority,
                    category=category,
                    due_date=due_date,
                    completed=completed
                ))

        return items

    @classmethod
    def generate_organized_note(cls, items: list[TodoItem], source_file: str) -> str:
        """Generate an organized Obsidian note from todo items."""
        import yaml

        now = utcnow()

        # Group by category
        by_category: dict[str, list[TodoItem]] = {}
        for item in items:
            if item.category not in by_category:
                by_category[item.category] = []
            by_category[item.category].append(item)

        # Sort within categories by priority
        priority_order = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
        for cat in by_category:
            by_category[cat].sort(key=lambda x: priority_order.get(x.priority, 2))

        # Count stats
        total = len(items)
        completed = sum(1 for i in items if i.completed)
        urgent = sum(1 for i in items if i.priority == "urgent")
        high = sum(1 for i in items if i.priority == "high")
        with_dates = sum(1 for i in items if i.due_date)

        # Build frontmatter
        frontmatter = {
            "title": f"Processed: {Path(source_file).name}",
            "created": now.isoformat(),
            "updated": now.isoformat(),
            "tags": ["todo", "processed", "auto-organized"],
            "source_file": source_file,
            "stats": {
                "total_items": total,
                "completed": completed,
                "pending": total - completed,
                "urgent": urgent,
                "high_priority": high,
                "with_due_dates": with_dates,
                "categories": list(by_category.keys())
            }
        }

        yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)

        # Build content
        content = f"""---
{yaml_str}---

# ✅ Organized Todo List

> Auto-processed from `{Path(source_file).name}` on {now.strftime('%Y-%m-%d %H:%M')}

## 📊 Summary

| Metric | Value |
|--------|-------|
| **Total Items** | {total} |
| **Completed** | {completed} ({completed/max(total,1)*100:.0f}%) |
| **Pending** | {total - completed} |
| **Urgent** | {'🔴 ' + str(urgent) if urgent else '0'} |
| **High Priority** | {'🟠 ' + str(high) if high else '0'} |
| **With Due Dates** | {with_dates} |

---

"""
        # Add items by category
        category_emoji = {
            "work": "💼",
            "personal": "🏠",
            "shopping": "🛒",
            "finance": "💰",
            "learning": "📚",
            "general": "📋"
        }

        priority_emoji = {
            "urgent": "🔴",
            "high": "🟠",
            "normal": "🟡",
            "low": "🟢"
        }

        for category in ["urgent", "work", "personal", "finance", "shopping", "learning", "general"]:
            if category == "urgent":
                # Special section for urgent items
                urgent_items = [i for i in items if i.priority == "urgent" and not i.completed]
                if urgent_items:
                    content += "## 🚨 URGENT\n\n"
                    for item in urgent_items:
                        checkbox = "[x]" if item.completed else "[ ]"
                        due = f" (due: {item.due_date})" if item.due_date else ""
                        content += f"- {checkbox} **{item.text}**{due}\n"
                    content += "\n---\n\n"
            elif category in by_category:
                emoji = category_emoji.get(category, "📋")
                content += f"## {emoji} {category.title()}\n\n"

                for item in by_category[category]:
                    if item.priority == "urgent":
                        continue  # Already shown above
                    checkbox = "[x]" if item.completed else "[ ]"
                    prio_mark = priority_emoji.get(item.priority, "")
                    due = f" _(due: {item.due_date})_" if item.due_date else ""
                    content += f"- {checkbox} {prio_mark} {item.text}{due}\n"

                content += "\n"

        # Add notes section
        content += """---

## 📝 Notes

_Add your notes here..._

---

## 🔄 Processing Log

| Step | Status | Time |
|------|--------|------|
"""
        return content


# =============================================================================
# Demo Orchestrator
# =============================================================================

class DemoOrchestrator:
    """Orchestrates the end-to-end demo."""

    def __init__(
        self,
        base_path: str = "demo_workspace",
        require_approval: bool = False,
        approval_timeout: int = 30
    ):
        self.base_path = Path(base_path)
        self.watched_dir = self.base_path / "watched"
        self.vault_path = self.base_path / "vault"
        self.processed_dir = self.vault_path / "processed"
        self.require_approval = require_approval
        self.approval_timeout = approval_timeout

        # Processing log for the output file
        self._processing_log: list[tuple[str, str, str]] = []

        # Components (initialized in setup)
        self.watcher = None
        self.agent = None
        self.queue = None
        self.file_editor = None
        self.executor = None

    def setup(self):
        """Initialize all components."""
        log("=" * 50)
        log("🚀 DEMO SETUP")
        log("=" * 50)

        # Clean up previous run
        if self.base_path.exists():
            shutil.rmtree(self.base_path)

        # Create directories
        self.watched_dir.mkdir(parents=True)
        self.vault_path.mkdir(parents=True)
        self.processed_dir.mkdir(parents=True)

        log(f"📁 Created workspace: {self.base_path}")
        log(f"   Watched: {self.watched_dir}", 1)
        log(f"   Vault: {self.vault_path}", 1)
        log(f"   Processed: {self.processed_dir}", 1)

        # Import components
        from filesystem_watcher import FileSystemWatcher, SQLiteEventQueue
        from mcp_tools import FileEditor
        from safety_layers import SafeExecutor
        from autonomous_agent import AutonomousAgent

        # Initialize components
        self.queue = SQLiteEventQueue(str(self.base_path / "events.db"))
        log("✓ SQLite event queue initialized")

        self.file_editor = FileEditor(self.vault_path)
        log("✓ FileEditor initialized")

        self.executor = SafeExecutor(
            vault_path=self.vault_path,
            timeout=30.0,
            max_retries=3,
            dashboard_interval=30.0
        )
        self.executor.start()
        log("✓ SafeExecutor initialized (with dashboard)")

        self.watcher = FileSystemWatcher(
            watch_dir=self.watched_dir,
            queue=self.queue,
            extensions=[".txt", ".md"],
            rate_limit=2.0,
            poll_interval=0.5
        )
        log("✓ FileSystemWatcher initialized")

        self.agent = AutonomousAgent(
            name="TodoAgent",
            db_path=str(self.base_path / "agent.db"),
            log_dir=str(self.vault_path / "logs"),
            poll_interval=1.0
        )
        log("✓ AutonomousAgent initialized")

        log("")

    def create_test_file(self) -> Path:
        """Create the test todo.txt file."""
        log("=" * 50)
        log("📝 CREATING TEST FILE")
        log("=" * 50)

        todo_content = """# My Todo List
Created: 2024-01-15

## Work Tasks
- [ ] URGENT: Finish quarterly report by Friday
- [ ] Review pull requests from the team
- [ ] Schedule meeting with client for next week
- [ ] Important: Update project documentation
- [x] Send invoice to accounting

## Personal
- [ ] Buy groceries (milk, eggs, bread)
- [ ] Call doctor to schedule appointment
- [ ] Pay electricity bill by 1/20
- [ ] Maybe: Start reading that new book

## Learning
- [ ] Complete Python course module 5
- [ ] Study for certification exam - deadline next month
- [ ] Read documentation for new framework

## Shopping
- [ ] Order new headphones
- [ ] Buy birthday gift for mom

## Notes
Remember to check email daily!
"""

        todo_file = self.watched_dir / "todo.txt"
        todo_file.write_text(todo_content, encoding="utf-8")

        log(f"📄 Created: {todo_file}")
        log(f"   Size: {todo_file.stat().st_size} bytes", 1)
        log("   Content preview:", 1)
        for line in todo_content.split('\n')[:5]:
            log(f"   | {line}", 2)
        log("   | ...", 2)
        log("")

        self._log_step("File Created", "✅", "todo.txt dropped in watched folder")

        return todo_file

    def _log_step(self, step: str, status: str, time_str: str | None = None):
        """Add a step to the processing log."""
        self._processing_log.append((step, status, time_str or timestamp()))

    def run_demo(self, auto_approve: bool = True):
        """Run the complete demo flow."""
        from approval_workflow import ApprovalManager, ApprovalPolicy, ApprovalStatus

        log("=" * 50)
        log("▶️  STARTING DEMO FLOW")
        log("=" * 50)
        log("")

        # Step 1: Start watcher
        log("STEP 1: Starting file watcher...")
        self.watcher.start()
        self._log_step("Watcher Started", "✅")
        log(f"✓ Watcher is monitoring: {self.watched_dir}")
        log("")

        # Step 2: Create the test file
        log("STEP 2: Dropping todo.txt...")
        todo_file = self.create_test_file()
        time.sleep(1)  # Wait for watcher to detect

        # Step 3: Check queue for event
        log("STEP 3: Checking for detected event...")
        events = self.queue.pop(limit=1)

        if not events:
            log("❌ No event detected! Waiting longer...")
            time.sleep(2)
            events = self.queue.pop(limit=1)

        if events:
            event = events[0]
            log("✓ Event detected!")
            log(f"   ID: {event['id']}", 1)
            log(f"   Type: {event['type']}", 1)
            log(f"   Source: {event['source']}", 1)
            self._log_step("File Detected", "✅")
            self.queue.ack(event['id'])
        else:
            log("❌ Failed to detect event")
            return
        log("")

        # Step 4: Extract todo items
        log("STEP 4: Extracting todo items...")
        content = todo_file.read_text(encoding="utf-8")
        items = TodoExtractor.extract(content)
        log(f"✓ Extracted {len(items)} items:")
        
        # Show breakdown
        by_priority = {}
        by_category = {}
        for item in items:
            by_priority[item.priority] = by_priority.get(item.priority, 0) + 1
            by_category[item.category] = by_category.get(item.category, 0) + 1

        log(f"   By priority: {by_priority}", 1)
        log(f"   By category: {by_category}", 1)
        self._log_step("Items Extracted", "✅", f"{len(items)} items found")
        log("")

        # Step 5: Request approval (if enabled)
        if self.require_approval:
            log("STEP 5: Requesting approval...")
            approval_mgr = ApprovalManager(
                vault_path=self.vault_path,
                policy=ApprovalPolicy.strict(),
                default_timeout=self.approval_timeout
            )

            # Create approval request
            from approval_workflow import ApprovalRequest, ApprovalUrgency
            import uuid

            request_id = f"apr-{uuid.uuid4().hex[:8]}"
            approval_file = approval_mgr.pending_dir / f"{request_id}.md"

            log(f"   Approval file: {approval_file}", 1)

            if auto_approve:
                log("   (Auto-approving for demo...)", 1)
                # Create and immediately approve
                request = ApprovalRequest(
                    request_id=request_id,
                    action_type="process_todo",
                    description=f"Process {len(items)} todo items from todo.txt",
                    context={"items": len(items), "categories": list(by_category.keys())},
                    urgency=ApprovalUrgency.NORMAL,
                    timeout_seconds=self.approval_timeout
                )
                approval_mgr._create_approval_file(request)

                # Auto-approve through the manager so the request is
                # resolved and moved to approval/approved/ like a human approval
                request.status = ApprovalStatus.APPROVED
                request.approved_by = "auto-demo"
                request.resolved_at = utcnow().isoformat()
                approval_mgr._move_approval_file(request, approval_mgr.approved_dir)
                approval_file = approval_mgr.approved_dir / f"{request_id}.md"

                log("   ✓ Auto-approved", 1)
                self._log_step("Approval Requested", "✅", "Auto-approved")
            else:
                log("   ⏳ Waiting for manual approval...", 1)
                log(f"   Edit: {approval_file}", 1)
                log("   Set 'approved: true' in frontmatter", 1)
                # Would wait here for real approval
                self._log_step("Approval Requested", "⏳", "Waiting...")
        else:
            log("STEP 5: Skipping approval (disabled)")
            self._log_step("Approval", "⏭️", "Skipped (disabled)")
        log("")

        # Step 6: Generate organized note
        log("STEP 6: Generating organized note...")
        organized_content = TodoExtractor.generate_organized_note(
            items,
            str(todo_file)
        )

        # Add processing log to the content
        log_table = ""
        for step, status, ts in self._processing_log:
            log_table += f"| {step} | {status} | {ts} |\n"
        organized_content += log_table

        # Write to processed folder
        output_file = self.processed_dir / "todo_organized.md"
        output_file.write_text(organized_content, encoding="utf-8")

        log(f"✓ Created organized note: {output_file}")
        log(f"   Size: {output_file.stat().st_size} bytes", 1)
        self._log_step("Note Created", "✅")
        log("")

        # Step 7: Verify output
        log("STEP 7: Verifying output...")
        
        checks = [
            ("File exists", output_file.exists()),
            ("Has frontmatter", organized_content.startswith("---")),
            ("Has summary table", "| **Total Items**" in organized_content),
            ("Has categories", "## 💼 Work" in organized_content or "## 🏠 Personal" in organized_content),
            ("Has processing log", "Processing Log" in organized_content),
        ]

        all_passed = True
        for check_name, passed in checks:
            status = "✓" if passed else "✗"
            log(f"   {status} {check_name}", 1)
            if not passed:
                all_passed = False

        if all_passed:
            self._log_step("Verification", "✅", "All checks passed")
        else:
            self._log_step("Verification", "⚠️", "Some checks failed")
        log("")

        # Step 8: Update dashboard
        log("STEP 8: Updating status dashboard...")
        self.executor.dashboard.update_metric("files_processed", 1)
        self.executor.dashboard.update_metric("items_extracted", len(items))
        self.executor.dashboard.update_metric("last_file", "todo.txt")
        self.executor.dashboard.record_event("demo_complete", {
            "file": "todo.txt",
            "items": len(items),
            "output": str(output_file)
        })
        self.executor.dashboard.force_update()
        log(f"✓ Dashboard updated: {self.executor.dashboard.status_file}")
        self._log_step("Dashboard Updated", "✅")
        log("")

        # Final summary
        log("=" * 50)
        log("✅ DEMO COMPLETE")
        log("=" * 50)
        log("")
        log("📊 Results:")
        log(f"   Input: {todo_file}", 1)
        log(f"   Output: {output_file}", 1)
        log(f"   Items processed: {len(items)}", 1)
        log(f"   Dashboard: {self.executor.dashboard.status_file}", 1)
        log("")

        return output_file

    def show_output(self, output_file: Path):
        """Display the generated output."""
        log("=" * 50)
        log("📄 GENERATED OUTPUT")
        log("=" * 50)
        log("")

        content = output_file.read_text(encoding="utf-8")
        print(content)

    def show_structure(self):
        """Show the final directory structure."""
        log("")
        log("=" * 50)
        log("📁 FINAL DIRECTORY STRUCTURE")
        log("=" * 50)

        def print_tree(path: Path, prefix: str = ""):
            items = sorted(path.iterdir(), key=lambda x: (x.is_file(), x.name))
            for i, item in enumerate(items):
                is_last = i == len(items) - 1
                current_prefix = "└── " if is_last else "├── "
                next_prefix = "    " if is_last else "│   "

                if item.is_dir():
                    print(f"{prefix}{current_prefix}📁 {item.name}/")
                    print_tree(item, prefix + next_prefix)
                else:
                    size = item.stat().st_size
                    print(f"{prefix}{current_prefix}📄 {item.name} ({size} bytes)")

        print(f"📁 {self.base_path}/")
        print_tree(self.base_path)

    def cleanup(self):
        """Clean up resources."""
        log("")
        log("🧹 Cleaning up...")

        if self.watcher:
            self.watcher.stop()
        if self.executor:
            self.executor.stop()

        log("✓ Done")


# =============================================================================
# Main
# =============================================================================

def main():
    print("\n" + "=" * 60)
    print("🤖 AUTONOMOUS AGENT END-TO-END DEMO")
    print("=" * 60)
    print()
    print("This demo shows the complete flow:")
    print("  1. Drop todo.txt in watched folder")
    print("  2. Agent detects the file")
    print("  3. Extracts and organizes todo items")
    print("  4. Creates structured Obsidian note")
    print("  5. Updates status dashboard")
    print()
    print("=" * 60)
    print()

    # Create and run demo
    demo = DemoOrchestrator(
        base_path="demo_workspace",
        require_approval=True,  # Enable approval step
        approval_timeout=30
    )

    try:
        demo.setup()
        output_file = demo.run_demo(auto_approve=True)
        demo.show_output(output_file)
        demo.show_structure()
    finally:
        demo.cleanup()

    print("\n" + "=" * 60)
    print("Demo files are in: demo_workspace/")
    print("Run with --keep to preserve files after demo")
    print("=" * 60)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import sys

    main()

    # Clean up unless --keep flag
    if "--keep" not in sys.argv:
        print("\nCleaning up demo files...")
        shutil.rmtree("demo_workspace", ignore_errors=True)
        Path("demo_workspace").exists() or print("✓ Cleaned up")
    else:
        print("\n✓ Demo files preserved in demo_workspace/")
