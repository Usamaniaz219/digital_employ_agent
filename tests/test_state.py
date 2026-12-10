import sqlite3
import threading

import pytest

from autonomous_agent import StateManager


def test_close_closes_connections_from_every_thread(tmp_path):
    state = StateManager(str(tmp_path / "agent.db"))
    state.remember("main", 1)

    worker_conn = {}

    def worker():
        state.remember("worker", 2)
        worker_conn["conn"] = state._conn

    t = threading.Thread(target=worker)
    t.start()
    t.join()

    assert state.recall("worker") == 2
    state.close()

    with pytest.raises(sqlite3.ProgrammingError):
        worker_conn["conn"].execute("SELECT 1")
    # On Windows an open connection would keep the file locked.
    (tmp_path / "agent.db").unlink()
