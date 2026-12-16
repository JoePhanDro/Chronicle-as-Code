"""The write itself: version check right before the rename, the folder flushed, no leftovers (issue #305)."""

import os

import pytest

from chronicle import store
from chronicle.store import VersionConflict, file_version


def test_a_change_that_arrives_before_the_rename_is_a_conflict(tmp_path):
    """The version is compared twice: on entry and directly before the rename (issue #305)."""
    path = tmp_path / "topic.yaml"
    path.write_text("alt\n", encoding="utf-8")
    version = file_version(path)
    # the version was read before this change from outside
    path.write_text("fremd\n", encoding="utf-8")

    with pytest.raises(VersionConflict, match="inzwischen geändert"):
        store._atomic_write(path, b"unser text\n", expect=version)

    # the change from outside is not overwritten, and no temporary file is left behind
    assert path.read_text(encoding="utf-8") == "fremd\n"
    assert [item.name for item in tmp_path.iterdir() if item.name.endswith(".tmp")] == []


def test_an_edit_that_arrives_during_the_write_stays_on_disk(folder, monkeypatch):
    """Parsing and dumping take seconds on a large file; an edit in that window used to be overwritten silently."""
    path = folder / "timeline.yaml"
    version = file_version(path)
    original = store._load_document

    def load_and_let_someone_else_write(text):
        document = original(text)
        # an editor, a `git pull` or a sync client writes while this change is still being prepared
        path.write_text(path.read_text(encoding="utf-8") + "\n# von außen nachgetragen\n", encoding="utf-8")
        return document

    monkeypatch.setattr(store, "_load_document", load_and_let_someone_else_write)

    with pytest.raises(VersionConflict):
        store.set_ref_in_file(path, "proj-1", present=True, expected_version=version)

    assert "# von außen nachgetragen" in path.read_text(encoding="utf-8")


def test_stale_temporary_files_are_found_and_fresh_ones_left_alone(tmp_path):
    """A killed write leaves `.name.<hex>.tmp` behind; only old ones are safe to touch (issue #305)."""
    old = tmp_path / ".timeline.yaml.abcdef.tmp"
    old.write_text("rest", encoding="utf-8")
    fresh = tmp_path / ".other.yaml.123456.tmp"
    fresh.write_text("läuft noch", encoding="utf-8")
    nested = tmp_path / "checklists"
    nested.mkdir()
    (nested / ".vorlage.yaml.999999.tmp").write_text("rest", encoding="utf-8")

    # everything is fresh right now
    assert store.stale_temporary_files(tmp_path) == []

    long_ago = 2 * 3600
    for path in (old, nested / ".vorlage.yaml.999999.tmp"):
        stamp = path.stat().st_mtime - long_ago
        os.utime(path, (stamp, stamp))

    found = store.stale_temporary_files(tmp_path)
    assert [path.name for path in found] == [".timeline.yaml.abcdef.tmp", ".vorlage.yaml.999999.tmp"]
    assert fresh not in found


def test_a_write_keeps_the_mode_of_the_file(tmp_path):
    path = tmp_path / "topic.yaml"
    path.write_text("alt\n", encoding="utf-8")
    path.chmod(0o640)

    store._atomic_write(path, b"neu\n")

    assert path.read_text(encoding="utf-8") == "neu\n"
    assert (path.stat().st_mode & 0o777) == 0o640
