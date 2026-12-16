"""The backup copies the index and the operations file, owner-only, and refuses to overwrite (issue #89)."""

import sqlite3
import stat
from pathlib import Path

import pytest

from chronicle.backup import BackupError, backup_database, main
from chronicle.db import ops_path


def test_the_backup_holds_the_index_and_the_operations_file(conn, folder, tmp_path):
    target = tmp_path / "copy" / "chronicle.db"
    written = backup_database(folder.parent / "chronicle.db", target)

    assert written == target
    assert ops_path(target).is_file()
    copy = sqlite3.connect(target)
    assert copy.execute("SELECT COUNT(*) FROM events").fetchone()[0] > 0
    copy.close()
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_a_missing_database_is_refused(tmp_path):
    with pytest.raises(BackupError, match="nicht gefunden"):
        backup_database(tmp_path / "gibt-es-nicht.db", tmp_path / "copy.db")


def test_an_existing_target_is_never_overwritten(conn, folder, tmp_path):
    target = tmp_path / "copy.db"
    target.write_bytes(b"alt")
    with pytest.raises(BackupError, match="existiert bereits"):
        backup_database(folder.parent / "chronicle.db", target)
    assert target.read_bytes() == b"alt"


def test_a_file_that_is_no_database_leaves_no_copy_behind(tmp_path):
    source = tmp_path / "kaputt.db"
    source.write_bytes(b"das ist keine Datenbank" * 100)
    target = tmp_path / "copy.db"
    with pytest.raises(BackupError, match="Backup fehlgeschlagen"):
        backup_database(source, target)
    assert not target.exists()


def test_the_command_writes_a_timestamped_file_into_a_folder(conn, folder, tmp_path, capsys):
    out = tmp_path / "backups"
    out.mkdir()
    assert main(["--db", str(folder.parent / "chronicle.db"), "--out", str(out)]) == 0
    written = capsys.readouterr().out.split(": ", 1)[1].strip()
    assert written.startswith(str(out / "chronicle-")) and Path(written).is_file()
    assert ops_path(Path(written)).is_file()


def test_the_command_reports_an_error_with_exit_code_1(tmp_path, capsys):
    assert main(["--db", str(tmp_path / "fehlt.db"), "--out", str(tmp_path / "copy.db")]) == 1
    assert "Fehler" in capsys.readouterr().err


def test_restoring_needs_both_files_or_the_accounts_are_gone(conn, folder, tmp_path):
    """The documented restore copies the index and the operations file (issue #294).

    Copying only the index leaves an empty account store: /setup would ask for a new admin and the audit log
    would be gone. This test pins that, so the README step cannot silently lose the operations file again.
    """
    from chronicle import accounts, security
    from chronicle.db import connect

    database = folder.parent / "chronicle.db"
    accounts.create_user(conn, "anna", security.hash_password("correct horse battery"), "admin")
    accounts.audit(conn, "user_created", target="anna")
    backup = tmp_path / "backup"
    backup.mkdir()
    written = backup_database(database, backup / "chronicle.db")

    # Restore into an empty /db with the index only: the accounts and the audit log are missing.
    index_only = tmp_path / "index-only" / "chronicle.db"
    index_only.parent.mkdir()
    index_only.write_bytes(written.read_bytes())
    restored = connect(index_only)
    try:
        assert accounts.count_users(restored) == 0
    finally:
        restored.close()

    # Restore both files, as the README describes: accounts and audit log are back.
    both = tmp_path / "both" / "chronicle.db"
    both.parent.mkdir()
    for suffix in ("db", "ops.db"):
        source = ops_path(written) if suffix == "ops.db" else written
        target = ops_path(both) if suffix == "ops.db" else both
        target.write_bytes(source.read_bytes())
    restored = connect(both)
    try:
        assert accounts.count_users(restored) == 1
        assert [row["action"] for row in restored.execute("SELECT action FROM ops.audit_log")] == ["user_created"]
    finally:
        restored.close()
