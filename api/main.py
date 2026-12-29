"""API FastAPI: recibe eventos de caja y expone el panel de consulta."""

import base64
import binascii
import hashlib
import hmac
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from api.config import Settings
from api.store import ZONA_TIENDA, apply_event, make_engine, resumen_del_dia, stock_levels

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


class EventIn(BaseModel):
    event_id: str
    type: str
    caja_id: str
    seq: int
    created_at: str
    lines: list[dict] = []
    payments: list[dict] = []
    total_cents: int = 0
    sku: str | None = None
    name: str | None = None
    product_id: str | None = None
    qty: int | None = None


def _sha256_ok(candidate: str, expected_hex: str) -> bool:
    digest = hashlib.sha256(candidate.encode()).hexdigest()
    return hmac.compare_digest(digest, expected_hex)


def create_app(settings: Settings) -> FastAPI:
    engine = make_engine(settings.database_url)
    Session_ = sessionmaker(bind=engine, expire_on_commit=False)
    app = FastAPI(title="POS Abarrotes API")

    def get_session():
        with Session_() as session:
            yield session

    SessionDep = Annotated[Session, Depends(get_session)]

    def caja_auth(authorization: Annotated[str | None, Header()] = None) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED)
        if not _sha256_ok(authorization[len("Bearer "):], settings.caja_token_sha256):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED)

    def panel_auth(authorization: Annotated[str | None, Header()] = None) -> None:
        unauthorized = HTTPException(
            status.HTTP_401_UNAUTHORIZED, headers={"WWW-Authenticate": "Basic"}
        )
        if not authorization or not authorization.startswith("Basic "):
            raise unauthorized
        try:
            user, _, password = base64.b64decode(authorization[6:]).decode().partition(":")
        except (binascii.Error, UnicodeDecodeError):
            raise unauthorized
        user_ok = hmac.compare_digest(user, settings.panel_user)
        pass_ok = _sha256_ok(password, settings.panel_password_sha256)
        if not (user_ok and pass_ok):
            raise unauthorized

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/v1/events", status_code=201, dependencies=[Depends(caja_auth)])
    def recibir_evento(event: EventIn, session: SessionDep):
        payload = event.model_dump(exclude_none=True)
        if not apply_event(session, payload):
            return JSONResponse({"detail": "ya aplicado"}, status_code=409)
        return {"event_id": event.event_id}

    @app.get("/v1/resumen/hoy", dependencies=[Depends(panel_auth)])
    def resumen_hoy(session: SessionDep):
        return resumen_del_dia(session, datetime.now(ZONA_TIENDA).date())

    @app.get("/v1/inventario", dependencies=[Depends(panel_auth)])
    def inventario(session: SessionDep):
        return stock_levels(session)

    @app.get("/panel", response_class=HTMLResponse, dependencies=[Depends(panel_auth)])
    def panel(request: Request, session: SessionDep):
        hoy = resumen_del_dia(session, datetime.now(ZONA_TIENDA).date())
        return TEMPLATES.TemplateResponse(
            request, "panel.html",
            {"resumen": hoy, "inventario": stock_levels(session), "hoy": datetime.now(ZONA_TIENDA).date().isoformat()},
        )

    return app


def build_app() -> FastAPI:
    """Punto de entrada para uvicorn con --factory; lee la configuración del entorno."""
    return create_app(Settings())
