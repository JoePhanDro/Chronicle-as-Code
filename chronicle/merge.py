"""Git merge driver for topic files (ADR 0008, point 3; issue #94).

Two working copies that change different fields of the same event merge without a conflict. Only a field that both
sides changed differently is a conflict. The driver merges against the common ancestor (%O), per topic, per event and
per field.

Decisions:
- A deletion on one side and a change on the other is a conflict, not a silent deletion.
- Events keep the order of our side; events only the other side added follow, in its order.
- A link (refs) removed by either side is removed. Links never conflict. The same holds for the techniques of an event.
- comments and other per-event fields follow the field rules above like every other field.

Git setup for a data repository (per clone, git does not share it):

    # .gitattributes
    *.yaml merge=chronicle

    git config merge.chronicle.name "Chronicle: Feldebene"
    git config merge.chronicle.driver "python -P -m chronicle.merge %O %A %B"

The app sets this itself (sync._driver_command); `-P` keeps the data folder, where git runs the driver, off the
module search path.

On a conflict the driver exits with 1 and leaves our version in %A. Git marks the file as conflicted.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

from pydantic import ValidationError

from .loader import TimelineError, read_topic_text
from .models import Event, Task, Timeline, Topic
from .store import (
    _event_document,
    _evidence_document,
    _load_document,
    _put,
    _read_model,
    _set_changed_fields,
    _task_document,
    _text,
    _atomic_write,
    _yaml,
)
from .yamlscan import MAX_YAML_BYTES, TOO_LARGE, describe_validation_error

# All topic-level fields merge field-wise. reporting, notifications and incident are optional blocks:
# they merge per subfield (BLOCK_FIELDS), and _apply_topic writes back only the stored form (empty blocks leave no key).
TOPIC_FIELDS = ("title", "kind", "summary")
BLOCK_FIELDS = ("reporting", "notifications", "incident")
EVENT_FIELDS = tuple(name for name in Event.model_fields if name != "key")
TASK_FIELDS = tuple(name for name in Task.model_fields if name != "key")
# Merged like refs: what either side adds is in, what either side removes is out. ADR 0017, point 3 names
# triggered_by explicitly; tags is a set in the model for the same reason (order and repeats carry no
# meaning), so two analysts tagging the same event must not conflict (issue #299).
SET_FIELDS = ("techniques", "entities", "triggered_by", "tags")


class MergeConflict(Exception):
    """Both sides changed the same thing differently. Nothing is merged for it."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("\n".join(problems))


def _three_way(base, ours, theirs, where: str, problems: list[str]):
    """The value that both sides agree on, or the one side that changed. Both changed differently: a conflict."""
    if ours == theirs:
        return ours
    if base == ours:
        return theirs
    if base == theirs:
        return ours
    problems.append(f"{where}: auf beiden Seiten unterschiedlich geändert")
    return ours


def _merge_block(name: str, base, ours, theirs, problems: list[str]):
    """An optional topic block (reporting, notifications, incident) merges per subfield, so changes to
    different fields on the two sides do not conflict (issue #225)."""
    if ours == theirs:
        return ours
    if base == ours:
        return theirs
    if base == theirs:
        return ours
    model = type(ours)
    # A missing block on the base side counts as "every field still at its default", so a default on one side
    # is not a change. The defaults are read from the model instead of instantiating it: Reporting has the
    # required fields regulation and known_at, and Notifications requires a channel, so `model()` raised a
    # ValidationError outside the try block below and the driver crashed instead of reporting a conflict
    # (issue #295).
    defaults = _field_defaults(model)
    values = {
        field: _three_way(
            (base.model_dump()[field] if base is not None else defaults[field]),
            getattr(ours, field),
            getattr(theirs, field),
            f"topic.{name}.{field}",
            problems,
        )
        for field in model.model_fields
    }
    try:
        return model.model_validate(values)
    except ValidationError as exc:
        problems.append(f"topic.{name}: {describe_validation_error(exc)}")
        return ours


def _field_defaults(model) -> dict:
    """The default of every field of a model, without constructing it (see _merge_block, issue #295)."""
    values = {}
    for name, field in model.model_fields.items():
        if field.default_factory is not None:
            values[name] = field.default_factory()
        elif field.is_required():
            values[name] = None  # nothing on the base side: only a real change can produce a value
        else:
            values[name] = field.default
    return values


def _merge_topic(base: Topic | None, ours: Topic, theirs: Topic, problems: list[str]) -> Topic:
    if ours.key != theirs.key:
        problems.append(f"Topic-Key: {ours.key!r} gegen {theirs.key!r}")
        return ours
    values = {
        name: _three_way(getattr(base, name) if base else None, getattr(ours, name), getattr(theirs, name),
                         f"topic.{name}", problems)
        for name in TOPIC_FIELDS
    }
    for name in BLOCK_FIELDS:
        values[name] = _merge_block(name, getattr(base, name) if base else None, getattr(ours, name),
                                    getattr(theirs, name), problems)
    return ours.model_copy(update=values)


def _merge_event(key: str, base: Event | None, ours: Event | None, theirs: Event | None,
                 problems: list[str]) -> Event | None:
    if ours == theirs:
        return ours
    if base == ours:
        return theirs
    if base == theirs:
        return ours
    if ours is None or theirs is None:
        problems.append(f"{key}: auf einer Seite gelöscht, auf der anderen geändert")
        return ours or theirs
    return ours.model_copy(update=_merge_fields(key, base, ours, theirs, problems))


def _merge_fields(key: str, base: Event | None, ours: Event, theirs: Event, problems: list[str]) -> dict:
    """The merged value of each field: three-way, except the set fields, which are merged like refs."""
    values = {
        name: _three_way(getattr(base, name) if base else None, getattr(ours, name), getattr(theirs, name),
                         f"{key}.{name}", problems)
        for name in EVENT_FIELDS if name not in SET_FIELDS
    }
    for name in SET_FIELDS:
        key = _set_key(name)
        values[name] = sorted(_merge_refs(getattr(base, name) if base else [], getattr(ours, name), getattr(theirs, name), key),
                              key=key)
    return values


def _set_key(name: str):
    """The identity of a set member: the value itself, or (type, value) for entities."""
    if name == "entities":
        return lambda item: (item.type, item.value)
    return lambda item: item


def _merge_refs(base: list, ours: list, theirs: list, key=lambda item: item) -> list:
    """Added by either side: in. Removed by either side: out. Order: ours first, then theirs."""
    base_keys = {key(item) for item in base}
    ours_keys = {key(item) for item in ours}
    theirs_keys = {key(item) for item in theirs}
    result, seen = [], set()
    for item in [*ours, *theirs]:
        item_key = key(item)
        if item_key in seen:
            continue
        seen.add(item_key)
        if item_key in base_keys and not (item_key in ours_keys and item_key in theirs_keys):
            continue
        result.append(item)
    return result


def _merge_events(base: list[Event], ours: list[Event], theirs: list[Event], problems: list[str]) -> list[Event]:
    """The events of our file in our order, then those that only their side has."""
    base_by_key = {event.key: event for event in base}
    ours_by_key = {event.key: event for event in ours}
    theirs_by_key = {event.key: event for event in theirs}
    pairs = [(key, ours_by_key[key], theirs_by_key.get(key)) for key in ours_by_key]
    pairs += [(key, None, event) for key, event in theirs_by_key.items() if key not in ours_by_key]
    merged = (_merge_event(key, base_by_key.get(key), ours_event, theirs_event, problems)
              for key, ours_event, theirs_event in pairs)
    return [event for event in merged if event is not None]


def _merge_task(key: str, base: Task | None, ours: Task | None, theirs: Task | None, problems: list[str]) -> Task | None:
    """One task merges like one event: equal or one-sided changes are taken, delete+change is a conflict."""
    if ours == theirs:
        return ours
    if base == ours:
        return theirs
    if base == theirs:
        return ours
    if ours is None or theirs is None:
        problems.append(f"task {key}: auf einer Seite gelöscht, auf der anderen geändert")
        return ours or theirs
    values = {
        name: _three_way(getattr(base, name) if base else None, getattr(ours, name), getattr(theirs, name),
                         f"task {key}.{name}", problems)
        for name in TASK_FIELDS
    }
    return ours.model_copy(update=values)


def _merge_tasks(base: list[Task], ours: list[Task], theirs: list[Task], problems: list[str]) -> list[Task]:
    """Tasks merge by key, like events: our order first, then tasks only the other side has."""
    base_by_key = {task.key: task for task in base}
    ours_by_key = {task.key: task for task in ours}
    theirs_by_key = {task.key: task for task in theirs}
    pairs = [(key, ours_by_key[key], theirs_by_key.get(key)) for key in ours_by_key]
    pairs += [(key, None, task) for key, task in theirs_by_key.items() if key not in ours_by_key]
    merged = (_merge_task(key, base_by_key.get(key), ours_task, theirs_task, problems)
              for key, ours_task, theirs_task in pairs)
    return [task for task in merged if task is not None]


def merge_timelines(base: Timeline | None, ours: Timeline, theirs: Timeline) -> Timeline:
    """Merge three versions of one topic file. Raises MergeConflict if a change cannot be merged."""
    problems: list[str] = []
    topic = _merge_topic(base.topic if base else None, ours.topic, theirs.topic, problems)
    events = _merge_events(base.events if base else [], ours.events, theirs.events, problems)
    refs = _merge_refs(base.refs if base else [], ours.refs, theirs.refs)
    tasks = _merge_tasks(base.tasks if base else [], ours.tasks, theirs.tasks, problems)
    if problems:
        raise MergeConflict(problems)
    try:
        return Timeline(topic=topic, events=events, refs=refs, tasks=tasks)
    except ValidationError as exc:
        raise MergeConflict([describe_validation_error(exc)]) from exc


def _apply_topic(section, ours: Topic, merged: Topic) -> None:
    if merged.title != ours.title:
        section["title"] = merged.title
    if merged.kind != ours.kind:
        section["kind"] = merged.kind
    if merged.summary != ours.summary:
        _put(section, "summary", _text(merged.summary) or None)
    for name in BLOCK_FIELDS:
        if getattr(merged, name) != getattr(ours, name):
            value = getattr(merged, name)
            if name == "incident":
                _put(section, name, value.stored() if value else None)
            else:
                _put(section, name, value.model_dump(mode="json", exclude_none=True) if value else None)


def _apply_event(item, ours: Event, merged: Event) -> None:
    if merged != ours:
        _set_changed_fields(item, ours, merged)
    if merged.evidence != ours.evidence:
        _put(item, "evidence", [_evidence_document(evidence) for evidence in merged.evidence] or None)


def _apply_events(document, ours: list[Event], merged: list[Event]) -> None:
    ours_by_key = {event.key: event for event in ours}
    merged_by_key = {event.key: event for event in merged}
    for item in list(document.get("events", [])):
        if item["key"] in merged_by_key:
            _apply_event(item, ours_by_key[item["key"]], merged_by_key[item["key"]])
        else:
            document["events"].remove(item)

    added = [_event_document(event) for event in merged if event.key not in ours_by_key]
    if added:
        document.setdefault("events", []).extend(added)
    if "events" in document and not document["events"]:
        del document["events"]


def _apply_tasks(document, ours: list[Task], merged: list[Task]) -> None:
    if merged == ours:
        return
    if merged:
        document["tasks"] = [_task_document(task) for task in merged]
    else:
        document.pop("tasks", None)


def _apply(document, ours: Timeline, merged: Timeline) -> None:
    """Write the merged values into our YAML document, so its comments and layout stay."""
    _apply_topic(document["topic"], ours.topic, merged.topic)
    if merged.refs != ours.refs:
        _put(document, "refs", list(merged.refs) or None)
    _apply_events(document, ours.events, merged.events)
    _apply_tasks(document, ours.tasks, merged.tasks)


def merge_texts(base_text: str, ours_text: str, theirs_text: str) -> str:
    """The merged text of a topic file. base_text is empty when both sides created the file."""
    base = _read_model(base_text) if base_text.strip() else None
    ours = _read_model(ours_text)
    theirs = _read_model(theirs_text)
    merged = merge_timelines(base, ours, theirs)

    document = _load_document(ours_text)
    _apply(document, ours, merged)
    stream = io.StringIO()
    _yaml().dump(document, stream)
    if len(stream.getvalue().encode("utf-8")) > MAX_YAML_BYTES:
        raise MergeConflict([f"Das Ergebnis des Zusammenführens würde die Grenze für eine Topic-Datei überschreiten ({TOO_LARGE})"])
    if _read_model(stream.getvalue()) != merged:
        raise MergeConflict(["Das zusammengeführte Ergebnis liest sich anders als berechnet."])
    return stream.getvalue()


def main(argv: list[str]) -> int:
    """Git calls the driver with the base (%O), our (%A) and their (%B) version. The result goes to %A."""
    base_path, ours_path, theirs_path = argv[:3]
    try:
        merged = merge_texts(read_topic_text(Path(base_path)),
                             read_topic_text(Path(ours_path)),
                             read_topic_text(Path(theirs_path)))
    except MergeConflict as exc:
        print("Chronicle: Konflikt, bitte von Hand auflösen:", file=sys.stderr)
        for problem in exc.problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    except TimelineError as exc:  # includes StoreError
        print(f"Chronicle: Datei nicht lesbar: {exc}", file=sys.stderr)
        return 1
    _atomic_write(Path(ours_path), merged.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
