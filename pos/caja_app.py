"""Interfaz de caja en PySide6: escaneo, total y cobro en efectivo."""
from __future__ import annotations

import os
import sqlite3
import sys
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
from pos.localdb import find_by_barcode, open_db, record_sale
from pos.sync import SyncAuthError, sync_once


def _pesos(cents: int) -> str:
    return f"${cents / 100:,.2f}"


class CajaWindow(QMainWindow):
    def __init__(self, conn: sqlite3.Connection, caja_id: str) -> None:
        super().__init__()
        self._conn = conn
        self._caja_id = caja_id
        self._lines: list[SaleLine] = []
        self.setWindowTitle(f"Caja {caja_id}")

        self.barcode_input = QLineEdit()
        self.barcode_input.setPlaceholderText("Escanea o escribe el código de barras y presiona Enter")
        self.lines_table = QTableWidget(0, 4)
        self.lines_table.setHorizontalHeaderLabels(["Producto", "Cant.", "Precio", "Subtotal"])
        self.total_label = QLabel("Total: $0.00")
        self.total_label.setStyleSheet("font-size: 24px; font-weight: bold;")
        self.cobrar_button = QPushButton("Cobrar (efectivo)")

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.barcode_input)
        layout.addWidget(self.lines_table)
        footer = QHBoxLayout()
        footer.addWidget(self.total_label)
        footer.addWidget(self.cobrar_button)
        layout.addLayout(footer)
        self.setCentralWidget(central)

        self.barcode_input.returnPressed.connect(self._on_scan)
        self.cobrar_button.clicked.connect(self._on_cobrar)

    def _on_scan(self) -> None:
        codigo = self.barcode_input.text().strip()
        self.barcode_input.clear()
        product = find_by_barcode(self._conn, codigo)
        if product is None:
            self.statusBar().showMessage(f"Código no encontrado: {codigo}")
            return
        for index, line in enumerate(self._lines):
            if line.product.id == product.id:
                self._lines[index] = SaleLine(product, line.qty + 1)
                break
        else:
            self._lines.append(SaleLine(product, 1))
        self.statusBar().clearMessage()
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
        return event

    def _on_cobrar(self) -> None:
        total = self._total_cents()
        if total == 0:
            self.statusBar().showMessage("No hay productos en la venta")
            return
        monto, ok = QInputDialog.getInt(
            self, "Cobrar", f"Total {_pesos(total)}. Monto recibido (centavos):", total, 0, 10_000_000
        )
        if not ok:
            return
        try:
            event = self.cobrar(monto)
        except Exception as exc:  # InvalidSaleError u otro error de validación
            self.statusBar().showMessage(f"No se pudo cobrar: {exc}")
            return
        cambio = max(0, monto - total)
        self.statusBar().showMessage(f"Venta {event['seq']} registrada. Cambio: {_pesos(cambio)}")


def main() -> int:
    app = QApplication(sys.argv)
    db_path = Path.home() / "POSAbarrotes" / "caja.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = open_db(str(db_path))
    caja_id = os.environ.get("CAJA_ID", "caja-1")
    window = CajaWindow(conn, caja_id=caja_id)
    window.resize(900, 600)
    window.show()

    api_url = os.environ.get("CAJA_API_URL")
    token = os.environ.get("CAJA_TOKEN")
    if api_url and token:
        client = httpx.Client(base_url=api_url, timeout=10)
        timer = QTimer(window)
        timer.timeout.connect(lambda: _sync_quietly(conn, client, token, window))
        timer.start(10_000)
        window._sync_timer = timer  # mantener viva la referencia
    return app.exec()


def _sync_quietly(conn, client, token, window: CajaWindow) -> None:
    try:
        sync_once(conn, client, token)
    except SyncAuthError:
        window.statusBar().showMessage("Token de caja rechazado por la nube")
    except httpx.HTTPError:
        pass  # sin conexión: los eventos se quedan en la cola


if __name__ == "__main__":
    raise SystemExit(main())
