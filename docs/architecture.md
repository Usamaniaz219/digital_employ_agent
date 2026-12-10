# Architecture and reference

This document describes each component, the decision rules, the approval policies and the
configuration options. For an overview and quick start, see the [README](../README.md).

## Components

| Module | Responsibility |
|--------|----------------|
| `autonomous_agent.py` | `AutonomousAgent` main loop (poll → process → act → update state), the `Event` model, pluggable `EventProcessor`s and the SQLite-backed `StateManager` |
| `filesystem_watcher.py` | `FileSystemWatcher` (polling, MD5 change detection, token-bucket rate limiting) and `SQLiteEventQueue` |
| `task_decomposition.py` | `DocumentProcessingTask` (subtasks), document analysis into a `DocumentContext`, and the `ReasoningEngine` |
| `approval_workflow.py` | `ApprovalManager` (file-based requests), `ApprovalPolicy` and `ApprovalAwareTaskExecutor` |
| `safety_layers.py` | Schema validation, `with_timeout`, `with_retry`, `ErrorNotifier`, `StatusDashboard` and `SafeExecutor`, which combines them |
| `mcp_tools.py` | Tool interface (name, parameter schema, `execute`) and the `FileEditor` tool for reading, appending and creating notes inside the vault |
| `obsidian_memory.py` | Vault layout for long-term memory (facts, preferences, rules), tasks and logs |
| `cli.py` | Command-line entry point |

## Processing a document

Each event becomes a task with these subtasks:

| Subtask | What happens |
|---------|--------------|
| Detect | Confirm the file exists and read a content sample |
| Extract | Build a `DocumentContext`: type, word and line counts, keywords, importance score, flags for dates, numbers, code, URLs and emails |
| Decide | Evaluate rules in order; the first match sets the action, rule ID and reason |
| Approve | Only when an approval policy is active (`agent start` with approval on) |
| Execute | Write the output note through `FileEditor` |
| Verify | Check the note exists and has frontmatter and content |

## Decision rules

Rules are evaluated top to bottom. The first rule whose condition holds decides the action.

| Rule ID | Condition | Action |
|---------|-----------|--------|
| `ignore_tiny_files` | fewer than 10 words | `ignore` |
| `ignore_config_files` | detected type is config | `ignore` |
| `flag_log_files` | detected type is log | `flag_review` |
| `summarize_meetings` | detected type is meeting | `summarize` |
| `summarize_research` | detected type is research | `summarize` |
| `summarize_important` | importance ≥ 70% | `summarize` |
| `default_summarize` | 50 words or more | `summarize` |
| `fallback_categorize` | always | `categorize` |

To replace the rules, edit the engine on a task engine:

```python
from task_decomposition import ActionType, DocumentProcessingTask

engine = DocumentProcessingTask(file_editor, "agent_vault").reasoning_engine
engine.clear_rules()
engine.add_rule(
    rule_id="urgent_emails",
    condition=lambda ctx: "urgent" in ctx.content_sample.lower() and ctx.has_emails,
    action=ActionType.FLAG_REVIEW,
    reason="Urgent email detected",
)
engine.add_rule("default", lambda ctx: True, ActionType.CATEGORIZE, "Default action")
```

## Approval workflow

When approval is required, the agent writes `approval/pending/<request-id>.md`. The request
shows the document, the proposed action, the rule that chose it and a content preview. To
answer, either run `python cli.py approve --approve <id>` (or `--reject <id>`), or edit the
frontmatter directly:

```yaml
approved: true            # or false
rejection_reason: "..."   # optional, when rejecting
```

The agent polls the file every 2 seconds, then moves it to `approval/approved/` or
`approval/rejected/`. A request that is not answered within `approval_timeout` seconds is
treated as rejected.

| Policy | Requires approval for |
|--------|-----------------------|
| `strict` | Every action (used by `agent start`) |
| `moderate` | Every action except `ignore` |
| `relaxed` | `flag_review`, and other actions only on documents with importance ≥ 80%; never `ignore` or `categorize` |
| `autonomous` | Nothing |

## Safety layers

- **Validation.** Each action type has a schema (required fields, types, enums, length
  limits). Paths are checked against forbidden patterns such as `.env`, `.ssh` and `.git/`.
- **Vault confinement.** `FileEditor` resolves every path and rejects anything outside the
  vault, including absolute paths and `..` traversal.
- **Timeout.** Actions that run longer than `execution_timeout` raise `ExecutionTimeoutError`.
- **Retry.** Failed actions are retried with exponential backoff, up to `max_retries` times.
- **Error reporting.** Critical failures are written to `errors/critical/` as notes; they can
  be listed and acknowledged with `python cli.py errors`.
- **Dashboard.** `status.md` is refreshed every `dashboard_interval` seconds with queue size,
  processed counts and recent errors.

## Vault layout

```text
agent_vault/
├── summaries/            # notes for summarized documents
├── categories/<name>/    # categorized documents
├── flagged/              # documents flagged for review
├── approval/
│   ├── pending/
│   ├── approved/
│   └── rejected/
├── errors/
│   ├── critical/
│   └── archive/
├── logs/
└── status.md
```

## Configuration

Settings are stored in `agent_config.json` in the working directory. Change them with
`python cli.py config --set key=value`, or reset with `python cli.py config --reset`.

| Option | Default | Description |
|--------|---------|-------------|
| `vault_path` | `agent_vault` | Output vault |
| `watched_dir` | `watched` | Folder to monitor |
| `db_path` | `agent.db` | Agent state database |
| `queue_db_path` | `event_queue.db` | Event queue database |
| `poll_interval` | `5.0` | Seconds between agent cycles |
| `rate_limit` | `1.0` | Maximum events per second from the watcher |
| `approval_required` | `true` | Gate actions behind human approval |
| `approval_timeout` | `300` | Seconds to wait for an approval |
| `execution_timeout` | `30` | Maximum seconds per action |
| `max_retries` | `3` | Retry attempts for a failed action |
| `dashboard_interval` | `60` | Seconds between dashboard refreshes |
| `log_level` | `INFO` | Logging verbosity |

## Extending the agent

Custom event types are handled by registering an `EventProcessor`:

```python
from autonomous_agent import Event, EventProcessor, StateManager

class EmailProcessor(EventProcessor):
    def can_process(self, event: Event) -> bool:
        return event.type == "email_received"

    def process(self, event: Event, state: StateManager) -> dict:
        state.remember(f"email_{event.id}", event.data, category="emails")
        return {"action": "email_logged", "sender": event.data.get("sender")}

agent.register_processor(EmailProcessor(), priority=0)
```

## Troubleshooting

| Symptom | Check |
|---------|-------|
| `status` reports the agent as STALE | A `.agent.pid` file was left by a crashed run; delete it |
| Files are not picked up | The extension is watched (`.txt` and `.md` by default; use `python cli.py watch <dir> -e ...`) and the file has changed since it was last seen |
| Approvals time out | Increase `approval_timeout`, or answer with `python cli.py approve` |
| Errors keep showing | List them with `python cli.py errors --list` and acknowledge with `--ack <id>` |
