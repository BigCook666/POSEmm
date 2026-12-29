import hashlib
import json

from fastapi.testclient import TestClient

from api.config import Settings
from api.main import create_app
from pos.domain import Payment, Product, Sale, SaleLine
from pos.localdb import open_db, pending_events, record_sale, record_stock_entry, save_product
from pos.sync import sync_once
from tests.test_api import PANEL, TOKEN_CAJA, basic, sha

PAN = Product("p1", "PAN1", "7500000001", "Pan", 1200)
LECHE = Product("p2", "LCH1", "7500000002", "Leche", 2500)


def test_ventas_sin_conexion_llegan_a_la_nube_y_al_panel(tmp_path):
    # La caja registra todo sin red.
    conn = open_db(str(tmp_path / "caja.db"))
    save_product(conn, PAN)
    save_product(conn, LECHE)
    record_stock_entry(conn, PAN, 10, caja_id="caja-1")
    record_sale(conn, Sale([SaleLine(PAN, 2)], [Payment("efectivo", 3000)]), caja_id="caja-1")
    record_sale(
        conn,
        Sale([SaleLine(LECHE, 1)], [Payment("efectivo", 1000), Payment("tarjeta", 1500)]),
        caja_id="caja-1",
    )
    assert len(pending_events(conn)) == 3

    # Se restablece la conexión: la caja sincroniza contra la API.
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'nube.db'}",
        caja_token_sha256=sha(TOKEN_CAJA),
        panel_user=PANEL[0],
        panel_password_sha256=sha(PANEL[1]),
    )
    api = TestClient(create_app(settings), base_url="http://testserver")
    assert sync_once(conn, api, TOKEN_CAJA) == 3
    assert pending_events(conn) == []

    # El dueño consulta desde otro equipo.
    resumen = api.get("/v1/resumen/hoy", headers=basic(*PANEL)).json()
    assert resumen["ventas"] == 2
    assert resumen["total_cents"] == 2 * 1200 + 2500
    # 2400 aplicados de la primera venta (el cambio de 600 no cuenta) + 1000 de la segunda.
    assert resumen["por_metodo"]["efectivo"] == 2400 + 1000
    assert resumen["por_metodo"]["tarjeta"] == 1500

    inventario = {i["sku"]: i["on_hand"] for i in api.get("/v1/inventario", headers=basic(*PANEL)).json()}
    assert inventario == {"PAN1": 8, "LCH1": -1}

    panel = api.get("/panel", headers=basic(*PANEL))
    assert panel.status_code == 200
    assert "Pan" in panel.text
