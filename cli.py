#!/usr/bin/env python3
"""
Autonomous Agent CLI

Command-line interface for managing the autonomous document processing agent.

Usage:
    python cli.py <command> [options]

Commands:
    start       Start the agent with file watching
    stop        Stop a running agent
    status      Show agent status and dashboard
    process     Process a single file manually
    watch       Watch a directory for changes
    approve     Manage approval requests
    logs        View agent logs
    errors      View and manage errors
    config      View/edit configuration
    demo        Run the end-to-end demo
"""

import argparse
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
import shutil


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# =============================================================================
# CLI Colors and Formatting
# =============================================================================

class Colors:
    """ANSI color codes for terminal output."""
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"
    
    BG_RED = "\033[41m"
    BG_GREEN = "\033[42m"
    BG_YELLOW = "\033[43m"
    BG_BLUE = "\033[44m"

    @classmethod
    def disable(cls):
        """Disable colors (for non-TTY output)."""
        for attr in dir(cls):
            if not attr.startswith('_') and attr.isupper():
                setattr(cls, attr, "")


# Disable colors if not a TTY
if not sys.stdout.isatty():
    Colors.disable()


def print_header(text: str):
    """Print a formatted header."""
    print(f"\n{Colors.BOLD}{Colors.CYAN}{'='*60}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}{text.center(60)}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}{'='*60}{Colors.RESET}\n")


def print_success(text: str):
    """Print success message."""
    print(f"{Colors.GREEN}✓{Colors.RESET} {text}")


def print_error(text: str):
    """Print error message."""
    print(f"{Colors.RED}✗{Colors.RESET} {text}", file=sys.stderr)


def print_warning(text: str):
    """Print warning message."""
    print(f"{Colors.YELLOW}⚠{Colors.RESET} {text}")


def print_info(text: str):
    """Print info message."""
    print(f"{Colors.BLUE}ℹ{Colors.RESET} {text}")


def print_table(headers: list[str], rows: list[list[str]], colors: list[str] | None = None):
    """Print a formatted table."""
    # Calculate column widths
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    
    # Print header
    header_row = " │ ".join(h.ljust(widths[i]) for i, h in enumerate(headers))
    print(f"{Colors.BOLD}{header_row}{Colors.RESET}")
    print("─" * (sum(widths) + 3 * (len(headers) - 1)))
    
    # Print rows
    for row in rows:
        cells = []
        for i, cell in enumerate(row):
            cell_str = str(cell).ljust(widths[i])
            if colors and i < len(colors) and colors[i]:
                cell_str = f"{colors[i]}{cell_str}{Colors.RESET}"
            cells.append(cell_str)
        print(" │ ".join(cells))


# =============================================================================
# Configuration
# =============================================================================

DEFAULT_CONFIG = {
    "vault_path": "agent_vault",
    "watched_dir": "watched",
    "db_path": "agent.db",
    "queue_db_path": "event_queue.db",
    "poll_interval": 5.0,
    "rate_limit": 1.0,
    "approval_required": True,
    "approval_timeout": 300,
    "execution_timeout": 30,
    "max_retries": 3,
    "dashboard_interval": 60,
    "log_level": "INFO"
}

CONFIG_FILE = Path("agent_config.json")


def load_config() -> dict:
    """Load configuration from file or return defaults."""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                config = json.load(f)
                return {**DEFAULT_CONFIG, **config}
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)


def save_config(config: dict):
    """Save configuration to file."""
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2)


# =============================================================================
# Command: start
# =============================================================================

def cmd_start(args):
    """Start the autonomous agent."""
    print_header("Starting Autonomous Agent")
    
    config = load_config()
    
    # Override with command line args
    if args.vault:
        config["vault_path"] = args.vault
    if args.watch:
        config["watched_dir"] = args.watch
    if args.no_approval:
        config["approval_required"] = False
    
    print_info(f"Vault: {config['vault_path']}")
    print_info(f"Watching: {config['watched_dir']}")
    print_info(f"Approval: {'Required' if config['approval_required'] else 'Disabled'}")
    print()
    
    # Create directories
    Path(config["vault_path"]).mkdir(parents=True, exist_ok=True)
    Path(config["watched_dir"]).mkdir(parents=True, exist_ok=True)
    
    # Import components
    try:
        from filesystem_watcher import FileSystemWatcher, SQLiteEventQueue
        from mcp_tools import FileEditor
        from safety_layers import SafeExecutor
        from autonomous_agent import AutonomousAgent, Event
        from task_decomposition import TaskDecompositionProcessor
        from approval_workflow import ApprovalPolicy, ApprovalAwareTaskExecutor
    except ImportError as e:
        print_error(f"Failed to import components: {e}")
        return 1
    
    # Initialize components
    print_info("Initializing components...")
    
    queue = SQLiteEventQueue(config["queue_db_path"])
    file_editor = FileEditor(config["vault_path"])
    
    executor = SafeExecutor(
        vault_path=config["vault_path"],
        timeout=config["execution_timeout"],
        max_retries=config["max_retries"],
        dashboard_interval=config["dashboard_interval"]
    )
    
    watcher = FileSystemWatcher(
        watch_dir=config["watched_dir"],
        queue=queue,
        extensions=[".txt", ".md"],
        rate_limit=config["rate_limit"],
        poll_interval=1.0
    )
    
    agent = AutonomousAgent(
        name="Agent",
        db_path=config["db_path"],
        log_dir=f"{config['vault_path']}/logs",
        poll_interval=config["poll_interval"]
    )
    
    # Register processor
    if config["approval_required"]:
        policy = ApprovalPolicy.strict()
        task_executor = ApprovalAwareTaskExecutor(
            file_editor=file_editor,
            vault_path=config["vault_path"],
            policy=policy,
            approval_timeout=config["approval_timeout"]
        )
        processor = TaskDecompositionProcessor(
            file_editor, config["vault_path"], task_engine=task_executor
        )
    else:
        processor = TaskDecompositionProcessor(file_editor, config["vault_path"])
    
    agent.register_processor(processor, priority=0)
    
    print_success("Components initialized")
    
    # Write PID file
    pid_file = Path(".agent.pid")
    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    
    # Signal handler for graceful shutdown
    running = True
    def signal_handler(sig, frame):
        nonlocal running
        print_warning("\nReceived shutdown signal...")
        running = False
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Start components
    print_info("Starting services...")
    watcher.start()
    executor.start()
    agent.run_async()
    
    print_success("Agent is running")
    print()
    print(f"  {Colors.DIM}Dashboard: {config['vault_path']}/status.md{Colors.RESET}")
    print(f"  {Colors.DIM}Logs: {config['vault_path']}/logs/{Colors.RESET}")
    print(f"  {Colors.DIM}Drop files in: {config['watched_dir']}/{Colors.RESET}")
    print()
    print(f"  {Colors.DIM}Press Ctrl+C to stop{Colors.RESET}")
    print()
    
    # Bridge queue to agent
    def queue_bridge():
        while running:
            try:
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
            except Exception:
                pass
            time.sleep(1.0)
    
    import threading
    bridge_thread = threading.Thread(target=queue_bridge, daemon=True)
    bridge_thread.start()
    
    # Main loop
    try:
        while running:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    
    # Shutdown
    print_info("Shutting down...")
    watcher.stop()
    agent.shutdown()
    executor.stop()
    pid_file.unlink(missing_ok=True)
    
    print_success("Agent stopped")
    return 0


# =============================================================================
# Command: stop
# =============================================================================

def cmd_stop(args):
    """Stop a running agent."""
    print_header("Stopping Agent")
    
    pid_file = Path(".agent.pid")
    if not pid_file.exists():
        print_warning("No running agent found")
        return 1
    
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
        os.kill(pid, signal.SIGTERM)
        print_success(f"Sent stop signal to agent (PID: {pid})")
        
        # Wait for shutdown
        for _ in range(10):
            try:
                os.kill(pid, 0)  # Check if process exists
                time.sleep(0.5)
            except OSError:
                break
        
        pid_file.unlink(missing_ok=True)
        print_success("Agent stopped")
        return 0
        
    except Exception as e:
        print_error(f"Failed to stop agent: {e}")
        pid_file.unlink(missing_ok=True)
        return 1


# =============================================================================
# Command: status
# =============================================================================

def cmd_status(args):
    """Show agent status."""
    print_header("Agent Status")
    
    config = load_config()
    vault_path = Path(args.vault or config["vault_path"])
    
    # Check if agent is running
    pid_file = Path(".agent.pid")
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            os.kill(pid, 0)
            print_success(f"Agent is {Colors.GREEN}RUNNING{Colors.RESET} (PID: {pid})")
        except OSError:
            print_warning(f"Agent is {Colors.YELLOW}STALE{Colors.RESET} (PID file exists but process not running)")
    else:
        print_info(f"Agent is {Colors.DIM}STOPPED{Colors.RESET}")
    
    print()
    
    # Show dashboard if exists
    status_file = vault_path / "status.md"
    if status_file.exists():
        print_info("Dashboard metrics:")
        
        content = status_file.read_text(encoding="utf-8")
        # Parse metrics from markdown table
        import re
        metrics_match = re.search(r'\| Metric \| Value \|.*?\n(.*?)\n---', content, re.DOTALL)
        if metrics_match:
            for line in metrics_match.group(1).strip().split('\n'):
                parts = line.split('|')
                if len(parts) >= 3:
                    name = parts[1].strip()
                    value = parts[2].strip().strip('`')
                    print(f"  {name}: {Colors.CYAN}{value}{Colors.RESET}")
        print()
    
    # Show queue status
    queue_db = Path(config["queue_db_path"])
    if queue_db.exists():
        try:
            from filesystem_watcher import SQLiteEventQueue
            queue = SQLiteEventQueue(str(queue_db))
            pending = queue.pending_count()
            print_info(f"Queue: {pending} pending events")
        except Exception:
            pass
    
    # Show pending approvals
    approval_dir = vault_path / "approval" / "pending"
    if approval_dir.exists():
        pending_approvals = list(approval_dir.glob("*.md"))
        if pending_approvals:
            print_warning(f"Pending approvals: {len(pending_approvals)}")
            for f in pending_approvals[:5]:
                print(f"  • {f.name}")
            if len(pending_approvals) > 5:
                print(f"  ... and {len(pending_approvals) - 5} more")
    
    # Show critical errors
    error_dir = vault_path / "errors" / "critical"
    if error_dir.exists():
        critical_errors = list(error_dir.glob("*.md"))
        if critical_errors:
            print_error(f"Critical errors: {len(critical_errors)} unacknowledged")
            for f in critical_errors[:3]:
                print(f"  • {f.name}")
    
    return 0


# =============================================================================
# Command: process
# =============================================================================

def cmd_process(args):
    """Process a single file manually."""
    print_header("Processing File")
    
    filepath = Path(args.file)
    if not filepath.exists():
        print_error(f"File not found: {filepath}")
        return 1
    
    config = load_config()
    vault_path = args.vault or config["vault_path"]
    
    print_info(f"Input: {filepath}")
    print_info(f"Output: {vault_path}/")
    print()
    
    # Read file
    content = filepath.read_text(encoding="utf-8")
    print_info(f"Size: {len(content)} bytes, {len(content.split())} words")
    
    # Import and process
    try:
        from mcp_tools import FileEditor
        from task_decomposition import DocumentProcessingTask, DocumentContext
        
        file_editor = FileEditor(vault_path)
        task_engine = DocumentProcessingTask(file_editor, vault_path)
        
        # Create event data
        event_data = {
            "filename": filepath.name,
            "path": str(filepath),
            "content_sample": content[:5000],
            "size_bytes": len(content),
            "file_hash": str(hash(content))[:12]
        }
        
        # Extract context
        context = DocumentContext.from_event_data(event_data)
        print_info(f"Detected type: {context.detected_type}")
        print_info(f"Importance: {context.importance_score:.0%}")
        
        # Create and execute task
        task = task_engine.create_task(event_data)
        
        if args.dry_run:
            print_warning("Dry run - not executing")
            action, rule_id, reason = task_engine.reasoning_engine.decide(context)
            print_info(f"Would execute: {action.value}")
            print_info(f"Rule: {rule_id} - {reason}")
            return 0
        
        print()
        print_info("Executing task...")
        task = task_engine.execute_task(task)
        
        # Show results
        print()
        for st in task.subtasks:
            if st.status.value == "completed":
                print_success(f"{st.name}")
            elif st.status.value == "skipped":
                print_info(f"{st.name} (skipped)")
            else:
                print_error(f"{st.name}: {st.error or st.status.value}")
        
        print()
        if task.context.get("output_path"):
            print_success(f"Output: {vault_path}/{task.context['output_path']}")
        
        return 0 if task.status.value == "completed" else 1
        
    except Exception as e:
        print_error(f"Processing failed: {e}")
        return 1


# =============================================================================
# Command: watch
# =============================================================================

def cmd_watch(args):
    """Watch a directory for changes."""
    print_header("Watching Directory")
    
    watch_dir = Path(args.directory)
    watch_dir.mkdir(parents=True, exist_ok=True)
    
    print_info(f"Watching: {watch_dir.absolute()}")
    print_info(f"Extensions: {', '.join(args.extensions)}")
    print()
    print(f"  {Colors.DIM}Press Ctrl+C to stop{Colors.RESET}")
    print()
    
    try:
        from filesystem_watcher import FileSystemWatcher, SQLiteEventQueue
        
        queue = SQLiteEventQueue(":memory:")
        watcher = FileSystemWatcher(
            watch_dir=watch_dir,
            queue=queue,
            extensions=args.extensions,
            rate_limit=1.0,
            poll_interval=0.5
        )
        
        def on_event(evt):
            ts = evt.timestamp.strftime("%H:%M:%S")
            print(f"[{ts}] {Colors.CYAN}{evt.event_type}{Colors.RESET}: {evt.path.name}")
        
        watcher.on_event(on_event)
        watcher.start()
        
        while True:
            time.sleep(0.5)
            
    except KeyboardInterrupt:
        print()
        print_info("Stopped watching")
        return 0


# =============================================================================
# Command: approve
# =============================================================================

def cmd_approve(args):
    """Manage approval requests."""
    config = load_config()
    vault_path = Path(args.vault or config["vault_path"])
    approval_dir = vault_path / "approval"
    
    if args.list:
        print_header("Pending Approvals")
        
        pending_dir = approval_dir / "pending"
        if not pending_dir.exists():
            print_info("No pending approvals")
            return 0
        
        pending = list(pending_dir.glob("*.md"))
        if not pending:
            print_info("No pending approvals")
            return 0
        
        rows = []
        for f in pending:
            import yaml
            content = f.read_text(encoding="utf-8")
            match = __import__('re').match(r'^---\s*\n(.*?)\n---', content, __import__('re').DOTALL)
            if match:
                fm = yaml.safe_load(match.group(1)) or {}
                rows.append([
                    fm.get("request_id", f.stem),
                    fm.get("action_type", "unknown"),
                    fm.get("urgency", "normal"),
                    fm.get("created_at", "")[:19]
                ])
        
        print_table(
            ["ID", "Action", "Urgency", "Created"],
            rows
        )
        return 0
    
    if args.approve_id:
        # Approve specific request
        pending_file = approval_dir / "pending" / f"{args.approve_id}.md"
        if not pending_file.exists():
            print_error(f"Request not found: {args.approve_id}")
            return 1
        
        import yaml
        content = pending_file.read_text(encoding="utf-8")
        content = content.replace("approved: null", "approved: true")
        content = content.replace("approved: false", "approved: true")
        
        # Move to approved
        approved_dir = approval_dir / "approved"
        approved_dir.mkdir(parents=True, exist_ok=True)
        (approved_dir / pending_file.name).write_text(content, encoding="utf-8")
        pending_file.unlink()
        
        print_success(f"Approved: {args.approve_id}")
        return 0
    
    if args.reject_id:
        # Reject specific request
        pending_file = approval_dir / "pending" / f"{args.reject_id}.md"
        if not pending_file.exists():
            print_error(f"Request not found: {args.reject_id}")
            return 1
        
        content = pending_file.read_text(encoding="utf-8")
        content = content.replace("approved: null", "approved: false")
        content = content.replace("approved: true", "approved: false")
        
        # Move to rejected
        rejected_dir = approval_dir / "rejected"
        rejected_dir.mkdir(parents=True, exist_ok=True)
        (rejected_dir / pending_file.name).write_text(content, encoding="utf-8")
        pending_file.unlink()
        
        print_success(f"Rejected: {args.reject_id}")
        return 0
    
    # Default: show list
    args.list = True
    return cmd_approve(args)


# =============================================================================
# Command: logs
# =============================================================================

def cmd_logs(args):
    """View agent logs."""
    config = load_config()
    vault_path = Path(args.vault or config["vault_path"])
    logs_dir = vault_path / "logs"
    
    if args.list:
        print_header("Available Logs")
        
        if not logs_dir.exists():
            print_info("No logs found")
            return 0
        
        logs = sorted(logs_dir.glob("*.md"), reverse=True)
        for log_file in logs[:10]:
            size = log_file.stat().st_size
            print(f"  {log_file.name} ({size} bytes)")
        
        return 0
    
    # Show latest log or specific file
    if args.file:
        log_file = logs_dir / args.file
    else:
        # Find latest
        logs = sorted(logs_dir.glob("*.md"), reverse=True)
        if not logs:
            print_info("No logs found")
            return 0
        log_file = logs[0]
    
    if not log_file.exists():
        print_error(f"Log file not found: {log_file}")
        return 1
    
    print_header(f"Log: {log_file.name}")
    
    content = log_file.read_text(encoding="utf-8")
    
    if args.tail:
        # Show last N lines
        lines = content.split('\n')
        print('\n'.join(lines[-args.tail:]))
    else:
        print(content)
    
    return 0


# =============================================================================
# Command: errors
# =============================================================================

def cmd_errors(args):
    """View and manage errors."""
    config = load_config()
    vault_path = Path(args.vault or config["vault_path"])
    errors_dir = vault_path / "errors"
    
    if args.list or not (args.ack or args.show):
        print_header("Errors")
        
        critical_dir = errors_dir / "critical"
        if critical_dir.exists():
            critical = list(critical_dir.glob("*.md"))
            if critical:
                print_error(f"Critical ({len(critical)} unacknowledged):")
                for f in critical:
                    print(f"  {Colors.RED}•{Colors.RESET} {f.stem}")
                print()
        
        # Show today's error log
        today = utcnow().strftime("%Y-%m-%d")
        error_log = errors_dir / f"{today}-errors.md"
        if error_log.exists():
            print_info(f"Today's errors: {error_log.name}")
        
        return 0
    
    if args.ack:
        # Acknowledge an error
        error_file = errors_dir / "critical" / f"{args.ack}.md"
        if not error_file.exists():
            print_error(f"Error not found: {args.ack}")
            return 1
        
        archive_dir = errors_dir / "archive"
        archive_dir.mkdir(parents=True, exist_ok=True)
        
        content = error_file.read_text(encoding="utf-8")
        content = content.replace("acknowledged: false", f"acknowledged: true\nacknowledged_at: {utcnow().isoformat()}")
        
        (archive_dir / error_file.name).write_text(content, encoding="utf-8")
        error_file.unlink()
        
        print_success(f"Acknowledged: {args.ack}")
        return 0
    
    if args.show:
        # Show specific error
        error_file = errors_dir / "critical" / f"{args.show}.md"
        if not error_file.exists():
            error_file = errors_dir / "archive" / f"{args.show}.md"
        
        if not error_file.exists():
            print_error(f"Error not found: {args.show}")
            return 1
        
        print(error_file.read_text(encoding="utf-8"))
        return 0
    
    return 0


# =============================================================================
# Command: config
# =============================================================================

def cmd_config(args):
    """View or edit configuration."""
    config = load_config()
    
    if args.list:
        print_header("Configuration")
        
        rows = [[k, str(v), "(default)" if v == DEFAULT_CONFIG.get(k) else ""] 
                for k, v in config.items()]
        print_table(["Setting", "Value", ""], rows)
        
        print()
        print(f"  {Colors.DIM}Config file: {CONFIG_FILE}{Colors.RESET}")
        return 0
    
    if args.set:
        key, value = args.set.split('=', 1)
        if key not in DEFAULT_CONFIG:
            print_error(f"Unknown setting: {key}")
            return 1
        
        # Convert value to appropriate type
        default_type = type(DEFAULT_CONFIG[key])
        if default_type == bool:
            value = value.lower() in ('true', '1', 'yes')
        elif default_type == int:
            value = int(value)
        elif default_type == float:
            value = float(value)
        
        config[key] = value
        save_config(config)
        print_success(f"Set {key} = {value}")
        return 0
    
    if args.reset:
        if CONFIG_FILE.exists():
            CONFIG_FILE.unlink()
        print_success("Configuration reset to defaults")
        return 0
    
    # Default: list
    args.list = True
    return cmd_config(args)


# =============================================================================
# Command: demo
# =============================================================================

def cmd_demo(args):
    """Run the end-to-end demo."""
    print_header("Running Demo")
    
    try:
        from demo_e2e import DemoOrchestrator
        
        demo = DemoOrchestrator(
            base_path=args.path or "demo_workspace",
            require_approval=not args.no_approval,
            approval_timeout=30
        )
        
        try:
            demo.setup()
            output_file = demo.run_demo(auto_approve=args.auto_approve)
            
            if args.show_output:
                demo.show_output(output_file)
            
            demo.show_structure()
            
        finally:
            demo.cleanup()
            
            if not args.keep:
                print()
                print_info("Cleaning up demo files...")
                shutil.rmtree(demo.base_path, ignore_errors=True)
        
        return 0
        
    except ImportError as e:
        print_error(f"Demo module not found: {e}")
        return 1


# =============================================================================
# Main CLI
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        prog="agent",
        description="Autonomous Document Processing Agent CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s start                    Start the agent
  %(prog)s start --no-approval      Start without approval workflow
  %(prog)s status                   Show agent status
  %(prog)s process file.txt         Process a single file
  %(prog)s watch ./documents        Watch a directory
  %(prog)s approve --list           List pending approvals
  %(prog)s approve --approve apr-123  Approve a request
  %(prog)s logs --tail 50           Show last 50 log lines
  %(prog)s demo                     Run end-to-end demo
        """
    )
    
    parser.add_argument("--version", action="version", version="%(prog)s 1.0.0")
    
    subparsers = parser.add_subparsers(dest="command", help="Available commands")
    
    # start
    p_start = subparsers.add_parser("start", help="Start the agent")
    p_start.add_argument("--vault", "-v", help="Vault directory path")
    p_start.add_argument("--watch", "-w", help="Directory to watch")
    p_start.add_argument("--no-approval", action="store_true", help="Disable approval workflow")
    p_start.set_defaults(func=cmd_start)
    
    # stop
    p_stop = subparsers.add_parser("stop", help="Stop the agent")
    p_stop.set_defaults(func=cmd_stop)
    
    # status
    p_status = subparsers.add_parser("status", help="Show agent status")
    p_status.add_argument("--vault", "-v", help="Vault directory path")
    p_status.set_defaults(func=cmd_status)
    
    # process
    p_process = subparsers.add_parser("process", help="Process a single file")
    p_process.add_argument("file", help="File to process")
    p_process.add_argument("--vault", "-v", help="Output vault directory")
    p_process.add_argument("--dry-run", "-n", action="store_true", help="Show what would be done")
    p_process.set_defaults(func=cmd_process)
    
    # watch
    p_watch = subparsers.add_parser("watch", help="Watch a directory")
    p_watch.add_argument("directory", help="Directory to watch")
    p_watch.add_argument("--extensions", "-e", nargs="+", default=[".txt", ".md"], help="File extensions to watch")
    p_watch.set_defaults(func=cmd_watch)
    
    # approve
    p_approve = subparsers.add_parser("approve", help="Manage approval requests")
    p_approve.add_argument("--list", "-l", action="store_true", help="List pending approvals")
    p_approve.add_argument("--approve", dest="approve_id", metavar="ID", help="Approve a request")
    p_approve.add_argument("--reject", dest="reject_id", metavar="ID", help="Reject a request")
    p_approve.add_argument("--vault", "-v", help="Vault directory path")
    p_approve.set_defaults(func=cmd_approve)
    
    # logs
    p_logs = subparsers.add_parser("logs", help="View agent logs")
    p_logs.add_argument("--list", "-l", action="store_true", help="List available logs")
    p_logs.add_argument("--file", "-f", help="Specific log file to view")
    p_logs.add_argument("--tail", "-n", type=int, metavar="N", help="Show last N lines")
    p_logs.add_argument("--vault", "-v", help="Vault directory path")
    p_logs.set_defaults(func=cmd_logs)
    
    # errors
    p_errors = subparsers.add_parser("errors", help="View and manage errors")
    p_errors.add_argument("--list", "-l", action="store_true", help="List errors")
    p_errors.add_argument("--show", "-s", metavar="ID", help="Show error details")
    p_errors.add_argument("--ack", "-a", metavar="ID", help="Acknowledge an error")
    p_errors.add_argument("--vault", "-v", help="Vault directory path")
    p_errors.set_defaults(func=cmd_errors)
    
    # config
    p_config = subparsers.add_parser("config", help="View/edit configuration")
    p_config.add_argument("--list", "-l", action="store_true", help="List all settings")
    p_config.add_argument("--set", "-s", metavar="KEY=VALUE", help="Set a configuration value")
    p_config.add_argument("--reset", action="store_true", help="Reset to defaults")
    p_config.set_defaults(func=cmd_config)
    
    # demo
    p_demo = subparsers.add_parser("demo", help="Run end-to-end demo")
    p_demo.add_argument("--path", "-p", help="Demo workspace path")
    p_demo.add_argument("--no-approval", action="store_true", help="Skip approval step")
    p_demo.add_argument("--auto-approve", action="store_true", default=True, help="Auto-approve for demo")
    p_demo.add_argument("--show-output", action="store_true", help="Show generated output")
    p_demo.add_argument("--keep", action="store_true", help="Keep demo files after completion")
    p_demo.set_defaults(func=cmd_demo)
    
    # Parse and execute
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        return 0
    
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print()
        return 130
    except Exception as e:
        print_error(f"Error: {e}")
        if os.environ.get("DEBUG"):
            import traceback
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
