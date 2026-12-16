"""What every change of the data folder shares: one lock for the whole step, a rollback of the files, and the link
lines (refs) of other topics (ADR 0008, issue #126)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path

from .errors import APPLY_HINT, Conflict, Invalid, NotFound, changed_outside, not_in_a_file
from .loader import TOPIC_FILE_PATTERNS, TimelineError
from .store import (
    StoreError,
    require_no_link,
    VersionConflict,
    folder_lock,
    restore_file,
    set_ref_in_file,
    start_recording_writes,
    stop_recording_writes,
)


def recorded_version(conn: sqlite3.Connection, path: str) -> str:
    row = conn.execute("SELECT sha256 FROM source_files WHERE path = ?", (path,)).fetchone()
    if row is None:
        raise Conflict(f"{path} ist im Index nicht bekannt. {APPLY_HINT}")
    return row["sha256"]


@contextmanager
def all_or_nothing(data_dir: Path) -> Iterator[list[Path]]:
    """Run a change of the data folder as one step: the files are written, the index follows (ADR 0008).

    If anything fails, the files this block wrote go back to how they were read, and the files it created are
    removed. The yielded list collects those created files. An index that refuses the folder is reported as Invalid.
    The folder stays locked for the whole block: a change that runs meanwhile would otherwise be taken back by the
    rollback of this one (issue #126).

    The rollback only touches files this block wrote (issue #298). The lock holds between Chronicle processes only;
    an editor, a `git pull`, a sync client or a generator does not take it. A file that merely appeared in the folder
    while the block ran belongs to one of them and is left alone, instead of being deleted or overwritten with the
    state from the start of the block.
    """
    with _folder_lock_or_message(data_dir):
        before = {path.absolute(): path.read_bytes()
                  for pattern in TOPIC_FILE_PATTERNS for path in data_dir.rglob(pattern)}
        created: list[Path] = []
        written = start_recording_writes()
        try:
            yield created
        except StoreError as exc:
            _restore_folder(before, written, created)
            raise Invalid(str(exc)) from exc
        except TimelineError as exc:
            _restore_folder(before, written, created)
            raise Invalid(f"Nichts wurde geändert, weil der Datenordner nicht gültig ist:\n{exc}") from exc
        except OSError as exc:
            # Full disk, a read-only mount, an I/O error on a share, too many open files (issue #306). The rollback
            # has already put the files back, so the only thing missing was a message the operator can act on.
            _restore_folder(before, written, created)
            raise Invalid(_write_problem(exc)) from exc
        except BaseException:
            _restore_folder(before, written, created)
            raise
        finally:
            stop_recording_writes()


@contextmanager
def _folder_lock_or_message(data_dir: Path) -> Iterator[None]:
    """Take the folder lock, and report a folder that cannot even be opened as Invalid instead of OSError."""
    try:
        with folder_lock(data_dir):
            yield
    except OSError as exc:
        raise Invalid(_write_problem(exc)) from exc


def _write_problem(exc: OSError) -> str:
    """A message for a failing write that names the file and the reason instead of a stack trace (issue #306)."""
    name = exc.filename or (exc.filename2 if isinstance(exc.filename2, str) else None)
    reason = exc.strerror or exc.__class__.__name__
    where = f" ({name})" if name else ""
    return f"Nichts wurde geändert: Der Datenordner ließ sich nicht schreiben{where}: {reason}."


def _restore_folder(before: Mapping[Path, bytes], written: Mapping[str, str], created: Sequence[Path]) -> None:
    """Put back what this block wrote and remove what it created — nothing else."""
    # A restore is a write of its own, so stop recording before the first one.
    stop_recording_writes()
    untouched = {path.absolute() for path in created}
    for name in written:
        path = Path(name)
        if path in before:
            if not path.exists() or path.read_bytes() != before[path]:
                restore_file(path, before[path])
        else:
            untouched.add(path)
    for path in untouched:
        path.unlink(missing_ok=True)


def remove_orphaned_attachments(conn: sqlite3.Connection, files: Iterable[str], data_dir: Path) -> list[str]:
    """Delete the attachment files of the given paths that no event names any more (issue #300).

    A deleted event or topic left every one of its attachments in `evidence/`: no file named them any more, which
    is exactly what ADR 0020 calls a check error, and they kept sitting in the vault repository and in its history.
    A file another event still names stays (issue #307), and so does one that would lead through a link.
    """
    removed: list[str] = []
    evidence_root = (data_dir / "evidence").resolve()
    for relative in sorted(set(files)):
        if not relative:
            continue
        if conn.execute("SELECT 1 FROM evidence WHERE file = ? LIMIT 1", (relative,)).fetchone() is not None:
            continue
        target = data_dir / relative
        try:
            require_no_link(data_dir, target.parent)
        except StoreError:
            continue
        try:
            target.unlink(missing_ok=True)
        except OSError:
            continue
        removed.append(relative)
        # the per-event folder disappears with its last file; the evidence folder itself stays
        folder = target.parent
        try:
            if folder.resolve() != evidence_root and not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            pass
    return removed


def linked_elsewhere(conn: sqlite3.Connection, key: str) -> list[str]:
    """The topics an event is linked to besides its home topic, i.e. where it appears under refs."""
    return [item["key"] for item in conn.execute(
        "SELECT topics.key FROM topic_events JOIN topics ON topics.pk = topic_events.topic_pk "
        "JOIN events ON events.pk = topic_events.event_pk WHERE events.key = ? AND topics.key != events.home_topic "
        "ORDER BY topics.key",
        (key,),
    ).fetchall()]


def file_of_event(conn: sqlite3.Connection, key: str) -> str:
    """The path (relative to the data folder) of the file that holds the event."""
    located = conn.execute("SELECT path FROM event_files WHERE event_key = ?", (key,)).fetchone()
    if located is None:
        raise Invalid(not_in_a_file(f"Event {key!r}"))
    return located["path"]


def file_of_topic(conn: sqlite3.Connection, key: str) -> str:
    """The path (relative to the data folder) of the file of the topic."""
    located = conn.execute("SELECT path FROM topic_files WHERE topic_key = ?", (key,)).fetchone()
    if located is None:
        raise NotFound(not_in_a_file(f"Topic {key!r}"))
    return located["path"]


@contextmanager
def store_change(path: str, outcome: str, *, also_invalid: tuple[type[Exception], ...] = ()) -> Iterator[None]:
    """A change of a topic file. A file that changed outside Chronicle is a Conflict naming `outcome`; any other
    refusal of the store is Invalid."""
    try:
        yield
    except VersionConflict as exc:
        raise changed_outside(path, outcome, exc) from exc
    except (StoreError, *also_invalid) as exc:
        raise Invalid(str(exc)) from exc


def change_link(conn: sqlite3.Connection, key: str, topic_key: str, *, present: bool, data_dir: Path) -> None:
    path = file_of_topic(conn, topic_key)
    with store_change(path, "Der Verweis wurde nicht geändert"):
        set_ref_in_file(data_dir / path, key, present=present, expected_version=recorded_version(conn, path))


def change_links(conn: sqlite3.Connection, key: str, *, add, remove, data_dir: Path) -> None:
    """Link an event to topics (add) and unlink it from topics (remove). Each change is one topic file."""
    for topic_key in sorted(add):
        change_link(conn, key, topic_key, present=True, data_dir=data_dir)
    for topic_key in sorted(remove):
        change_link(conn, key, topic_key, present=False, data_dir=data_dir)
