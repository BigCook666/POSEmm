import pytest

from pos.alta import alta_producto
from pos.localdb import find_by_barcode, open_db, pending_events, stock_on_hand


@pytest.fixture
def conn(tmp_path):
    return open_db(str(tmp_path / "caja.db"))


def test_alta_crea_producto_con_existencias_y_lo_encola(conn):
    producto = alta_producto(conn, sku="PAN1", barcode="7500000001", name="Pan",
                             precio_cents=1200, entrada=20, caja_id="caja-1")
    assert find_by_barcode(conn, "7500000001") == producto
    assert stock_on_hand(conn, producto.id) == 20
    assert [e["type"] for e in pending_events(conn)] == ["stock_entry"]


def test_codigo_de_barras_repetido_se_rechaza(conn):
    alta_producto(conn, sku="PAN1", barcode="7500000001", name="Pan",
                  precio_cents=1200, entrada=0, caja_id="caja-1")
    with pytest.raises(ValueError):
        alta_producto(conn, sku="PAN2", barcode="7500000001", name="Pan 2",
                      precio_cents=1500, entrada=0, caja_id="caja-1")
