"""The CLI's approval mode: documents must not be processed until a human approves."""
import re
import threading
import time
from pathlib import Path

import pytest

from approval_workflow import ApprovalAwareTaskExecutor, ApprovalPolicy
from autonomous_agent import Event, StateManager
from mcp_tools import FileEditor
from task_decomposition import TaskDecompositionProcessor

DOC = """Meeting Notes - Budget Review
URGENT: Budget decisions needed by EOD
Action Items:
- CFO to finalize numbers
- CTO to prepare technical roadmap
"""


def _setup(tmp_path, timeout=10):
    vault = tmp_path / "vault"
    doc = tmp_path / "watched" / "meeting.txt"
    doc.parent.mkdir()
    doc.write_text(DOC, encoding="utf-8")
    executor = ApprovalAwareTaskExecutor(
        file_editor=FileEditor(vault),
        vault_path=str(vault),
        policy=ApprovalPolicy.strict(),
        approval_timeout=timeout,
    )
    executor.approval_manager.poll_interval = 0.1
    processor = TaskDecompositionProcessor(None, str(vault), task_engine=executor)
    event = Event(
        id="evt-1",
        source="filesystem",
        type="new_document",
        data={
            "filename": doc.name,
            "path": str(doc),
            "content_sample": DOC,
            "size_bytes": len(DOC),
            "file_hash": "test",
        },
        timestamp="2026-01-01T00:00:00",
    )
    return vault, processor, event


def _answer_when_pending(vault: Path, answer: str):
    pending = vault / "approval" / "pending"

    def run():
        for _ in range(100):
            files = list(pending.glob("*.md")) if pending.exists() else []
            if files:
                text = files[0].read_text(encoding="utf-8")
                files[0].write_text(
                    re.sub(r"approved: null", f"approved: {answer}", text), encoding="utf-8"
                )
                return
            time.sleep(0.05)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


@pytest.mark.parametrize("answer,expected", [("true", "task_completed"), ("false", "task_failed")])
def test_processor_waits_for_human_decision(tmp_path, answer, expected):
    vault, processor, event = _setup(tmp_path)
    t = _answer_when_pending(vault, answer)
    result = processor.process(event, StateManager())
    t.join()

    assert result["action"] == expected
    names = [s["name"] for s in result["subtasks"]]
    assert "Request Approval" in names
    folder = "approved" if answer == "true" else "rejected"
    assert list((vault / "approval" / folder).glob("*.md"))
    assert not list((vault / "approval" / "pending").glob("*.md"))


@pytest.mark.parametrize("decision,expected", [("approve", "task_completed"), ("reject", "task_failed")])
def test_cli_decision_reaches_waiting_agent(tmp_path, decision, expected):
    """`cli.py approve --approve/--reject` must be seen by an agent that is waiting."""
    import argparse

    import cli

    vault, processor, event = _setup(tmp_path)
    pending = vault / "approval" / "pending"

    def decide():
        for _ in range(100):
            files = list(pending.glob("*.md")) if pending.exists() else []
            if files:
                args = argparse.Namespace(
                    vault=str(vault), list=False,
                    approve_id=files[0].stem if decision == "approve" else None,
                    reject_id=files[0].stem if decision == "reject" else None,
                )
                assert cli.cmd_approve(args) == 0
                return
            time.sleep(0.05)

    t = threading.Thread(target=decide, daemon=True)
    t.start()
    result = processor.process(event, StateManager())
    t.join()

    assert result["action"] == expected
    folder = "approved" if decision == "approve" else "rejected"
    resolved = list((vault / "approval" / folder).glob("*.md"))
    assert resolved
    assert "approved_by: cli" in resolved[0].read_text(encoding="utf-8")
