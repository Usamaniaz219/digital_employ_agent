# Autonomous Document Processing Agent

[![CI](https://github.com/Usamaniaz219/digital_employ_agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Usamaniaz219/digital_employ_agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

An event-driven agent that watches a folder for new documents, decides what to do with each
one, asks a human to approve the action, and writes the result into an
[Obsidian](https://obsidian.md)-compatible Markdown vault.

The project focuses on the engineering around an autonomous agent rather than on a model:
a persistent event queue, task decomposition, a file-based human approval gate, and safety
layers (validation, timeouts, retries, error reporting). Decisions are made by a transparent
rule engine, so every action can be traced to the rule that triggered it.

## How it works

```mermaid
flowchart LR
    A[watched/ folder] -->|poll + rate limit| B[(SQLite event queue)]
    B --> C[Agent loop]
    C --> D[Task decomposition]
    D -->|detect → extract → decide| E{Approval required?}
    E -->|yes| F[approval/pending/*.md]
    F -->|human sets approved: true| G[Safe executor]
    E -->|no| G
    G -->|timeout + retry| H[Obsidian vault]
    G -.->|failure| I[errors/ + status.md]
```

1. **Watch.** `FileSystemWatcher` polls the input folder, hashes each file to detect new and
   changed documents, and pushes rate-limited events into a SQLite queue.
2. **Decompose.** Each event becomes a task with ordered subtasks: detect, extract, decide,
   approve, execute, verify.
3. **Decide.** The extractor scores the document (type, importance, keywords) and the rule
   engine picks an action: `summarize`, `categorize`, `flag_review` or `ignore`.
4. **Approve.** The agent writes an approval request to `approval/pending/` and waits until a
   person sets `approved: true` or `false` in its frontmatter, or the request times out.
5. **Execute and verify.** The action runs with a timeout and retries, the output note is
   checked, and the status dashboard and logs are updated.

## Quick start

Requires Python 3.10+. The only third-party dependency is PyYAML.

```bash
git clone https://github.com/Usamaniaz219/digital_employ_agent.git
cd digital_employ_agent
pip install -r requirements.txt

# Run the full pipeline on a sample file in a temporary workspace
python cli.py demo --show-output
```

### Run the agent

```bash
python cli.py start                      # watches ./watched, writes to ./agent_vault
```

In a second terminal, drop in a document and approve the request it creates:

```bash
echo "Meeting notes: budget review, decisions due March 15" > watched/notes.txt
python cli.py approve --list
python cli.py approve --approve <request-id>
```

The summary appears at `agent_vault/summaries/notes.md`. Stop the agent with `Ctrl+C` or
`python cli.py stop`.

### Process a single file

`process` runs the pipeline once, without the approval step:

```bash
python cli.py process meeting.txt --dry-run   # show the decision only
python cli.py process meeting.txt             # write the note
```

```text
ℹ Detected type: meeting
ℹ Importance: 90%
ℹ Rule: summarize_meetings - Meeting notes should be summarized
✓ Output: agent_vault/summaries/meeting.md
```

## Example output

Each note carries YAML frontmatter, so it can be searched and linked in Obsidian:

```markdown
---
title: 'Summary: meeting.txt'
importance: 0.9
source_file: meeting.txt
tags: [summary, meeting, auto-generated]
---

# Summary: meeting.txt

| Property   | Value   |
|------------|---------|
| Type       | Meeting |
| Importance | 90%     |
| Words      | 37      |

## Key Points
- Action items: Alice to draft the budget by Friday
- Deadline for decisions is March 15
```

## Features

| Area | What it does |
|------|--------------|
| Event pipeline | Polling watcher with MD5 change detection, token-bucket rate limiting, SQLite-backed queue that survives restarts |
| Reasoning | Ordered, inspectable rules; each decision records the rule ID and reason |
| Human in the loop | Approval requests as Markdown files; four policies from `strict` to `autonomous`; timeouts move requests to `rejected/` |
| Safety | Per-action schema validation, execution timeouts, retry with exponential backoff, critical-error notes, auto-updated `status.md` |
| Vault access | All file operations are confined to the vault; absolute paths and `..` traversal are rejected |
| CLI | `start`, `stop`, `status`, `process`, `watch`, `approve`, `logs`, `errors`, `config`, `demo` |

## Configuration

Settings live in `agent_config.json` and are managed with the CLI:

```bash
python cli.py config --list
python cli.py config --set approval_timeout=600
python cli.py config --set approval_required=false   # fully autonomous mode
python cli.py config --reset
```

The main options are `vault_path`, `watched_dir`, `poll_interval` (5 s), `rate_limit`
(1 event/s), `approval_required` (on), `approval_timeout` (300 s), `execution_timeout`
(30 s) and `max_retries` (3). See [docs/architecture.md](docs/architecture.md#configuration)
for the full list.

## Project structure

```text
├── cli.py                  # Command-line interface
├── autonomous_agent.py     # Agent loop, event model, SQLite state
├── filesystem_watcher.py   # Folder polling, rate limiting, event queue
├── task_decomposition.py   # Subtasks, document analysis, rule engine
├── approval_workflow.py    # Approval requests, policies, approval-aware executor
├── safety_layers.py        # Validation, timeout, retry, error notifier, dashboard
├── mcp_tools.py            # Tool interface and the vault FileEditor
├── obsidian_memory.py      # Vault layout for memory, tasks and logs
├── demo_e2e.py             # End-to-end demo
├── tests/                  # pytest suite
└── docs/architecture.md    # Component and configuration reference
```

## Development

```bash
pip install -r requirements.txt pytest ruff
pytest           # unit and integration tests
ruff check .     # lint
```

The tests cover the approval gate (a document is only processed after approval), vault path
confinement, execution timeouts and database cleanup. CI runs the tests, the linter and the
end-to-end demo on Linux and Windows with Python 3.10 and 3.12.

## Limitations

- Decisions come from hand-written rules, not a language model. The rule engine is the
  extension point: an LLM-backed decision step could replace it without changing the rest of
  the pipeline.
- `mcp_tools.py` follows the shape of a Model Context Protocol tool (name, schema, execute)
  but is not wired to the official MCP SDK.
- The watcher polls rather than using OS file events, and approval requests are handled one
  at a time, so a pending approval holds later documents in the queue.

## License

[MIT](LICENSE)
