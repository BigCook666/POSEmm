"""Interfaz de caja en PySide6: escaneo, total, cobro en efectivo y estado de sincronización."""
from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import httpx
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pos.domain import Payment, Sale, SaleLine
from pos.localdb import find_by_barcode, open_db, pending_events, record_sale
from pos.sync import SyncAuthError, sync_once


def _pesos(cents: int) -> str:
    return f"${cents / 100:,.2f}"


class CajaWindow(QMainWindow):
    def __init__(
        self,
        conn: sqlite3.Connection,
        caja_id: str,
        sincronizar: Callable[[], int] | None = None,
    ) -> None:
        super().__init__()
        self._conn = conn
        self._caja_id = caja_id
        self._sincronizar = sincronizar
        self._lines: list[SaleLine] = []
        self._ultima_sync: str | None = None
        self.setWindowTitle(f"Caja {caja_id}")

        self.barcode_input = QLineEdit()
        self.barcode_input.setPlaceholderText("Escanea o escribe el código de barras y presiona Enter")
        self.lines_table = QTableWidget(0, 4)
        self.lines_table.setHorizontalHeaderLabels(["Producto", "Cant.", "Precio", "Subtotal"])
        self.total_label = QLabel("Total: $0.00")
        self.total_label.setStyleSheet("font-size: 24px; font-weight: bold;")
        self.cobrar_button = QPushButton("Cobrar (efectivo)")
        self.sync_button = QPushButton("Sincronizar ahora")
        self.estado_label = QLabel()

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.barcode_input)
        layout.addWidget(self.lines_table)
        footer = QHBoxLayout()
        footer.addWidget(self.total_label)
        footer.addWidget(self.cobrar_button)
        layout.addLayout(footer)
        self.setCentralWidget(central)
        self.statusBar().addPermanentWidget(self.estado_label)
        self.statusBar().addPermanentWidget(self.sync_button)

        self.barcode_input.returnPressed.connect(self._on_scan)
        self.cobrar_button.clicked.connect(self._on_cobrar)
        self.sync_button.clicked.connect(self.sincronizar_ahora)
        self._actualizar_estado()

    # --- venta -----------------------------------------------------------

    def _on_scan(self) -> None:
        codigo = self.barcode_input.text().strip()
        self.barcode_input.clear()
        product = find_by_barcode(self._conn, codigo)
        if product is None:
            self.statusBar().showMessage(f"Código no encontrado: {codigo}", 5000)
            return
        for index, line in enumerate(self._lines):
            if line.product.id == product.id:
                self._lines[index] = SaleLine(product, line.qty + 1)
                break
        else:
            self._lines.append(SaleLine(product, 1))
        self._refresh()

    def _refresh(self) -> None:
        self.lines_table.setRowCount(len(self._lines))
        for row, line in enumerate(self._lines):
            values = [
                line.product.name,
                str(line.qty),
                _pesos(line.product.price_cents),
                _pesos(line.subtotal_cents),
            ]
            for col, text in enumerate(values):
                self.lines_table.setItem(row, col, QTableWidgetItem(text))
        self.total_label.setText(f"Total: {_pesos(self._total_cents())}")

    def _total_cents(self) -> int:
        return sum(line.subtotal_cents for line in self._lines)

    def cobrar(self, amount_tendered_cents: int) -> dict:
        """Registra la venta con pago en efectivo y limpia la pantalla."""
        sale = Sale(lines=list(self._lines), payments=[Payment("efectivo", amount_tendered_cents)])
        event = record_sale(self._conn, sale, caja_id=self._caja_id)
        self._lines = []
        self._refresh()
        self._actualizar_estado()
        return event

    def _on_cobrar(self) -> None:
        total = self._total_cents()
        if total == 0:
            self.statusBar().showMessage("No hay productos en la venta", 5000)
            return
        monto, ok = QInputDialog.getInt(
            self, "Cobrar", f"Total {_pesos(total)}. Monto recibido (centavos):", total, 0, 10_000_000
        )
        if not ok:
            return
        try:
            event = self.cobrar(monto)
        except Exception as exc:  # InvalidSaleError u otro error de validación
            self.statusBar().showMessage(f"No se pudo cobrar: {exc}", 8000)
            return
        cambio = max(0, monto - total)
        self.statusBar().showMessage(f"Venta {event['seq']} registrada. Cambio: {_pesos(cambio)}", 8000)

    # --- sincronización --------------------------------------------------

    def sincronizar_ahora(self) -> int:
        """Envía los pendientes a la nube. Sin conexión, deja la cola intacta."""
        if self._sincronizar is None:
            return 0
        try:
            enviados = self._sincronizar()
        except SyncAuthError:
            self.statusBar().showMessage("Token de caja rechazado por la nube", 8000)
            enviados = 0
        except httpx.HTTPError:
            self.statusBar().showMessage("Sin conexión: la venta queda en cola", 8000)
            enviados = 0
        else:
            self._ultima_sync = datetime.now().strftime("%H:%M:%S")
        self._actualizar_estado()
        return enviados

    def _actualizar_estado(self) -> None:
        pendientes = len(pending_events(self._conn))
        ultima = self._ultima_sync or "—"
        self.estado_label.setText(f"Pendientes: {pendientes} · Última sincronización: {ultima}")


def main() -> int:
    app = QApplication(sys.argv)
    db_path = Path.home() / "POSAbarrotes" / "caja.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = open_db(str(db_path))
    caja_id = os.environ.get("CAJA_ID", "caja-1")

    api_url = os.environ.get("CAJA_API_URL")
    token = os.environ.get("CAJA_TOKEN")
    sincronizar = None
    cliente = None
    if api_url and token:
        cliente = httpx.Client(base_url=api_url, timeout=10)
        sincronizar = lambda: sync_once(conn, cliente, token)  # noqa: E731

    window = CajaWindow(conn, caja_id=caja_id, sincronizar=sincronizar)
    window.resize(900, 600)
    window.show()
    if sincronizar is not None:
        timer = QTimer(window)
        timer.timeout.connect(window.sincronizar_ahora)
        timer.start(10_000)
        window._sync_timer = timer  # mantener viva la referencia
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
