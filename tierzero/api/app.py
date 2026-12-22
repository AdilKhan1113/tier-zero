"""The web application: the API, and the built user interface next to it."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from tierzero.api import console, portal
from tierzero.api.auth import runtime
from tierzero.config import get_settings
from tierzero.learning.drafts import DraftError
from tierzero.online import Online
from tierzero.runtime import Runtime
from tierzero.safety.actions import ActionError
from tierzero.tickets.service import TicketError

# The page loads nothing from other sites, so an injected script or image has nowhere to send data.
CSP = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)

NO_CHANGE = ("/api/login", "/api/logout", "/api/demo/start-over")


def create_app(rt: Runtime | None = None, online: Online | None = None) -> FastAPI:
    """Tests pass their own runtime. Otherwise one is opened at start and closed at the end."""
    settings = online.settings if online else rt.settings if rt else get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.online = online
        if online:
            online.start()
            yield
            online.close()
            return
        app.state.rt = rt or Runtime.open(settings)
        yield
        if rt is None:
            app.state.rt.close()

    app = FastAPI(title="Tier Zero", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.include_router(portal.router)
    app.include_router(console.router)

    @app.exception_handler(TicketError)
    @app.exception_handler(ActionError)
    @app.exception_handler(DraftError)
    def refused(_: Request, e: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=409)

    @app.middleware("http")
    async def headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        changed = request.method == "POST" and request.url.path not in NO_CHANGE
        if online and changed and response.status_code < 400:
            online.touch()
        if request.url.path != "/api/docs":
            response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.get("/api/health")
    def health(request: Request) -> dict[str, str]:
        with runtime(request).pool.connection() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}

    dist = settings.web_dist
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def page(path: str) -> FileResponse:
            """Every other address belongs to the single-page app."""
            if path.startswith("api/"):
                raise HTTPException(404, "There is no such address.")
            file = (dist / path).resolve()
            inside = path and file.is_relative_to(dist.resolve()) and file.is_file()
            return FileResponse(file if inside else dist / "index.html")

    return app
