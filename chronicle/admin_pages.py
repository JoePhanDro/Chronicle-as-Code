"""Admin pages: accounts, password reset, login unlock, deleted events and the audit log. Admins only.

Every change calls the same functions as the API (chronicle.administration), so both paths follow the same rules.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from . import accounts, administration, i18n, reading_lock, repository, security
from .auth import Auth, client_ip
from .pages import TEMPLATES
from .page_routes.common import WRITER_ROLES

ROLES = list(accounts.ROLES)
AUDIT_LIMIT = 200


def _render(request: Request, template: str, user: dict, status_code: int = 200, **context) -> HTMLResponse:
    """Render an admin page in the language of the browser and with the flags every page gets.

    Without the language switch the whole admin area stayed German even with `chronicle.lang=en`
    (issue #310). `page_routes.common.render` does the same for the rest of the interface.
    """
    lang = i18n.language_of(request)
    token = i18n.current_lang.set(lang)
    try:
        return TEMPLATES.TemplateResponse(
            request,
            template,
            {"user": user, "can_write": user["role"] in WRITER_ROLES, "lang": lang, **context},
            status_code=status_code,
        )
    finally:
        i18n.current_lang.reset(token)


def _forbidden(request: Request, user: dict) -> Response:
    return _render(request, "forbidden.html", user, status_code=403)


def _render_home(request: Request, user: dict, status_code: int = 200, errors: str | None = None) -> Response:
    return _render(request, "home.html", user, status_code=status_code, errors=errors)


def _render_users(request: Request, conn: sqlite3.Connection, user: dict, status_code: int = 200,
                  errors: str | None = None) -> Response:
    return _render(
        request,
        "admin_users.html",
        user,
        status_code=status_code,
        users=accounts.list_users(conn),
        roles=ROLES,
        errors=errors,
    )


def _error_status(exc: Exception) -> int:
    if isinstance(exc, repository.NotFound):
        return 404
    if isinstance(exc, repository.Conflict):
        return 409
    return 422


def make_admin_pages(get_conn: Callable[..., Iterator[sqlite3.Connection]], auth: Auth) -> APIRouter:
    router = APIRouter()

    def ok_csrf(user: dict, token: str | None) -> bool:
        return security.tokens_equal(token, user["csrf_token"])

    @router.get("/admin/users", response_class=HTMLResponse)
    def users_page(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
        user = auth.page_session(request, conn)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if user["role"] != "admin":
            return _forbidden(request, user)
        return _render_users(request, conn, user)

    @router.post("/admin/users/new", response_class=HTMLResponse)
    async def create_user_page(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
        user = auth.page_session(request, conn)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        form = await request.form()
        if user["role"] != "admin" or not ok_csrf(user, form.get("csrf_token")):
            return _forbidden(request, user)
        try:
            administration.create_account(
                conn, user["id"], (form.get("username") or "").strip(), form.get("password") or "",
                form.get("role") or "viewer", client_ip(request),
            )
        except repository.RepositoryError as exc:
            return _render_users(request, conn, user, status_code=_error_status(exc), errors=str(exc))
        return RedirectResponse("/admin/users", status_code=303)

    @router.post("/admin/users/{user_id}", response_class=HTMLResponse)
    async def update_user_page(user_id: int, request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
        user = auth.page_session(request, conn)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        form = await request.form()
        if user["role"] != "admin" or not ok_csrf(user, form.get("csrf_token")):
            return _forbidden(request, user)
        target = accounts.get_user(conn, user_id)
        if target is None:
            return _render_users(request, conn, user, status_code=404, errors="Benutzer nicht gefunden")

        # Only send what actually changes, so that an unchanged row does not end sessions.
        role = form.get("role") or target["role"]
        active = "active" in form
        try:
            administration.update_account(
                conn, user["id"], user_id, client_ip(request),
                role=role if role != target["role"] else None,
                active=active if active != bool(target["active"]) else None,
            )
        except repository.RepositoryError as exc:
            return _render_users(request, conn, user, status_code=_error_status(exc), errors=str(exc))
        return RedirectResponse("/admin/users", status_code=303)

    @router.post("/admin/users/{user_id}/password", response_class=HTMLResponse)
    async def reset_password_page(user_id: int, request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
        user = auth.page_session(request, conn)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        form = await request.form()
        if user["role"] != "admin" or not ok_csrf(user, form.get("csrf_token")):
            return _forbidden(request, user)
        try:
            administration.update_account(conn, user["id"], user_id, client_ip(request), password=form.get("password") or "")
        except repository.RepositoryError as exc:
            return _render_users(request, conn, user, status_code=_error_status(exc), errors=str(exc))
        return RedirectResponse("/admin/users", status_code=303)

    @router.post("/admin/users/{user_id}/unlock", response_class=HTMLResponse)
    async def unlock_user_page(user_id: int, request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
        user = auth.page_session(request, conn)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        form = await request.form()
        if user["role"] != "admin" or not ok_csrf(user, form.get("csrf_token")):
            return _forbidden(request, user)
        try:
            administration.unlock_account(conn, user["id"], user_id, client_ip(request))
        except repository.RepositoryError as exc:
            return _render_users(request, conn, user, status_code=_error_status(exc), errors=str(exc))
        return RedirectResponse("/admin/users", status_code=303)

    # The reading lock is set in the Einstellungen dialog, so these forms answer with the home page.
    @router.post("/admin/sperre", response_class=HTMLResponse)
    async def set_lock_page(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
        user = auth.page_session(request, conn)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        form = await request.form()
        if user["role"] != "admin" or not ok_csrf(user, form.get("csrf_token")):
            return _forbidden(request, user)
        try:
            reading_lock.set_lock(conn, form.get("password") or "", user["id"], client_ip(request))
        except repository.RepositoryError as exc:
            return _render_home(request, user, status_code=_error_status(exc), errors=str(exc))
        return RedirectResponse("/", status_code=303)

    @router.post("/admin/sperre/aufheben", response_class=HTMLResponse)
    async def clear_lock_page(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
        user = auth.page_session(request, conn)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        form = await request.form()
        if user["role"] != "admin" or not ok_csrf(user, form.get("csrf_token")):
            return _forbidden(request, user)
        reading_lock.clear_lock(conn, user["id"], client_ip(request))
        return RedirectResponse("/", status_code=303)

    @router.get("/admin/audit", response_class=HTMLResponse)
    def audit_page(
        request: Request,
        action: str = "",
        actor: str = "",
        day: str = "",
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        user = auth.page_session(request, conn)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        if user["role"] != "admin":
            return _forbidden(request, user)

        since = None
        error = None
        if day:
            try:
                since = int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=UTC).timestamp())
            except ValueError:
                error = "Das Datum muss im Format JJJJ-MM-TT sein"
        entries = accounts.list_audit(conn, limit=AUDIT_LIMIT, action=action or None, actor=actor or None, since=since)
        for entry in entries:
            entry["when"] = datetime.fromtimestamp(entry["ts"], UTC).strftime("%Y-%m-%d %H:%M:%S")
        return _render(
            request,
            "admin_audit.html",
            user,
            entries=entries,
            action=action,
            actor=actor,
            day=day,
            errors=error,
            limit=AUDIT_LIMIT,
        )

    return router
