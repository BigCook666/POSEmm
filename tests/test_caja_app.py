import pytest
from PySide6.QtCore import Qt

from pos.caja_app import CajaWindow
from pos.domain import Product
from pos.localdb import open_db, pending_events, record_stock_entry, save_product

PAN = Product("p1", "PAN1", "7500000001", "Pan", 1200)
LECHE = Product("p2", "LCH1", "7500000002", "Leche", 2500)


@pytest.fixture
def conn(tmp_path):
    c = open_db(str(tmp_path / "caja.db"))
    save_product(c, PAN)
    save_product(c, LECHE)
    record_stock_entry(c, PAN, 20, caja_id="c1")
    return c


def escanear(qtbot, window, codigo):
    window.barcode_input.setText(codigo)
    qtbot.keyClick(window.barcode_input, Qt.Key_Return)


def test_escanear_agrega_linea_y_actualiza_total(qtbot, conn):
    w = CajaWindow(conn, "c1")
    qtbot.addWidget(w)
    escanear(qtbot, w, PAN.barcode)
    assert w.lines_table.rowCount() == 1
    assert w.total_label.text() == "Total: $12.00"


def test_escanear_dos_veces_el_mismo_producto_suma_cantidad(qtbot, conn):
    w = CajaWindow(conn, "c1")
    qtbot.addWidget(w)
    escanear(qtbot, w, PAN.barcode)
    escanear(qtbot, w, PAN.barcode)
    assert w.lines_table.rowCount() == 1
    assert w.total_label.text() == "Total: $24.00"


def test_codigo_desconocido_no_agrega_linea_y_avisa(qtbot, conn):
    w = CajaWindow(conn, "c1")
    qtbot.addWidget(w)
    escanear(qtbot, w, "000")
    assert w.lines_table.rowCount() == 0
    assert "000" in w.statusBar().currentMessage()


def test_cobrar_registra_venta_en_outbox_y_limpia_la_pantalla(qtbot, conn):
    w = CajaWindow(conn, "c1")
    qtbot.addWidget(w)
    escanear(qtbot, w, PAN.barcode)
    ev = w.cobrar(2000)
    assert ev["event_id"] in [e["event_id"] for e in pending_events(conn)]
    assert ev["payments"] == [{"method": "efectivo", "amount_cents": 1200}]
    assert ev["change_cents"] == 800
    assert w.lines_table.rowCount() == 0
    assert w.total_label.text() == "Total: $0.00"


def test_cobrar_con_pago_insuficiente_no_registra_nada(qtbot, conn):
    from pos.domain import InvalidSaleError

    w = CajaWindow(conn, "c1")
    qtbot.addWidget(w)
    escanear(qtbot, w, LECHE.barcode)
    with pytest.raises(InvalidSaleError):
        w.cobrar(1000)
    assert [e["type"] for e in pending_events(conn)] == ["stock_entry"]
    assert w.lines_table.rowCount() == 1


def test_estado_cuenta_pendientes_y_se_actualiza_al_cobrar(qtbot, conn):
    w = CajaWindow(conn, "c1")
    qtbot.addWidget(w)
    assert "Pendientes: 1" in w.estado_label.text()
    escanear(qtbot, w, PAN.barcode)
    w.cobrar(1200)
    assert "Pendientes: 2" in w.estado_label.text()


def test_sincronizar_ahora_envia_pendientes_y_actualiza_estado(qtbot, conn):
    import httpx

    from pos.sync import sync_once

    cliente = httpx.Client(
        base_url="http://nube",
        transport=httpx.MockTransport(lambda r: httpx.Response(201)),
    )
    w = CajaWindow(conn, "c1", sincronizar=lambda: sync_once(conn, cliente, "tok"))
    qtbot.addWidget(w)
    w.sync_button.click()
    assert "Pendientes: 0" in w.estado_label.text()
    assert "Última sincronización: —" not in w.estado_label.text()


def test_sin_conexion_deja_la_cola_y_avisa(qtbot, conn):
    import httpx

    def sin_red():
        raise httpx.ConnectError("sin red")

    w = CajaWindow(conn, "c1", sincronizar=sin_red)
    qtbot.addWidget(w)
    w.sync_button.click()
    assert "Pendientes: 1" in w.estado_label.text()
    assert "Sin conexión" in w.statusBar().currentMessage()
