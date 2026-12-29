"""Lanza el ecosistema completo en este equipo para probarlo: API, panel y caja.

Uso:
    python -m pos.ecosistema            # usa ~/POSAbarrotes-prueba y el puerto 8000
    python -m pos.ecosistema --puerto 8010
"""
from __future__ import annotations

import argparse
import hashlib
import secrets
import sys
import threading
import time
import webbrowser
from pathlib import Path

import httpx
import uvicorn
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer

from api.config import Settings
from api.main import create_app
from pos.alta import alta_producto
from pos.caja_app import CajaWindow
from pos.localdb import open_db, pending_events
from pos.sync import sync_once

PANEL_USER = "dueno"
PRODUCTOS_DEMO = [
    ("PAN1", "7500000001", "Pan blanco", 1200, 30),
    ("LCH1", "7500000002", "Leche 1 L", 2500, 20),
    ("REF1", "7500000003", "Refresco 600 ml", 1800, 24),
]


def _sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


def preparar(data_dir: Path) -> dict[str, str]:
    """Genera (una vez) las credenciales de prueba y las guarda en prueba.env."""
    data_dir.mkdir(parents=True, exist_ok=True)
    archivo = data_dir / "prueba.env"
    if archivo.exists():
        valores = dict(linea.split("=", 1) for linea in archivo.read_text().splitlines() if "=" in linea)
        if {"CAJA_TOKEN", "PANEL_PASSWORD"} <= valores.keys():
            return valores
    valores = {
        "CAJA_TOKEN": secrets.token_urlsafe(24),
        "PANEL_PASSWORD": secrets.token_urlsafe(12),
    }
    archivo.write_text("".join(f"{k}={v}\n" for k, v in valores.items()))
    return valores


def settings_para(data_dir: Path, valores: dict[str, str]) -> Settings:
    return Settings(
        database_url=f"sqlite:///{data_dir / 'nube.db'}",
        caja_token_sha256=_sha256(valores["CAJA_TOKEN"]),
        panel_user=PANEL_USER,
        panel_password_sha256=_sha256(valores["PANEL_PASSWORD"]),
    )


def sembrar_demo(conn, caja_id: str) -> int:
    """Da de alta productos de muestra sólo si la caja está vacía."""
    if pending_events(conn) or find_any_product(conn):
        return 0
    for sku, barcode, nombre, precio, entrada in PRODUCTOS_DEMO:
        alta_producto(conn, sku, barcode, nombre, precio, entrada, caja_id=caja_id)
    return len(PRODUCTOS_DEMO)


def find_any_product(conn) -> bool:
    return conn.execute("SELECT 1 FROM products LIMIT 1").fetchone() is not None


def iniciar_api(settings: Settings, host: str, puerto: int) -> uvicorn.Server:
    """Arranca la API en un hilo; devuelve el servidor cuando ya responde."""
    servidor = uvicorn.Server(
        uvicorn.Config(create_app(settings), host=host, port=puerto, log_level="warning")
    )
    threading.Thread(target=servidor.run, daemon=True).start()
    limite = time.monotonic() + 15
    while not servidor.started:
        if time.monotonic() > limite:
            raise RuntimeError("La API no arrancó en 15 segundos")
        time.sleep(0.05)
    return servidor


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ecosistema POS para pruebas locales")
    parser.add_argument("--dir", default=str(Path.home() / "POSAbarrotes-prueba"))
    parser.add_argument("--puerto", type=int, default=8000)
    parser.add_argument("--sin-navegador", action="store_true")
    args = parser.parse_args(argv)

    data_dir = Path(args.dir)
    valores = preparar(data_dir)
    host = "127.0.0.1"
    base = f"http://{host}:{args.puerto}"

    servidor = iniciar_api(settings_para(data_dir, valores), host, args.puerto)

    conn = open_db(str(data_dir / "caja.db"))
    caja_id = "caja-prueba"
    sembrar_demo(conn, caja_id)

    app = QApplication.instance() or QApplication(sys.argv)
    cliente = httpx.Client(base_url=base, timeout=10)
    window = CajaWindow(
        conn,
        caja_id=caja_id,
        sincronizar=lambda: sync_once(conn, cliente, valores["CAJA_TOKEN"]),
    )
    window.setWindowTitle("Caja de prueba · POS Abarrotes")
    window.resize(900, 600)
    window.show()
    timer = QTimer(window)
    timer.timeout.connect(window.sincronizar_ahora)
    timer.start(5_000)
    window._sync_timer = timer

    print("Ecosistema listo")
    print(f"  Panel:      {base}/panel")
    print(f"  Usuario:    {PANEL_USER}")
    print(f"  Contraseña: {valores['PANEL_PASSWORD']}")
    print(f"  Datos en:   {data_dir}")
    print("  Códigos de prueba: 7500000001 (pan), 7500000002 (leche), 7500000003 (refresco)")
    if not args.sin_navegador:
        webbrowser.open(f"{base}/panel")

    try:
        return app.exec()
    finally:
        servidor.should_exit = True


if __name__ == "__main__":
    raise SystemExit(main())
