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
import sys
import tempfile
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

    with tempfile.TemporaryDirectory() as tmp:
        conn = open_db(str(Path(tmp) / "caja.db"))
        alta_producto(conn, "PAN1", "7500000001", "Pan blanco", 1200, entrada=20, caja_id="caja-prueba")
        alta_producto(conn, "LCH1", "7500000002", "Leche 1L", 2500, entrada=10, caja_id="caja-prueba")

        # Venta 1: 2 panes y 1 leche, cobrada con 5000 en efectivo.
        w = CajaWindow(conn, "caja-prueba")
        escanear(w, "7500000001", veces=2)
        escanear(w, "7500000002")
        assert w.total_label.text() == "Total: $49.00", w.total_label.text()
        w.cobrar(5000)

        # Venta 2: 1 leche, cobrada con 2500 en efectivo.
        escanear(w, "7500000002")
        w.cobrar(2500)

        pendientes = len(pending_events(conn))
        print(f"Eventos pendientes en la caja: {pendientes}")

        with httpx.Client(base_url=api_url, timeout=15) as cliente:
            enviados = sync_once(conn, cliente, token)
            print(f"Eventos confirmados por la nube: {enviados}")
            if enviados != pendientes:
                print("FALLO: no se enviaron todos los eventos")
                return 1
            cred = base64.b64encode(f"{panel[0]}:{panel[1]}".encode()).decode()
            auth = {"Authorization": f"Basic {cred}"}
            resumen = cliente.get("/v1/resumen/hoy", headers=auth).json()
            inventario = {i["sku"]: i["on_hand"] for i in cliente.get("/v1/inventario", headers=auth).json()}
            panel_html = cliente.get("/panel", headers=auth)

    print("Resumen del día:", resumen)
    print("Inventario:", inventario)
    checks = {
        "ventas == 2": resumen["ventas"] == 2,
        "total == 7400": resumen["total_cents"] == 2 * 1200 + 2500 + 2500,
        "efectivo == 7500": resumen["por_metodo"].get("efectivo") == 5000 + 2500,
        "pan en inventario == 18": inventario.get("PAN1") == 18,
        "leche en inventario == 8": inventario.get("LCH1") == 8,
        "panel responde 200": panel_html.status_code == 200,
    }
    for nombre, ok in checks.items():
        print(("OK   " if ok else "FALLO ") + nombre)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
