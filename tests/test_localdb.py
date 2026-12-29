import pytest

from pos.domain import InvalidSaleError, Payment, Product, Sale, SaleLine
from pos.localdb import (
    find_by_barcode,
    mark_sent,
    open_db,
    pending_events,
    record_sale,
    record_stock_entry,
    save_product,
    stock_on_hand,
)

PAN = Product("p1", "PAN1", "7500000001", "Pan", 1200)
LECHE = Product("p2", "LCH1", "7500000002", "Leche", 2500)


@pytest.fixture
def conn(tmp_path):
    c = open_db(str(tmp_path / "caja.db"))
    save_product(c, PAN)
    save_product(c, LECHE)
    record_stock_entry(c, PAN, 10, caja_id="c1")
    return c


def venta_pan(qty=1):
    return Sale([SaleLine(PAN, qty)], [Payment("efectivo", 5000)])


def test_record_sale_descuenta_inventario(conn):
    record_sale(conn, venta_pan(3), caja_id="c1")
    assert stock_on_hand(conn, PAN.id) == 7


def test_record_sale_crea_eventos_con_secuencia(conn):
    ev1 = record_sale(conn, venta_pan(), caja_id="c1")
    ev2 = record_sale(conn, venta_pan(), caja_id="c1")
    assert [e["seq"] for e in pending_events(conn)] == [1, 2, 3]
    assert ev1["event_id"] != ev2["event_id"]


def test_evento_tiene_la_forma_documentada(conn):
    ev = record_sale(conn, venta_pan(2), caja_id="c1")
    assert ev["type"] == "sale_registered"
    assert ev["caja_id"] == "c1"
    assert ev["total_cents"] == 2400
    assert ev["lines"][0]["sku"] == "PAN1"
    assert ev["lines"][0]["qty"] == 2
    # El efectivo registrado es lo que se aplica a la venta; el cambio va aparte.
    assert ev["payments"] == [{"method": "efectivo", "amount_cents": 2400}]
    assert ev["change_cents"] == 2600


def test_venta_invalida_no_deja_rastro(conn):
    with pytest.raises(InvalidSaleError):
        record_sale(conn, Sale([SaleLine(PAN, 1)], [Payment("efectivo", 100)]), caja_id="c1")
    assert [e["type"] for e in pending_events(conn)] == ["stock_entry"]
    assert stock_on_hand(conn, PAN.id) == 10


def test_mark_sent_saca_eventos_de_la_cola(conn):
    ev = record_sale(conn, venta_pan(), caja_id="c1")
    mark_sent(conn, [ev["event_id"]])
    assert ev["event_id"] not in [e["event_id"] for e in pending_events(conn)]


def test_find_by_barcode(conn):
    assert find_by_barcode(conn, PAN.barcode) == PAN
    assert find_by_barcode(conn, "000") is None
