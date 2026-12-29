import json

import httpx
import pytest

from pos.domain import Payment, Product, Sale, SaleLine
from pos.localdb import open_db, pending_events, record_sale, save_product
from pos.sync import SyncAuthError, sync_once

PAN = Product("p1", "PAN1", "7500000001", "Pan", 1200)


@pytest.fixture
def conn(tmp_path):
    c = open_db(str(tmp_path / "caja.db"))
    save_product(c, PAN)
    for _ in range(3):
        record_sale(c, Sale([SaleLine(PAN, 1)], [Payment("efectivo", 2000)]), caja_id="c1")
    return c


def cliente(handler):
    return httpx.Client(base_url="http://nube", transport=httpx.MockTransport(handler))


def seq_de(request):
    return json.loads(request.content)["seq"]


def test_envia_en_orden_y_marca_enviados(conn):
    seqs = []

    def handler(request):
        seqs.append(seq_de(request))
        return httpx.Response(201)

    assert sync_once(conn, cliente(handler), "tok") == 3
    assert seqs == [1, 2, 3]
    assert pending_events(conn) == []


def test_envia_token_de_caja_en_cabecera(conn):
    cabeceras = []

    def handler(request):
        cabeceras.append(request.headers["authorization"])
        return httpx.Response(201)

    sync_once(conn, cliente(handler), "tok")
    assert set(cabeceras) == {"Bearer tok"}


def test_error_de_red_deja_pendientes(conn):
    def sin_red(request):
        raise httpx.ConnectError("sin red")

    assert sync_once(conn, cliente(sin_red), "tok") == 0
    assert len(pending_events(conn)) == 3


def test_respuesta_perdida_no_duplica_al_reintentar(conn):
    # Primer intento: la nube aplica el seq 1, el seq 2 se cae en la red.
    primer_intento = {"llamadas": 0}

    def cae_en_el_segundo(request):
        primer_intento["llamadas"] += 1
        if primer_intento["llamadas"] == 2:
            raise httpx.ConnectError("se cayó la red")
        return httpx.Response(201)

    assert sync_once(conn, cliente(cae_en_el_segundo), "tok") == 1
    assert [e["seq"] for e in pending_events(conn)] == [2, 3]

    # Reintento: la nube ya tenía el seq 2 (respuesta perdida), responde 409.
    def reintento(request):
        return httpx.Response(409 if seq_de(request) == 2 else 201)

    assert sync_once(conn, cliente(reintento), "tok") == 2
    assert pending_events(conn) == []


def test_401_lanza_error_y_no_marca(conn):
    with pytest.raises(SyncAuthError):
        sync_once(conn, cliente(lambda r: httpx.Response(401)), "malo")
    assert len(pending_events(conn)) == 3
