from datetime import date

import pytest
from sqlalchemy.orm import Session

from api.store import apply_event, make_engine, normalizar_url, resumen_del_dia, stock_levels


@pytest.fixture
def session(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'nube.db'}")
    with Session(engine) as s:
        yield s


def evento_entrada(seq=1):
    return {
        "event_id": f"entrada-{seq}", "type": "stock_entry", "caja_id": "c1", "seq": seq,
        "created_at": "2026-12-28T18:00:00+00:00", "product_id": "p1", "sku": "PAN1",
        "name": "Pan", "qty": 10,
    }


def evento_venta(event_id="venta-1", lines=None, payments=None, created="2026-12-28T19:00:00+00:00"):
    lineas = lines or [{"product_id": "p1", "sku": "PAN1", "name": "Pan", "qty": 1, "unit_price_cents": 1200}]
    return {
        "event_id": event_id, "type": "sale_registered", "caja_id": "c1", "seq": 2,
        "created_at": created,
        "lines": lineas,
        "payments": payments or [{"method": "efectivo", "amount_cents": 2000}],
        "total_cents": sum(l["qty"] * l["unit_price_cents"] for l in lineas),
    }


def test_apply_event_es_idempotente(session):
    assert apply_event(session, evento_venta()) is True
    assert apply_event(session, evento_venta()) is False


def test_duplicado_no_descuenta_inventario_dos_veces(session):
    apply_event(session, evento_entrada())
    apply_event(session, evento_venta())
    apply_event(session, evento_venta())
    assert stock_levels(session) == [{"sku": "PAN1", "name": "Pan", "on_hand": 9}]


def test_entrada_y_venta_suman_inventario(session):
    apply_event(session, evento_entrada())
    apply_event(session, evento_venta())
    assert stock_levels(session)[0]["on_hand"] == 9


def test_resumen_suma_por_metodo_y_productos(session):
    lines = [
        {"product_id": "p1", "sku": "PAN1", "name": "Pan", "qty": 2, "unit_price_cents": 1200},
        {"product_id": "p2", "sku": "LCH1", "name": "Leche", "qty": 1, "unit_price_cents": 2500},
    ]
    apply_event(session, evento_venta(
        "venta-2", lines=lines,
        payments=[{"method": "efectivo", "amount_cents": 1900}, {"method": "tarjeta", "amount_cents": 3000}],
    ))
    apply_event(session, evento_venta("venta-3"))
    r = resumen_del_dia(session, date(2026, 12, 28))
    assert r["ventas"] == 2
    assert r["total_cents"] == 4900 + 1200
    assert r["por_metodo"] == {"efectivo": 1900 + 2000, "tarjeta": 3000}
    assert r["mas_vendidos"][0] == {"sku": "PAN1", "name": "Pan", "qty": 3}


def test_venta_de_noche_cuenta_en_el_dia_de_la_tienda(session):
    # 2026-12-29 03:00 UTC es 2026-12-28 21:00 en la Ciudad de México.
    apply_event(session, evento_venta("venta-noche", created="2026-12-29T03:00:00+00:00"))
    assert resumen_del_dia(session, date(2026, 12, 28))["ventas"] == 1
    assert resumen_del_dia(session, date(2026, 12, 29))["ventas"] == 0


def test_url_de_neon_usa_driver_psycopg():
    assert normalizar_url("postgresql://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require") == (
        "postgresql+psycopg://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require"
    )
    assert normalizar_url("sqlite:///x.db") == "sqlite:///x.db"
