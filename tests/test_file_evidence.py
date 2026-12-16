"""File mode (ADR 0008, issue #89): attachments are files in evidence/ and the topic file names them."""


import pytest
import yaml

from chronicle import repository
from chronicle.db import connect
from chronicle.evidence import check_file
from chronicle.models import Event
from chronicle.repository import Conflict, Invalid, NotFound

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
OTHER_PNG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 24


def attach(conn, folder, key, name, data, evidence_type="screenshot", description=""):
    return repository.add_evidence(conn, key, check_file(name, data), evidence_type, description,
                                   actor_id=None, ip="test", data_dir=folder)


def evidence_of(folder, key):
    document = yaml.safe_load((folder / "timeline.yaml").read_text(encoding="utf-8"))
    return next(item for item in document["events"] if item["key"] == key).get("evidence", [])


def test_an_attachment_is_a_file_in_evidence_and_named_in_the_topic_file(folder, conn):
    meta = attach(conn, folder, "analysis", "neu.png", PNG, description="Probe")

    assert (folder / "evidence" / "analysis" / "neu.png").read_bytes() == PNG
    assert evidence_of(folder, "analysis")[-1] == {"file": "evidence/analysis/neu.png", "type": "screenshot",
                                                   "description": "Probe"}
    assert meta["file"] == "evidence/analysis/neu.png"
    assert repository.get_event(conn, "analysis")["version"] == 2


def test_a_different_file_with_the_same_name_gets_a_number(folder, conn):
    attach(conn, folder, "analysis", "neu.png", PNG)
    attach(conn, folder, "analysis", "neu.png", OTHER_PNG)

    assert (folder / "evidence" / "analysis" / "neu-2.png").read_bytes() == OTHER_PNG
    assert (folder / "evidence" / "analysis" / "neu.png").read_bytes() == PNG


def test_the_same_file_twice_is_refused_and_nothing_is_written(folder, conn):
    attach(conn, folder, "analysis", "neu.png", PNG)
    before = (folder / "timeline.yaml").read_bytes()

    with pytest.raises(Invalid, match="bereits angehängt"):
        attach(conn, folder, "analysis", "neu.png", PNG)
    assert (folder / "timeline.yaml").read_bytes() == before
    assert not (folder / "evidence" / "analysis" / "neu-2.png").exists()


def test_an_unknown_event_is_refused(folder, conn):
    with pytest.raises(NotFound):
        attach(conn, folder, "gibt-es-nicht", "neu.png", PNG)


def test_an_unknown_type_is_refused(folder, conn):
    with pytest.raises(Invalid, match="Evidence-Typ"):
        attach(conn, folder, "analysis", "neu.png", PNG, evidence_type="video")


def test_a_change_outside_the_app_refuses_the_attachment_and_removes_its_file(folder, conn):
    path = folder / "timeline.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "\n# von Hand\n", encoding="utf-8")

    with pytest.raises(Conflict, match="außerhalb"):
        attach(conn, folder, "analysis", "neu.png", PNG)
    assert not (folder / "evidence" / "analysis" / "neu.png").exists()


def test_deleting_an_attachment_removes_its_entry_and_file(folder, conn):
    meta = attach(conn, folder, "analysis", "neu.png", PNG)

    repository.delete_evidence(conn, meta["id"], actor_id=None, ip="test", data_dir=folder)

    assert "evidence/analysis/neu.png" not in [item["file"] for item in evidence_of(folder, "analysis")]
    assert not (folder / "evidence" / "analysis" / "neu.png").exists()


def test_an_attachment_survives_an_edit_of_its_event(folder, conn):
    attach(conn, folder, "analysis", "neu.png", PNG)
    current = repository.get_event(conn, "analysis")
    data = {k: current[k] for k in ("key", "t0", "phase", "actor", "system", "action", "status", "triggered_by",
                                    "details")}
    data["action"] = "geändert"
    repository.update_event(conn, "analysis", Event.model_validate(data), current["topics"], current["version"],
                            actor_id=None, ip="test", data_dir=folder)

    assert "evidence/analysis/neu.png" in [item["file"] for item in evidence_of(folder, "analysis")]
    assert any(item["file"] == "evidence/analysis/neu.png" for item in repository.get_event(conn, "analysis")["evidence"])


def test_the_api_uploads_and_deletes_an_attachment_in_file_mode(tmp_path, folder, monkeypatch):
    from fastapi.testclient import TestClient

    from chronicle import accounts, security
    from chronicle.api import create_app

    monkeypatch.setenv("CHRONICLE_COOKIE_SECURE", "0")
    setup = connect(tmp_path / "chronicle.db")
    accounts.create_user(setup, "anna", security.hash_password("correct horse battery"), "analyst")
    setup.close()
    client = TestClient(create_app(tmp_path / "chronicle.db", data_dir=folder))
    response = client.post("/api/v1/auth/login", json={"username": "anna", "password": "correct horse battery"})
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]

    uploaded = client.post("/api/v1/events/analysis/evidence", files={"file": ("api.png", PNG, "image/png")},
                           data={"type": "screenshot", "description": ""})
    assert uploaded.status_code == 201, uploaded.text
    assert (folder / "evidence" / "analysis" / "api.png").read_bytes() == PNG

    deleted = client.delete(f"/api/v1/evidence/{uploaded.json()['id']}")
    assert deleted.status_code == 204, deleted.text
    assert not (folder / "evidence" / "analysis" / "api.png").exists()


def test_a_missing_attachment_does_not_block_a_write(folder, conn):
    """A device without the attachments keeps working; check still reports the file (issue #296).

    ADR 0008 says a device without synced attachments "shows events with missing evidence". The index insisted on
    the file being there, so one missing file made every write that rebuilds the index fail — creating an event,
    linking one, a task, a topic change and "Neu laden".
    """
    from chronicle.check import check_folder

    missing = folder / "evidence" / "siem-alert.png"
    assert missing.is_file()
    missing.unlink()

    # the write path keeps working
    repository.create_event(conn, Event.model_validate({
        "key": "nach-fehlen", "t0": "2026-11-08T10:00:00+01:00", "phase": "Activity", "actor": "Analyst",
        "action": "Trotz fehlendem Anhang", "status": "open"}),
        ["inc-2026-042"], actor_id=None, ip="test", data_dir=folder)
    assert repository.get_event(conn, "nach-fehlen") is not None

    # the missing file keeps its row, so the event still names it, and the next index fills it in
    evidence = [item for item in repository.get_event(conn, "siem-alert")["evidence"] if item["file"] == "evidence/siem-alert.png"]
    assert len(evidence) == 1 and evidence[0]["sha256"] is None

    # chronicle check stays strict: it reports the file
    problems = check_folder(folder)
    assert any("Datei fehlt" in problem for problem in problems), problems


def test_a_new_attachment_is_owner_only(folder, conn):
    """Attachments are the most sensitive content, so they are not world-readable (issue #307)."""
    import stat

    added = attach(conn, folder, "analysis", "neu.png", PNG)

    path = folder / added["file"]
    assert path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_removing_an_attachment_keeps_a_file_another_event_names(folder, conn):
    """Two events may name the same path, so the file only goes when nothing else refers to it (issue #307).

    Deleting it anyway made the other event name a missing file: check failed and every write that rebuilds the
    index was blocked.
    """
    # a second event names the file of "siem-alert" as well
    text = (folder / "timeline.yaml").read_text(encoding="utf-8")
    marker = "    actor: Threat Intel Feed\n"  # belongs to the event feed-cve
    assert marker in text
    entry = "    evidence:\n      - file: evidence/siem-alert.png\n        type: screenshot\n"
    (folder / "timeline.yaml").write_text(text.replace(marker, marker + entry, 1), encoding="utf-8")
    from chronicle.importer import import_folder

    import_folder(folder.parent / "chronicle.db", folder)

    shared = folder / "evidence" / "siem-alert.png"
    assert shared.is_file()
    evidence_id = conn.execute(
        "SELECT evidence.pk FROM evidence JOIN events ON events.pk = evidence.event_pk "
        "WHERE events.key = 'siem-alert' AND evidence.file = 'evidence/siem-alert.png'"
    ).fetchone()["pk"]

    repository.delete_evidence(conn, evidence_id, actor_id=None, ip="test", data_dir=folder)

    assert shared.is_file()
    assert repository.get_event(conn, "feed-cve")["evidence"]


def test_deleting_an_event_removes_its_unreferenced_attachments(folder, conn):
    """A deleted event left its attachments with no name at all — the very state ADR 0020 calls an error."""
    from chronicle.check import check_folder

    assert (folder / "evidence" / "siem-alert.png").is_file()

    repository.delete_event(conn, "siem-alert", actor_id=None, ip="test", data_dir=folder)

    assert not (folder / "evidence" / "siem-alert.png").exists()
    assert not (folder / "evidence" / "siem-alert").exists()  # the empty folder goes with it
    assert check_folder(folder) == []


def test_deleting_a_topic_removes_the_attachments_of_its_events(folder_with_b):
    """The attachments of a deleted topic's events go with it; a second topic keeps the folder valid."""
    from chronicle.check import check_folder
    from chronicle.db import connect as open_db

    folder = folder_with_b
    conn = open_db(folder.parent / "chronicle.db")
    try:
        repository.delete_topic(conn, "inc-2026-042", actor_id=None, ip="test", data_dir=folder)
    finally:
        conn.close()

    assert not (folder / "evidence" / "siem-alert.png").exists()
    assert not (folder / "evidence" / "waf-block.png").exists()
    assert check_folder(folder) == []


def test_check_reports_an_orphaned_attachment(folder, conn):
    """Nothing used to look at evidence/ itself, so an orphan was invisible (issue #300)."""
    from chronicle.check import check_folder

    orphan = folder / "evidence" / "niemand.png"
    orphan.write_bytes(PNG)

    problems = check_folder(folder)
    assert any("verwaist" in problem for problem in problems), problems
