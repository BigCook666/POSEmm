import base64
import hashlib
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from api.config import Settings
from api.main import create_app

TOKEN_CAJA = "token-de-prueba-caja"
PANEL = ("dueno", "clave-de-prueba")


def sha(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


def basic(user: str, password: str) -> dict:
    cred = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {cred}"}


@pytest.fixture
def client(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'nube.db'}",
        caja_token_sha256=sha(TOKEN_CAJA),
        panel_user=PANEL[0],
        panel_password_sha256=sha(PANEL[1]),
    )
    return TestClient(create_app(settings))


def evento_venta(event_id="venta-1"):
    hoy = datetime.now(timezone.utc).isoformat()
    return {
        "event_id": event_id, "type": "sale_registered", "caja_id": "c1", "seq": 1,
        "created_at": hoy,
        "lines": [{"product_id": "p1", "sku": "PAN1", "name": "Pan", "qty": 1, "unit_price_cents": 1200}],
        "payments": [{"method": "efectivo", "amount_cents": 2000}],
        "total_cents": 1200,
    }


def cabecera_caja(token=TOKEN_CAJA):
    return {"Authorization": f"Bearer {token}"}


def test_health(client):
    assert client.get("/health").json() == {"ok": True}


def test_evento_sin_token_responde_401_y_no_guarda(client):
    assert client.post("/v1/events", json=evento_venta()).status_code == 401
    assert client.get("/v1/inventario", headers=basic(*PANEL)).json() == []


def test_token_incorrecto_responde_401(client):
    r = client.post("/v1/events", json=evento_venta(), headers=cabecera_caja("otro"))
    assert r.status_code == 401


def test_token_correcto_crea_y_repetido_responde_409(client):
    assert client.post("/v1/events", json=evento_venta(), headers=cabecera_caja()).status_code == 201
    assert client.post("/v1/events", json=evento_venta(), headers=cabecera_caja()).status_code == 409


def test_evento_mal_formado_responde_422(client):
    r = client.post("/v1/events", json={"event_id": "x"}, headers=cabecera_caja())
    assert r.status_code == 422


def test_panel_y_consultas_requieren_autenticacion_basica(client):
    assert client.get("/panel").status_code == 401
    assert client.get("/v1/resumen/hoy").status_code == 401
    assert client.get("/v1/resumen/hoy", headers=basic("dueno", "mal")).status_code == 401


def test_resumen_refleja_venta_recibida(client):
    client.post("/v1/events", json=evento_venta(), headers=cabecera_caja())
    r = client.get("/v1/resumen/hoy", headers=basic(*PANEL)).json()
    assert r["ventas"] == 1
    assert r["total_cents"] == 1200
    assert r["por_metodo"] == {"efectivo": 2000}


def test_panel_html_muestra_datos(client):
    client.post("/v1/events", json=evento_venta(), headers=cabecera_caja())
    r = client.get("/panel", headers=basic(*PANEL))
    assert r.status_code == 200
    assert "Pan" in r.text
