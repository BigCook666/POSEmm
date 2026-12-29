import pytest

from pos.domain import InvalidSaleError, Payment, Product, Sale, SaleLine

PAN = Product("p1", "PAN1", "7500000001", "Pan", 1200)
LECHE = Product("p2", "LCH1", "7500000002", "Leche", 2500)


def test_total_suma_subtotales():
    sale = Sale(lines=[SaleLine(PAN, 2), SaleLine(LECHE, 1)], payments=[])
    assert sale.total_cents() == 2 * 1200 + 2500


def test_cambio_solo_de_efectivo():
    sale = Sale(lines=[SaleLine(LECHE, 1)], payments=[Payment("efectivo", 5000)])
    assert sale.change_cents() == 5000 - 2500


def test_pago_mixto_sin_cambio_si_tarjeta_cubre_resto():
    sale = Sale(
        lines=[SaleLine(LECHE, 1)],
        payments=[Payment("efectivo", 1000), Payment("tarjeta", 1500)],
    )
    sale.validate()
    assert sale.change_cents() == 0


def test_pago_insuficiente_se_rechaza():
    sale = Sale(lines=[SaleLine(LECHE, 1)], payments=[Payment("efectivo", 2000)])
    with pytest.raises(InvalidSaleError):
        sale.validate()


def test_venta_sin_lineas_se_rechaza():
    with pytest.raises(InvalidSaleError):
        Sale(lines=[], payments=[Payment("efectivo", 100)]).validate()


def test_cantidad_cero_se_rechaza():
    with pytest.raises(InvalidSaleError):
        SaleLine(PAN, 0)


def test_metodo_desconocido_se_rechaza():
    with pytest.raises(InvalidSaleError):
        Payment("bitcoin", 100)


def test_pagos_aplicados_descuentan_el_cambio_del_efectivo():
    sale = Sale(lines=[SaleLine(LECHE, 1)], payments=[Payment("efectivo", 5000)])
    assert sale.applied_payments() == [Payment("efectivo", 2500)]
    assert sale.applied_payments() and sum(p.amount_cents for p in sale.applied_payments()) == sale.total_cents()


def test_pagos_aplicados_sin_cambio_quedan_igual():
    sale = Sale(lines=[SaleLine(LECHE, 1)], payments=[Payment("efectivo", 1000), Payment("tarjeta", 1500)])
    assert sale.applied_payments() == sale.payments
