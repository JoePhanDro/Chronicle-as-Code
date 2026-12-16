"""Sprache der Oberfläche umschaltbar de/en (issue #220): Cookie chronicle.lang pro Betrachter,
Accept-Language als Fallback, fehlende Übersetzungen fallen auf Deutsch zurück. Berichte bleiben deutsch.
"""

import pytest
from fastapi.testclient import TestClient

from chronicle import accounts, i18n, security
from chronicle.db import connect
from tests.conftest import app_for, import_example

PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def insecure_cookies(monkeypatch):
    monkeypatch.setenv("CHRONICLE_COOKIE_SECURE", "0")


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "i18n.db"
    conn = connect(path)
    accounts.create_user(conn, "anna", security.hash_password(PASSWORD), "analyst")
    conn.close()
    import_example(path)
    return path


def login(db_path, username="anna", **client_kwargs):
    client = TestClient(app_for(db_path), **client_kwargs)
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return client


def test_default_is_german(db_path):
    client = login(db_path)
    page = client.get("/events")
    assert page.status_code == 200
    assert '<html lang="de">' in page.text
    assert "Ereignisse" in page.text and "Einstellungen" in page.text


def test_cookie_switches_the_interface_to_english(db_path):
    client = login(db_path)
    client.cookies.set(i18n.LANG_COOKIE, "en")
    page = client.get("/events")
    assert '<html lang="en">' in page.text
    assert ">Events</h1>" in page.text and ">Settings</" in page.text
    assert ">Ereignisse</h1>" not in page.text
    # the settings dialog offers the language choice
    assert 'name="lang"' in page.text and 'value="en"' in page.text and "English" in page.text


def test_accept_language_is_not_auto_detected(db_path):
    # The switch is explicit (settings dialog); without the cookie the UI stays German even for an en browser.
    client = login(db_path, headers={"Accept-Language": "en-US,en;q=0.9"})
    assert '<html lang="de">' in client.get("/topics").text
    assert ">Ereignisse</" in client.get("/topics").text or ">Topics</h1>" in client.get("/topics").text


def test_cookie_wins_over_accept_language(db_path):
    client = login(db_path, headers={"Accept-Language": "en-US,en;q=0.9"})
    client.cookies.set(i18n.LANG_COOKIE, "de")
    assert '<html lang="de">' in client.get("/events").text


def test_unknown_cookie_value_stays_german(db_path):
    client = login(db_path, headers={"Accept-Language": "en"})
    client.cookies.set(i18n.LANG_COOKIE, "fr")
    assert '<html lang="de">' in client.get("/events").text


def test_missing_translation_falls_back_to_german():
    token = i18n.current_lang.set("en")
    try:
        assert i18n.t("Ein noch nicht übersetzter Text") == "Ein noch nicht übersetzter Text"
        assert i18n.t("Ereignisse") == "Events"
    finally:
        i18n.current_lang.reset(token)
    assert i18n.t("Ereignisse") == "Ereignisse"


def test_login_page_switches_too(db_path):
    client = TestClient(app_for(db_path))
    client.cookies.set(i18n.LANG_COOKIE, "en")
    page = client.get("/login")
    assert '<html lang="en">' in page.text and ">Sign in</" in page.text


def test_dashboard_view_switches_but_reports_stay_german(db_path):
    client = login(db_path)
    client.cookies.set(i18n.LANG_COOKIE, "en")
    dashboard = client.get("/topics/inc-2026-042/dashboard?embed=1")
    assert dashboard.status_code == 200
    assert "No event selected" in dashboard.text  # dashboard JS strings switch

    # the report is a document and stays German (reports page is admin-only)
    conn = connect(db_path)
    accounts.create_user(conn, "chef", security.hash_password(PASSWORD), "admin")
    conn.close()
    admin = login(db_path, "chef")
    admin.cookies.set(i18n.LANG_COOKIE, "en")
    report = admin.get("/reports/inc-2026-042")
    assert report.status_code == 200
    assert "Erkannt durch:" in report.text


def test_every_template_text_has_an_english_entry():
    """The catalog falls back to German silently, so a missing entry is invisible in the English UI.

    Without this test a new template lost its translation and nobody noticed (issue #310). The keys are
    read from the template AST, so only real `t(...)` calls count — not CSS selectors or JavaScript.
    """
    import pathlib

    from jinja2 import Environment, nodes

    from chronicle import i18n

    env = Environment()
    templates = pathlib.Path(i18n.__file__).parent / "templates"
    keys = set()
    for path in sorted(templates.glob("*.html")):
        ast = env.parse(path.read_text(encoding="utf-8"))
        for call in ast.find_all(nodes.Call):
            function = call.node
            if (isinstance(function, nodes.Name) and function.name == "t"
                    and len(call.args) == 1 and isinstance(call.args[0], nodes.Const)):
                keys.add(call.args[0].value)

    assert keys, "no t() calls found — the extraction broke, not the translations"
    missing = sorted(key for key in keys if key not in i18n.EN)
    assert not missing, "no English entry for: " + ", ".join(repr(key) for key in missing)


def test_admin_pages_switch_to_english(tmp_path):
    """The admin area set no language, so it stayed German with chronicle.lang=en (issue #310)."""
    from chronicle.db import connect as open_db

    path = tmp_path / "i18n-admin.db"
    conn = open_db(path)
    accounts.create_user(conn, "root", security.hash_password(PASSWORD), "admin")
    conn.close()
    import_example(path)

    client = TestClient(app_for(path))
    response = client.post("/api/v1/auth/login", json={"username": "root", "password": PASSWORD})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    client.cookies.set(i18n.LANG_COOKIE, "en")

    for page, heading in (("/admin/users", ">Users</h1>"), ("/admin/audit", ">Audit log</h1>")):
        response = client.get(page)
        assert response.status_code == 200, page
        assert '<html lang="en">' in response.text, page
        assert heading in response.text, page
        assert ">Benutzer</h1>" not in response.text, page
