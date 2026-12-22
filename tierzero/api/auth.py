"""Demo sign-in: pick a person, get a signed cookie. There are no passwords, so this is for local use only."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response

from tierzero.config import Settings
from tierzero.mockdir.directory import Directory, Person
from tierzero.online import Online
from tierzero.runtime import Runtime

COOKIE = "tierzero_session"
LIFETIME = 12 * 3600


def _sign(secret: str, value: str) -> str:
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def issue(secret: str, employee_id: str, at: float | None = None) -> str:
    value = f"{employee_id}.{int(at or time.time()) + LIFETIME}"
    return f"{value}.{_sign(secret, value)}"


def read(secret: str, cookie: str) -> str | None:
    """The employee id in a valid, unexpired cookie."""
    value, _, signature = cookie.rpartition(".")
    if not hmac.compare_digest(_sign(secret, value), signature):
        return None
    employee_id, _, expires = value.partition(".")
    return employee_id if int(expires) > time.time() else None


def set_cookie(response: Response, settings: Settings, employee_id: str) -> None:
    response.set_cookie(
        COOKIE,
        issue(settings.session_secret, employee_id),
        max_age=LIFETIME,
        httponly=True,
        samesite="strict",
        secure=settings.portal_url.startswith("https://"),
        path="/",
    )


def runtime(request: Request) -> Runtime:
    """In the online demo this changes when somebody starts over."""
    online: Online | None = request.app.state.online
    rt: Runtime = online.rt if online else request.app.state.rt
    return rt


Rt = Annotated[Runtime, Depends(runtime)]


def current_person(request: Request, rt: Rt) -> Person:
    employee_id = read(rt.settings.session_secret, request.cookies.get(COOKIE, ""))
    person = Directory(rt.pool).get(employee_id) if employee_id else None
    if person is None:
        raise HTTPException(401, "Please sign in.")
    return person


Me = Annotated[Person, Depends(current_person)]


def current_technician(person: Me) -> Person:
    if not person.is_staff:
        raise HTTPException(403, "This page is for the IT team.")
    return person


Technician = Annotated[Person, Depends(current_technician)]
