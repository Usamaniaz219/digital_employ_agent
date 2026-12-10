import pytest

from mcp_tools import FileEditor


@pytest.fixture
def editor(tmp_path):
    return FileEditor(tmp_path / "vault")


def test_create_and_read_inside_vault(editor):
    created = editor.execute(operation="create", path="notes/a.md", content="héllo ✓")
    assert created.ok, created.error
    read = editor.execute(operation="read", path="notes/a.md")
    assert read.ok
    assert "héllo ✓" in str(read.data)


@pytest.mark.parametrize("bad", ["../outside.md", "notes/../../outside.md", r"..\outside.md"])
def test_traversal_is_rejected(editor, tmp_path, bad):
    result = editor.execute(operation="create", path=bad, content="x")
    assert not result.ok
    assert "escapes the vault" in result.error
    assert not (tmp_path / "outside.md").exists()


def test_absolute_path_is_rejected(editor, tmp_path):
    target = tmp_path / "abs.md"
    result = editor.execute(operation="create", path=str(target), content="x")
    assert not result.ok
    assert not target.exists()


def test_relative_vault_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    editor = FileEditor("vault")
    result = editor.execute(operation="create", path="a.md", content="hi")
    assert result.ok, result.error
    assert result.data["path"] == "a.md"
