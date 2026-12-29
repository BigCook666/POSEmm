"""Prueba de extremo a extremo contra una API real en ejecución.

Flujo: alta de productos -> venta en la ventana de caja (offscreen) ->
sincronización por HTTP -> consulta de resumen e inventario en la API.

Uso (con la API corriendo):
    set CAJA_API_URL=http://127.0.0.1:8000
    set CAJA_TOKEN=...          # el token en texto plano
    set PANEL_USER=...
    set PANEL_PASSWORD=...      # contraseña en texto plano, sólo para la prueba
    python scripts/prueba_local.py
"""
from __future__ import annotations

import base64
import os
import random
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pos.alta import alta_producto  # noqa: E402
from pos.caja_app import CajaWindow  # noqa: E402
from pos.localdb import open_db, pending_events  # noqa: E402
from pos.sync import sync_once  # noqa: E402


def escanear(window: CajaWindow, codigo: str, veces: int = 1) -> None:
    for _ in range(veces):
        window.barcode_input.setText(codigo)
        window.barcode_input.returnPressed.emit()


def main() -> int:
    api_url = os.environ["CAJA_API_URL"]
    token = os.environ["CAJA_TOKEN"]
    panel = (os.environ["PANEL_USER"], os.environ["PANEL_PASSWORD"])
    app = QApplication.instance() or QApplication(sys.argv)

    # SKUs y códigos únicos en cada corrida, para no chocar con datos previos de la nube.
    sufijo = uuid.uuid4().hex[:6].upper()
    sku_pan, sku_leche = f"PAN-{sufijo}", f"LCH-{sufijo}"
    cod_pan, cod_leche = str(random.randint(10**11, 10**12 - 1)), str(random.randint(10**11, 10**12 - 1))
    cred = base64.b64encode(f"{panel[0]}:{panel[1]}".encode()).decode()
    auth = {"Authorization": f"Basic {cred}"}

    with tempfile.TemporaryDirectory() as tmp:
        conn = open_db(str(Path(tmp) / "caja.db"))
        alta_producto(conn, sku_pan, cod_pan, "Pan blanco", 1200, entrada=20, caja_id="caja-prueba")
        alta_producto(conn, sku_leche, cod_leche, "Leche 1L", 2500, entrada=10, caja_id="caja-prueba")

        # Venta 1: 2 panes y 1 leche, cobrada con 5000 en efectivo.
        w = CajaWindow(conn, "caja-prueba")
        escanear(w, cod_pan, veces=2)
        escanear(w, cod_leche)
        assert w.total_label.text() == "Total: $49.00", w.total_label.text()
        w.cobrar(5000)

        # Venta 2: 1 leche, cobrada con 2500 en efectivo.
        escanear(w, cod_leche)
        w.cobrar(2500)

        pendientes = len(pending_events(conn))
        print(f"Eventos pendientes en la caja: {pendientes}")

        with httpx.Client(base_url=api_url, timeout=15) as cliente:
            antes = cliente.get("/v1/resumen/hoy", headers=auth).json()
            enviados = sync_once(conn, cliente, token)
            print(f"Eventos confirmados por la nube: {enviados}")
            if enviados != pendientes:
                print("FALLO: no se enviaron todos los eventos")
                return 1
            despues = cliente.get("/v1/resumen/hoy", headers=auth).json()
            inventario = {i["sku"]: i["on_hand"] for i in cliente.get("/v1/inventario", headers=auth).json()}
            panel_html = cliente.get("/panel", headers=auth)

    # Sólo cuenta lo que esta corrida agregó al resumen del día.
    resumen = {
        "ventas": despues["ventas"] - antes["ventas"],
        "total_cents": despues["total_cents"] - antes["total_cents"],
        "por_metodo": {
            "efectivo": despues["por_metodo"].get("efectivo", 0) - antes["por_metodo"].get("efectivo", 0)
        },
    }

    print("Resumen agregado por esta corrida:", resumen)
    print("Inventario de los productos de prueba:", {s: inventario.get(s) for s in (sku_pan, sku_leche)})
    checks = {
        "ventas == 2": resumen["ventas"] == 2,
        "total == 7400": resumen["total_cents"] == 2 * 1200 + 2500 + 2500,
        "efectivo == total (el cambio no cuenta)": resumen["por_metodo"].get("efectivo") == 2 * 1200 + 2500 + 2500,
        "pan en inventario == 18": inventario.get(sku_pan) == 18,
        "leche en inventario == 8": inventario.get(sku_leche) == 8,
        "panel responde 200": panel_html.status_code == 200,
    }
    for nombre, ok in checks.items():
        print(("OK   " if ok else "FALLO ") + nombre)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
