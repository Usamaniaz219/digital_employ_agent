# 🚀 Quick Start Guide

## 30-Second Start

```bash
# Run the demo
python cli.py demo --show-output
```

## 2-Minute Setup

```bash
# 1. Start the agent
python cli.py start

# 2. Drop a file (in another terminal)
echo "Meeting notes: Discussed Q1 budget, deadline March 15" > watched/notes.txt

# 3. Check output
cat agent_vault/summaries/notes.md

# 4. Stop agent
python cli.py stop
```

## Common Commands

| Command | Description |
|---------|-------------|
| `python cli.py start` | Start agent |
| `python cli.py stop` | Stop agent |
| `python cli.py status` | Check status |
| `python cli.py process file.txt` | Process single file |
| `python cli.py approve --list` | List pending approvals |
| `python cli.py logs --tail 20` | View recent logs |

## Directory Structure After Running

```
agent_vault/
├── summaries/          # Processed document summaries
├── categories/         # Categorized documents
├── flagged/           # Documents needing review
├── approval/
│   ├── pending/       # Waiting for approval
│   └── approved/      # Approved requests
├── errors/
│   └── critical/      # Critical error alerts
├── logs/              # Agent activity logs
└── status.md          # Live dashboard
```

## Approval Workflow

When approval is required:

1. Agent creates `approval/pending/apr-xxx.md`
2. Open the file and find `approved: null`
3. Change to `approved: true` (or `false`)
4. Agent detects change and continues

## Disable Approval (Fully Autonomous)

```bash
python cli.py start --no-approval
```

Or permanently:

```bash
python cli.py config --set approval_required=false
```

## Processing Rules

| Document Type | Action |
|--------------|--------|
| Meeting notes | Summarize |
| Research docs | Summarize |
| Todo lists | Summarize |
| Log files | Flag for review |
| Config files | Ignore |
| Small files (<10 words) | Ignore |
| Everything else | Categorize |

## Troubleshooting

```bash
# Agent not starting?
rm .agent.pid
python cli.py start

# Files not detected?
python cli.py watch ./watched  # Test watcher

# Check errors
python cli.py errors --list
```
