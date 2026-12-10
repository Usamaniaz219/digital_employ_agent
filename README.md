# 🤖 Autonomous Document Processing Agent

[![CI](https://github.com/Usamaniaz219/digital_employ_agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Usamaniaz219/digital_employ_agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

A fully autonomous agent system that monitors directories for documents, processes them intelligently, and organizes results in an Obsidian-compatible vault with human-in-the-loop approval workflows.

## 📋 Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Quick Start](#quick-start)
- [Installation](#installation)
- [Usage](#usage)
- [Architecture](#architecture)
- [Components](#components)
- [Workflow](#workflow)
- [Configuration](#configuration)
- [API Reference](#api-reference)
- [Examples](#examples)
- [Troubleshooting](#troubleshooting)

---

## Overview

This project implements an **autonomous agent** that:

1. **Watches** a directory for new documents
2. **Analyzes** content to determine document type and importance
3. **Decides** what action to take using rule-based reasoning
4. **Requests approval** from humans when needed
5. **Executes** the action (summarize, categorize, flag, etc.)
6. **Verifies** the output was created correctly
7. **Logs** everything to an Obsidian-compatible markdown vault

```
┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│   Watched   │───▶│   Event     │───▶│   Agent     │───▶│   Obsidian  │
│   Folder    │    │   Queue     │    │   Loop      │    │   Vault     │
└─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘
      │                                      │
      │              ┌──────────────────────┘
      │              │
      ▼              ▼
┌─────────────┐    ┌─────────────┐
│  FileSystem │    │  Approval   │
│   Watcher   │    │  Workflow   │
└─────────────┘    └─────────────┘
```

---

## Features

### Core Features
- ✅ **Event-driven architecture** with SQLite-backed queue
- ✅ **Rule-based reasoning** for intelligent decision making
- ✅ **Human approval workflow** with file-based interaction
- ✅ **Obsidian-compatible output** with YAML frontmatter
- ✅ **Real-time status dashboard** auto-updated every minute
- ✅ **Comprehensive CLI** for all operations

### Safety Features
- 🛡️ **JSON Schema validation** for all actions
- ⏱️ **Execution timeout** (30 seconds default)
- 🔄 **Automatic retry** with exponential backoff (3 attempts)
- 🚨 **Critical error notifications** via markdown files
- 📊 **Rate limiting** to prevent event flooding

### Document Processing
- 📄 **Auto-detection** of document types (meeting, research, log, etc.)
- 🏷️ **Keyword extraction** for tagging
- 📊 **Importance scoring** based on content analysis
- ✅ **Todo extraction** with priority and category detection

---

## Quick Start

### 1. Run the Demo

```bash
# See the full system in action
python cli.py demo --keep --show-output
```

This will:
- Create a `demo_workspace/` directory
- Drop a sample `todo.txt` file
- Process it through the full pipeline
- Show the organized output

### 2. Start the Agent

```bash
# Start watching for documents
python cli.py start

# In another terminal, drop a file
echo "Meeting notes from today..." > watched/meeting.txt

# Check status
python cli.py status
```

### 3. Process a Single File

```bash
# Preview what would happen
python cli.py process document.txt --dry-run

# Actually process it
python cli.py process document.txt
```

---

## Installation

### Requirements

- Python 3.10+
- PyYAML

### Setup

```bash
git clone https://github.com/Usamaniaz219/digital_employ_agent.git
cd digital_employ_agent

# The only third-party dependency is PyYAML
pip install -r requirements.txt

# Verify installation
python cli.py --version
```

### Running the tests

```bash
pip install pytest
pytest
```

The tests cover the vault path guard, execution timeouts, database cleanup and the approval gate
(a document is only processed after its approval file is set to `approved: true`). CI runs them,
plus the end-to-end demo, on Linux and Windows with Python 3.10 and 3.12.

### Project Files

```
digital_employ_agent/
├── cli.py                  # Command-line interface
├── autonomous_agent.py     # Core agent event loop
├── filesystem_watcher.py   # Directory monitoring
├── mcp_tools.py           # MCP FileEditor tool
├── obsidian_memory.py     # Obsidian vault management
├── task_decomposition.py  # Task breakdown & reasoning
├── approval_workflow.py   # Human approval system
├── safety_layers.py       # Validation, timeout, retry
├── demo_e2e.py            # End-to-end demonstration
├── tests/                 # pytest suite
└── README.md              # This file
```

---

## Usage

### CLI Commands

#### Starting and Stopping

```bash
# Start with default settings
python cli.py start

# Start with custom paths
python cli.py start --vault ./my_vault --watch ./documents

# Start without approval workflow (fully autonomous)
python cli.py start --no-approval

# Stop the agent
python cli.py stop

# Check if running
python cli.py status
```

#### Processing Files

```bash
# Process a single file
python cli.py process report.txt

# Preview without executing
python cli.py process report.txt --dry-run

# Process to custom vault
python cli.py process report.txt --vault ./output
```

#### Watching Directories

```bash
# Watch with default extensions (.txt, .md)
python cli.py watch ./documents

# Watch specific extensions
python cli.py watch ./docs -e .txt .md .rst .org
```

#### Managing Approvals

```bash
# List pending approvals
python cli.py approve --list

# Approve a request
python cli.py approve --approve apr-abc123

# Reject a request
python cli.py approve --reject apr-abc123
```

#### Viewing Logs and Errors

```bash
# List available logs
python cli.py logs --list

# View last 50 lines
python cli.py logs --tail 50

# List errors
python cli.py errors --list

# Acknowledge an error
python cli.py errors --ack err-xyz789
```

#### Configuration

```bash
# Show all settings
python cli.py config --list

# Change a setting
python cli.py config --set poll_interval=10
python cli.py config --set approval_required=false

# Reset to defaults
python cli.py config --reset
```

---

## Architecture

### System Architecture

```
┌────────────────────────────────────────────────────────────────────┐
│                         AUTONOMOUS AGENT                            │
├────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  ┌──────────────┐     ┌──────────────┐     ┌──────────────┐        │
│  │  FileSystem  │────▶│   SQLite     │────▶│    Agent     │        │
│  │   Watcher    │     │   Queue      │     │    Loop      │        │
│  └──────────────┘     └──────────────┘     └──────┬───────┘        │
│         │                                          │                 │
│         │ Rate                              Poll every              │
│         │ Limited                           5 seconds               │
│         │                                          │                 │
│         ▼                                          ▼                 │
│  ┌──────────────┐                         ┌──────────────┐          │
│  │   watched/   │                         │    Event     │          │
│  │  (input dir) │                         │  Processors  │          │
│  └──────────────┘                         └──────┬───────┘          │
│                                                   │                  │
│                    ┌──────────────────────────────┼─────────────┐   │
│                    │                              │             │   │
│                    ▼                              ▼             ▼   │
│           ┌──────────────┐              ┌──────────────┐  ┌──────┐ │
│           │    Task      │              │   Approval   │  │ MCP  │ │
│           │ Decomposition│              │   Workflow   │  │ Tool │ │
│           └──────┬───────┘              └──────────────┘  └──────┘ │
│                  │                                                  │
│                  ▼                                                  │
│           ┌──────────────┐                                         │
│           │   Reasoning  │                                         │
│           │    Engine    │                                         │
│           └──────┬───────┘                                         │
│                  │                                                  │
│                  ▼                                                  │
│           ┌──────────────┐     ┌──────────────┐                    │
│           │    Safe      │────▶│   Obsidian   │                    │
│           │   Executor   │     │    Vault     │                    │
│           └──────────────┘     └──────────────┘                    │
│                  │                     │                            │
│                  │                     ├── summaries/               │
│                  │                     ├── categories/              │
│                  │                     ├── approval/                │
│                  │                     ├── errors/                  │
│                  │                     ├── logs/                    │
│                  │                     └── status.md                │
│                  │                                                  │
│                  ▼                                                  │
│           ┌──────────────┐                                         │
│           │   Validate   │                                         │
│           │   Timeout    │                                         │
│           │   Retry      │                                         │
│           │   Notify     │                                         │
│           └──────────────┘                                         │
│                                                                      │
└────────────────────────────────────────────────────────────────────┘
```

### Data Flow

```
1. FILE CREATED
   watched/todo.txt
         │
         ▼
2. WATCHER DETECTS
   FileSystemWatcher polls every 1s
   Rate limited to 1 event/second
         │
         ▼
3. EVENT QUEUED
   {
     id: "fs-abc123",
     type: "new_document",
     source: "filesystem",
     data: {filename, content_sample, ...}
   }
         │
         ▼
4. AGENT POLLS
   Every 5 seconds, pulls events from queue
         │
         ▼
5. TASK CREATED
   Subtasks: detect → extract → decide → approve → execute → verify
         │
         ▼
6. CONTEXT EXTRACTED
   - Document type: "meeting"
   - Importance: 85%
   - Keywords: ["meeting", "budget", "deadline"]
         │
         ▼
7. DECISION MADE
   Rule: "summarize_meetings"
   Action: SUMMARIZE
         │
         ▼
8. APPROVAL REQUESTED (if enabled)
   Creates: approval/pending/apr-xyz.md
   Waits for human to set: approved: true
         │
         ▼
9. ACTION EXECUTED
   Creates: summaries/todo.md
   With timeout (30s) and retry (3x)
         │
         ▼
10. OUTPUT VERIFIED
    Checks file exists, has frontmatter, has content
         │
         ▼
11. STATE UPDATED
    Dashboard refreshed
    Logs written
```

---

## Components

### 1. Autonomous Agent (`autonomous_agent.py`)

The core event loop that runs continuously.

```python
class AutonomousAgent:
    """
    Main loop: poll → process → act → update state
    """
    
    def run(self):
        while self._running:
            events = self._poll()      # Get events from queue
            for event in events:
                result = self._process(event)  # Route to processor
                self._act(event, result)       # Execute actions
                self._update_state(event)      # Persist changes
            time.sleep(self.poll_interval)
```

**Key Features:**
- Thread-safe event queue
- Pluggable event processors
- Lifecycle hooks (on_cycle_start, on_cycle_end)
- Graceful shutdown
- Stats tracking

### 2. FileSystem Watcher (`filesystem_watcher.py`)

Monitors directories for file changes.

```python
class FileSystemWatcher:
    """
    Detects new/modified files and creates events.
    """
    
    def __init__(self, watch_dir, queue, extensions=[".txt"], rate_limit=1.0):
        self.rate_limiter = RateLimiter(max_tokens=rate_limit)
```

**Key Features:**
- Polling-based detection (works everywhere)
- File hash tracking for change detection
- Rate limiting (token bucket algorithm)
- Content sampling for preview

### 3. Task Decomposition (`task_decomposition.py`)

Breaks down goals into subtasks with rule-based reasoning.

```python
class DocumentProcessingTask:
    """
    Goal: "Process new documents in watched folder"
    
    Subtasks:
    1. Detect Document   - Validate file exists
    2. Extract Info      - Analyze content
    3. Decide Action     - Apply rules
    4. Execute Action    - Create output
    5. Verify Completion - Check output exists
    """
```

**Reasoning Rules:**
| Rule | Condition | Action |
|------|-----------|--------|
| `ignore_tiny_files` | words < 10 | IGNORE |
| `ignore_config_files` | type == config | IGNORE |
| `flag_log_files` | type == log | FLAG_REVIEW |
| `summarize_meetings` | type == meeting | SUMMARIZE |
| `summarize_research` | type == research | SUMMARIZE |
| `summarize_important` | importance >= 70% | SUMMARIZE |
| `default_summarize` | words >= 50 | SUMMARIZE |
| `fallback_categorize` | always | CATEGORIZE |

### 4. Approval Workflow (`approval_workflow.py`)

Human-in-the-loop approval via file system.

```python
class ApprovalManager:
    """
    Creates approval request files that humans can edit.
    """
    
    # Request file created at:
    # approval/pending/apr-{id}.md
    
    # Human edits frontmatter:
    # approved: true  (or false)
    
    # System polls every 2 seconds
    # Timeout after 5 minutes
```

**Approval Policies:**
| Policy | Description |
|--------|-------------|
| `strict` | All actions need approval |
| `moderate` | Important actions need approval |
| `relaxed` | Only high-risk actions need approval |
| `autonomous` | No approval needed |

### 5. MCP Tools (`mcp_tools.py`)

Mock Model Context Protocol tools for file operations.

```python
class FileEditor(MCPTool):
    """
    Operations:
    - read: Read note content and frontmatter
    - append: Add content with timestamp
    - create: Create from template
    """
    
    # Built-in templates:
    # - memory: For facts/preferences
    # - task: For task definitions
    # - log: For daily logs
    # - blank: Minimal note
```

### 6. Safety Layers (`safety_layers.py`)

Validation, timeout, retry, and error handling.

```python
class SafeExecutor:
    """
    Combines all safety layers:
    1. Schema validation (JSON Schema)
    2. Execution timeout (30s)
    3. Retry with backoff (3 attempts)
    4. Error notification (critical errors)
    5. Dashboard updates
    """
```

**Safety Flow:**
```
Input → Validate → Timeout → Retry → Execute → Success
           ↓          ↓        ↓         ↓
        Reject    Timeout  Exhaust    Error
           ↓          ↓        ↓         ↓
        Dashboard ←← Error Notifier ←←←←
```

### 7. Obsidian Memory (`obsidian_memory.py`)

Structured vault management.

```python
class ObsidianVault:
    """
    Vault Structure:
    ├── memory/
    │   ├── long_term/
    │   │   ├── facts/
    │   │   ├── preferences/
    │   │   └── rules/
    │   └── short_term/
    ├── tasks/
    │   ├── active/
    │   └── completed/
    └── logs/
        ├── daily/
        └── errors/
    """
```

---

## Workflow

### Complete Processing Workflow

```
┌─────────────────────────────────────────────────────────────────────┐
│                    DOCUMENT PROCESSING WORKFLOW                      │
├─────────────────────────────────────────────────────────────────────┤
│                                                                       │
│  USER ACTION                                                          │
│  ───────────                                                          │
│  User drops "meeting_notes.txt" into watched/ folder                  │
│                                                                       │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 1: DETECTION                                    [0.5-1.0s] │ │
│  │                                                                  │ │
│  │  FileSystemWatcher detects new file                             │ │
│  │  • Computes file hash (MD5)                                     │ │
│  │  • Reads content sample (first 500 chars)                       │ │
│  │  • Rate limiter allows event (1/second)                         │ │
│  │  • Creates event and pushes to SQLite queue                     │ │
│  │                                                                  │ │
│  │  Event: {                                                        │ │
│  │    id: "fs-abc123def456",                                       │ │
│  │    type: "new_document",                                        │ │
│  │    source: "filesystem",                                        │ │
│  │    data: {                                                      │ │
│  │      filename: "meeting_notes.txt",                             │ │
│  │      path: "watched/meeting_notes.txt",                         │ │
│  │      content_sample: "Meeting Notes - Q1 Planning...",          │ │
│  │      size_bytes: 1250,                                          │ │
│  │      file_hash: "a1b2c3d4e5f6"                                  │ │
│  │    }                                                            │ │
│  │  }                                                              │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 2: POLLING                                      [5.0s max] │ │
│  │                                                                  │ │
│  │  Agent loop polls queue every 5 seconds                         │ │
│  │  • Retrieves up to 10 pending events                            │ │
│  │  • Marks events as "processing"                                 │ │
│  │  • Routes to appropriate EventProcessor                         │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 3: TASK CREATION                                [<0.1s]    │ │
│  │                                                                  │ │
│  │  TaskDecompositionProcessor creates task with subtasks:         │ │
│  │                                                                  │ │
│  │  Task: doc-a1b2c3-143052                                        │ │
│  │  Goal: "Process new document in watched folder"                 │ │
│  │  Subtasks:                                                      │ │
│  │    1. [pending] Detect Document                                 │ │
│  │    2. [pending] Extract Information                             │ │
│  │    3. [pending] Decide Action                                   │ │
│  │    4. [pending] Request Approval                                │ │
│  │    5. [pending] Execute Action                                  │ │
│  │    6. [pending] Verify Completion                               │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 4: DETECT DOCUMENT                              [<0.1s]    │ │
│  │                                                                  │ │
│  │  Validates file still exists and is accessible                  │ │
│  │                                                                  │ │
│  │  ✓ File exists: watched/meeting_notes.txt                       │ │
│  │  ✓ File readable: Yes                                           │ │
│  │  ✓ Subtask: COMPLETED                                           │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 5: EXTRACT INFORMATION                          [<0.1s]    │ │
│  │                                                                  │ │
│  │  Analyzes content to build DocumentContext:                     │ │
│  │                                                                  │ │
│  │  DocumentContext:                                               │ │
│  │    filename: "meeting_notes.txt"                                │ │
│  │    extension: ".txt"                                            │ │
│  │    size_bytes: 1250                                             │ │
│  │    word_count: 185                                              │ │
│  │    line_count: 42                                               │ │
│  │                                                                  │ │
│  │  Feature Detection:                                             │ │
│  │    has_dates: true (found "2024-01-15")                         │ │
│  │    has_numbers: true (found "$2.5M")                            │ │
│  │    has_code: false                                              │ │
│  │    has_urls: false                                              │ │
│  │                                                                  │ │
│  │  Classification:                                                │ │
│  │    detected_type: "meeting" (matched "meeting" + "attendees")   │ │
│  │    importance_score: 0.85 (meeting + "important" keyword)       │ │
│  │                                                                  │ │
│  │  Keywords: ["meeting", "planning", "budget", "deadline", ...]   │ │
│  │                                                                  │ │
│  │  ✓ Subtask: COMPLETED                                           │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 6: DECIDE ACTION                                [<0.1s]    │ │
│  │                                                                  │ │
│  │  ReasoningEngine evaluates rules in order:                      │ │
│  │                                                                  │ │
│  │  Rule Evaluation:                                               │ │
│  │    ✗ ignore_tiny_files (word_count=185 >= 10)                   │ │
│  │    ✗ ignore_config_files (type != config)                       │ │
│  │    ✗ flag_log_files (type != log)                               │ │
│  │    ✗ categorize_code (has_code = false)                         │ │
│  │    ✓ summarize_meetings (type == meeting) ← MATCH!              │ │
│  │                                                                  │ │
│  │  Decision:                                                      │ │
│  │    action: SUMMARIZE                                            │ │
│  │    rule_id: "summarize_meetings"                                │ │
│  │    reason: "Meeting notes should be summarized"                 │ │
│  │                                                                  │ │
│  │  ✓ Subtask: COMPLETED                                           │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 7: REQUEST APPROVAL                          [0-300s]      │ │
│  │                                                                  │ │
│  │  (If approval_required = true)                                  │ │
│  │                                                                  │ │
│  │  Creates approval request file:                                 │ │
│  │  → vault/approval/pending/apr-doc-a1b2c3.md                     │ │
│  │                                                                  │ │
│  │  ┌─────────────────────────────────────────────────────────┐    │ │
│  │  │ ---                                                      │    │ │
│  │  │ title: 'Approval Request: summarize'                     │    │ │
│  │  │ request_id: apr-doc-a1b2c3                               │    │ │
│  │  │ action_type: summarize                                   │    │ │
│  │  │ urgency: high                                            │    │ │
│  │  │ approved: null  ← HUMAN EDITS THIS                       │    │ │
│  │  │ ---                                                      │    │ │
│  │  │ # 🟠 Approval Request                                    │    │ │
│  │  │ **Action:** summarize                                    │    │ │
│  │  │ **Document:** meeting_notes.txt                          │    │ │
│  │  │ **Importance:** 85%                                      │    │ │
│  │  │ ...                                                      │    │ │
│  │  └─────────────────────────────────────────────────────────┘    │ │
│  │                                                                  │ │
│  │  System polls file every 2 seconds                              │ │
│  │  Waiting for: approved: true (or false)                         │ │
│  │  Timeout: 300 seconds                                           │ │
│  │                                                                  │ │
│  │  Human edits file → approved: true                              │ │
│  │                                                                  │ │
│  │  ✓ Subtask: COMPLETED (approved)                                │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 8: EXECUTE ACTION                               [<30s]     │ │
│  │                                                                  │ │
│  │  SafeExecutor wraps execution with:                             │ │
│  │    • Schema validation (checks data format)                     │ │
│  │    • Timeout (30 second limit)                                  │ │
│  │    • Retry (3 attempts with backoff)                            │ │
│  │                                                                  │ │
│  │  Action: SUMMARIZE                                              │ │
│  │  → Generates organized markdown note                            │ │
│  │  → Writes to: vault/summaries/meeting_notes.md                  │ │
│  │                                                                  │ │
│  │  ┌─────────────────────────────────────────────────────────┐    │ │
│  │  │ ---                                                      │    │ │
│  │  │ title: 'Summary: meeting_notes.txt'                      │    │ │
│  │  │ created: '2024-01-15T14:30:52+00:00'                     │    │ │
│  │  │ tags: [summary, meeting, auto-generated]                 │    │ │
│  │  │ importance: 0.85                                         │    │ │
│  │  │ source_file: watched/meeting_notes.txt                   │    │ │
│  │  │ ---                                                      │    │ │
│  │  │                                                          │    │ │
│  │  │ # 📄 Summary: meeting_notes.txt                          │    │ │
│  │  │                                                          │    │ │
│  │  │ ## Overview                                              │    │ │
│  │  │ | **Type** | Meeting |                                   │    │ │
│  │  │ | **Importance** | ⭐⭐⭐⭐ (85%) |                         │    │ │
│  │  │ | **Words** | 185 |                                      │    │ │
│  │  │                                                          │    │ │
│  │  │ ## Key Points                                            │    │ │
│  │  │ - Budget approved for Q1                                 │    │ │
│  │  │ - Deadline set for March 15                              │    │ │
│  │  │                                                          │    │ │
│  │  │ ## Keywords                                              │    │ │
│  │  │ `meeting`, `budget`, `planning`, `deadline`              │    │ │
│  │  │                                                          │    │ │
│  │  │ ## Content Preview                                       │    │ │
│  │  │ ```                                                      │    │ │
│  │  │ Meeting Notes - Q1 Planning...                           │    │ │
│  │  │ ```                                                      │    │ │
│  │  └─────────────────────────────────────────────────────────┘    │ │
│  │                                                                  │ │
│  │  ✓ Subtask: COMPLETED                                           │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 9: VERIFY COMPLETION                            [<0.1s]    │ │
│  │                                                                  │ │
│  │  Verification checks:                                           │ │
│  │    ✓ File exists: vault/summaries/meeting_notes.md              │ │
│  │    ✓ File size: 1,247 bytes (> 50 minimum)                      │ │
│  │    ✓ Has frontmatter: Yes (starts with ---)                     │ │
│  │    ✓ Has content: Yes                                           │ │
│  │                                                                  │ │
│  │  ✓ Subtask: COMPLETED                                           │ │
│  │  ✓ Task: COMPLETED                                              │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│       │                                                               │
│       ▼                                                               │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │ STEP 10: UPDATE STATE                                [<0.1s]    │ │
│  │                                                                  │ │
│  │  • Mark event as processed in queue                             │ │
│  │  • Update agent statistics                                      │ │
│  │  • Refresh status dashboard (vault/status.md)                   │ │
│  │  • Write to agent log (vault/logs/agent_log.md)                 │ │
│  │                                                                  │ │
│  │  Dashboard updated:                                             │ │
│  │    documents_processed: 1                                       │ │
│  │    last_file: meeting_notes.txt                                 │ │
│  │    success_rate: 100%                                           │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│                                                                       │
│  TOTAL TIME: ~1-6 seconds (without approval wait)                    │
│                                                                       │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Configuration

### Configuration File

Settings are stored in `agent_config.json`:

```json
{
  "vault_path": "agent_vault",
  "watched_dir": "watched",
  "db_path": "agent.db",
  "queue_db_path": "event_queue.db",
  "poll_interval": 5.0,
  "rate_limit": 1.0,
  "approval_required": true,
  "approval_timeout": 300,
  "execution_timeout": 30,
  "max_retries": 3,
  "dashboard_interval": 60,
  "log_level": "INFO"
}
```

### Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `vault_path` | string | `"agent_vault"` | Output directory for Obsidian vault |
| `watched_dir` | string | `"watched"` | Directory to monitor for new files |
| `db_path` | string | `"agent.db"` | SQLite database for agent state |
| `queue_db_path` | string | `"event_queue.db"` | SQLite database for event queue |
| `poll_interval` | float | `5.0` | Seconds between agent poll cycles |
| `rate_limit` | float | `1.0` | Maximum events per second |
| `approval_required` | bool | `true` | Enable human approval workflow |
| `approval_timeout` | int | `300` | Seconds to wait for approval |
| `execution_timeout` | int | `30` | Maximum seconds per action |
| `max_retries` | int | `3` | Retry attempts on failure |
| `dashboard_interval` | int | `60` | Dashboard update interval |
| `log_level` | string | `"INFO"` | Logging verbosity |

---

## API Reference

### Core Classes

#### AutonomousAgent

```python
from autonomous_agent import AutonomousAgent, Event

# Create agent
agent = AutonomousAgent(
    name="MyAgent",
    db_path="agent.db",
    poll_interval=5.0
)

# Register event processor
agent.register_processor(my_processor, priority=0)

# Add event manually
agent.enqueue_event(Event(
    id="evt-001",
    source="manual",
    type="new_document",
    data={"filename": "test.txt", ...}
))

# Run (blocking)
agent.run()

# Or run in background
thread = agent.run_async()

# Control
agent.pause()
agent.resume()
agent.stop()
agent.shutdown()

# Status
print(agent.get_stats())
print(agent.is_running)
```

#### FileSystemWatcher

```python
from filesystem_watcher import FileSystemWatcher, SQLiteEventQueue

queue = SQLiteEventQueue("events.db")

watcher = FileSystemWatcher(
    watch_dir="./documents",
    queue=queue,
    extensions=[".txt", ".md"],
    rate_limit=1.0,
    poll_interval=1.0
)

# Register callback
def on_file(event):
    print(f"New file: {event.path}")

watcher.on_event(on_file)

# Start/stop
watcher.start()
watcher.stop()
```

#### TaskDecompositionProcessor

```python
from task_decomposition import (
    DocumentProcessingTask,
    ReasoningEngine,
    DocumentContext
)

# Create task engine
engine = DocumentProcessingTask(file_editor, "vault_path")

# Create task from event
task = engine.create_task(event_data)

# Execute all subtasks
task = engine.execute_task(task)

# Check results
print(task.status)  # completed, failed
print(task.context["output_path"])
for subtask in task.subtasks:
    print(f"{subtask.name}: {subtask.status}")
```

#### ApprovalManager

```python
from approval_workflow import (
    ApprovalManager,
    ApprovalPolicy,
    ApprovalStatus
)

manager = ApprovalManager(
    vault_path="vault",
    policy=ApprovalPolicy.strict(),
    default_timeout=300
)

# Check if approval needed
if manager.needs_approval("summarize", importance=0.8):
    # Request approval (blocking)
    request = manager.request_approval(
        request_id="apr-001",
        action_type="summarize",
        description="Summarize meeting notes",
        context={"filename": "meeting.txt"}
    )
    
    if request.status == ApprovalStatus.APPROVED:
        # Proceed
        pass
```

#### SafeExecutor

```python
from safety_layers import SafeExecutor, ActionSchema

executor = SafeExecutor(
    vault_path="vault",
    timeout=30.0,
    max_retries=3
)

# Validate data
is_valid, errors = ActionSchema.validate("summarize", data)

# Execute with safety layers
result = executor.execute(
    func=my_function,
    action_type="summarize",
    action_data=data
)

if result.success:
    print(result.result)
else:
    print(f"Failed: {result.error}")
    print(f"Attempts: {result.attempts}")
```

---

## Examples

### Example 1: Process Todo List

```python
# todo.txt content:
"""
# My Tasks
- [ ] URGENT: Finish report by Friday
- [ ] Review PR from team
- [x] Send invoice
- [ ] Buy groceries
"""

# Result in vault/summaries/todo.md:
"""
---
title: 'Summary: todo.txt'
tags: [summary, task_list, auto-generated]
stats:
  total_items: 4
  completed: 1
  urgent: 1
---

# ✅ Organized Todo List

## 🚨 URGENT
- [ ] **Finish report by Friday**

## 💼 Work
- [ ] Review PR from team
- [x] Send invoice

## 🛒 Shopping
- [ ] Buy groceries
"""
```

### Example 2: Custom Event Processor

```python
from autonomous_agent import Event, EventProcessor, StateManager

class EmailProcessor(EventProcessor):
    def can_process(self, event: Event) -> bool:
        return event.type == "email_received"
    
    def process(self, event: Event, state: StateManager) -> dict:
        # Extract email data
        sender = event.data.get("sender")
        subject = event.data.get("subject")
        
        # Store in memory
        state.remember(f"email_{event.id}", {
            "sender": sender,
            "subject": subject,
            "processed_at": datetime.now().isoformat()
        }, category="emails")
        
        return {"action": "email_logged", "sender": sender}

# Register with agent
agent.register_processor(EmailProcessor(), priority=0)
```

### Example 3: Custom Reasoning Rule

```python
from task_decomposition import ReasoningEngine, ActionType

engine = ReasoningEngine()

# Clear default rules
engine.clear_rules()

# Add custom rules
engine.add_rule(
    rule_id="urgent_emails",
    condition=lambda ctx: "urgent" in ctx.content_sample.lower() and ctx.has_emails,
    action=ActionType.FLAG_REVIEW,
    reason="Urgent email detected - requires immediate attention"
)

engine.add_rule(
    rule_id="default",
    condition=lambda ctx: True,
    action=ActionType.CATEGORIZE,
    reason="Default action"
)
```

---

## Troubleshooting

### Agent Won't Start

```bash
# Check if already running
python cli.py status

# Check for stale PID file
rm .agent.pid

# Check logs
python cli.py logs --tail 50
```

### Files Not Detected

```bash
# Verify watcher is running
python cli.py status

# Check file extension
# Default: .txt, .md

# Test watcher directly
python cli.py watch ./documents
```

### Approval Timeout

```bash
# List pending approvals
python cli.py approve --list

# Increase timeout
python cli.py config --set approval_timeout=600

# Disable approval
python cli.py config --set approval_required=false
```

### Errors Not Clearing

```bash
# View errors
python cli.py errors --list

# Acknowledge error
python cli.py errors --ack err-abc123

# Check critical errors directory
ls vault/errors/critical/
```

### Dashboard Not Updating

```bash
# Force update
python -c "
from safety_layers import StatusDashboard
d = StatusDashboard('agent_vault')
d.force_update()
"

# Check interval setting
python cli.py config --list
```

---

## License

MIT License - See LICENSE file for details.

---

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Run `pytest` and the demo to verify
5. Submit a pull request

---

## Acknowledgments

- Built for Obsidian-compatible markdown output
- Inspired by autonomous agent architectures
- Uses SQLite for reliable persistence
