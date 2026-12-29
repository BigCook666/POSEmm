import httpx

from pos.ecosistema import iniciar_api, preparar, settings_para, sembrar_demo
from pos.localdb import open_db


def test_preparar_genera_credenciales_una_sola_vez(tmp_path):
    primera = preparar(tmp_path)
    segunda = preparar(tmp_path)
    assert primera == segunda
    assert len(primera["CAJA_TOKEN"]) > 20
    assert (tmp_path / "prueba.env").exists()


def test_settings_usan_los_hashes_de_las_credenciales(tmp_path):
    import hashlib

    valores = preparar(tmp_path)
    s = settings_para(tmp_path, valores)
    assert s.caja_token_sha256 == hashlib.sha256(valores["CAJA_TOKEN"].encode()).hexdigest()
    assert s.panel_password_sha256 == hashlib.sha256(valores["PANEL_PASSWORD"].encode()).hexdigest()


def test_sembrar_demo_solo_si_la_caja_esta_vacia(tmp_path):
    conn = open_db(str(tmp_path / "caja.db"))
    assert sembrar_demo(conn, "caja-prueba") == 3
    assert sembrar_demo(conn, "caja-prueba") == 0


def test_iniciar_api_responde_salud_y_se_detiene(tmp_path):
    valores = preparar(tmp_path)
    servidor = iniciar_api(settings_para(tmp_path, valores), "127.0.0.1", 8799)
    try:
        assert httpx.get("http://127.0.0.1:8799/health").json() == {"ok": True}
    finally:
        servidor.should_exit = True
