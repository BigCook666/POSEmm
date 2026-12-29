# POS Abarrotes MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar una versión preliminar ejecutable del POS: caja de venta con almacenamiento local y cola de sincronización, API en la nube con idempotencia, y panel de ventas e inventario consultable desde otro equipo.

**Architecture:** Caja PySide6 escribe cada venta en SQLite y en una cola (outbox) dentro de la misma transacción. Un cliente httpx envía los eventos en orden a una API FastAPI, que los aplica una sola vez en su base de datos mediante SQLAlchemy. El panel HTML lee esos datos con autenticación básica.

**Tech Stack:** Python 3.12, PySide6, sqlite3 (stdlib), httpx, FastAPI, SQLAlchemy 2, Jinja2, pytest, pytest-qt. PostgreSQL (Neon) en producción; SQLite en pruebas.

**Spec:** docs/superpowers/specs/2026-12-28-pos-abarrotes-design.md

## Global Constraints

- Montos en centavos enteros; nunca `float` para dinero.
- Toda venta se confirma primero en SQLite local; la red no interviene en el cobro.
- Cada evento tiene UUID y número de secuencia por caja; la nube aplica cada UUID una sola vez.
- La nube es espejo de sólo lectura para el panel.
- Tokens y contraseñas nunca se guardan en texto plano; sólo su hash SHA-256 en configuración.
- Memoria objetivo de la caja: 300 a 400 MB.
- Sin impresión física, báscula ni CFDI en esta versión (fuera de alcance del MVP).

## Review Focus

1. Venta hecha sin conexión, sincronizada después: los eventos llegan en orden y sin duplicados. Pinned by Task 3.
2. Reintento tras corte de red del mismo evento: la nube responde 409 y no vuelve a descontar inventario. Pinned by Task 4 y Task 5.
3. Pago en efectivo menor al total: la venta se rechaza y no se descuenta inventario. Pinned by Task 1 y Task 2.
4. Código de barras desconocido al escanear: la caja muestra aviso y no agrega línea. Pinned by Task 6.
5. Petición sin token o con token incorrecto: 401 y nada se guarda. Pinned by Task 5.

---

### Task 1: Dominio de venta

**Files:**
- Create: `pos/__init__.py`, `pos/domain.py`
- Test: `tests/test_domain.py`

**Interfaces:**
- Produces:
  - `class Product` (dataclass frozen): `id: str`, `sku: str`, `barcode: str`, `name: str`, `price_cents: int`
  - `class SaleLine` (dataclass frozen): `product: Product`, `qty: int`; property `subtotal_cents -> int`
  - `class Payment` (dataclass frozen): `method: str` (uno de `efectivo`, `tarjeta`, `transferencia`, `vales`, `credito`), `amount_cents: int`
  - `class Sale`: `lines: list[SaleLine]`, `payments: list[Payment]`; métodos `total_cents() -> int`, `paid_cents() -> int`, `change_cents() -> int`, `validate() -> None`
  - `class InvalidSaleError(Exception)`

- [ ] **Step 1: Escribir pruebas que fallen**

```python
def test_total_suma_subtotales():
    sale = Sale(lines=[SaleLine(PAN, 2), SaleLine(LECHE, 1)], payments=[])
    assert sale.total_cents() == 2 * 1200 + 2500

def test_cambio_solo_de_efectivo():
    sale = Sale(lines=[SaleLine(LECHE, 1)], payments=[Payment("efectivo", 5000)])
    assert sale.change_cents() == 5000 - 2500

def test_pago_mixto_sin_cambio_si_tarjeta_cubre_resto():
    sale = Sale(lines=[SaleLine(LECHE, 1)], payments=[Payment("efectivo", 1000), Payment("tarjeta", 1500)])
    sale.validate()
    assert sale.change_cents() == 0

def test_pago_insuficiente_se_rechaza():
    sale = Sale(lines=[SaleLine(LECHE, 1)], payments=[Payment("efectivo", 2000)])
    with pytest.raises(InvalidSaleError):
        sale.validate()

def test_cantidad_cero_se_rechaza():
    with pytest.raises(InvalidSaleError):
        SaleLine(PAN, 0)

def test_metodo_desconocido_se_rechaza():
    with pytest.raises(InvalidSaleError):
        Payment("bitcoin", 100)
```

`PAN` = Product("p1", "PAN1", "7500000001", "Pan", 1200); `LECHE` = Product("p2", "LCH1", "7500000002", "Leche", 2500).

- [ ] **Step 2: Ejecutar y confirmar fallo**

Run: `pytest tests/test_domain.py -v`
Expected: FAIL con `ModuleNotFoundError: pos.domain`

- [ ] **Step 3: Implementar `pos/domain.py`**

Usa `dataclasses` con `frozen=True`. `SaleLine.__post_init__` valida `qty > 0`. `Payment.__post_init__` valida el método contra el conjunto indicado y `amount_cents > 0`. `validate()` exige al menos una línea, y que `paid_cents() >= total_cents()`. `change_cents()` es `max(0, paid_efectivo - (total - paid_no_efectivo))` cuando el resto se cubre con efectivo, redondeado a centavos enteros.

- [ ] **Step 4: Ejecutar y confirmar que pasa**

Run: `pytest tests/test_domain.py -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add pos/ tests/test_domain.py
git commit -m "Agrega dominio de venta con montos en centavos y validación de pagos"
```

---

### Task 2: Almacén local SQLite con cola de sincronización

**Files:**
- Create: `pos/localdb.py`
- Test: `tests/test_localdb.py`

**Interfaces:**
- Consumes: `Product`, `Sale`, `InvalidSaleError` (Task 1)
- Produces:
  - `open_db(path: str) -> sqlite3.Connection`: crea tablas `products`, `sales`, `sale_lines`, `payments`, `stock_movements`, `outbox`, `meta` si no existen; activa WAL.
  - `save_product(conn, product: Product) -> None`
  - `find_by_barcode(conn, barcode: str) -> Product | None`
  - `stock_on_hand(conn, product_id: str) -> int`
  - `record_sale(conn, sale: Sale, caja_id: str) -> dict`: valida, escribe venta, líneas, pagos, movimientos de inventario (delta negativo) y un evento `sale_registered` en `outbox`, todo en una transacción. Devuelve el evento (dict). Asigna `seq` consecutivo por caja desde `meta`.
  - `pending_events(conn, limit: int = 100) -> list[dict]`: ordenados por `seq`, sólo `sent_at IS NULL`.
  - `mark_sent(conn, event_ids: list[str]) -> None`

- [ ] **Step 1: Escribir pruebas que fallen**

```python
def test_record_sale_descuenta_inventario(conn):
    save_product(conn, PAN_STOCK)  # stock inicial 10 mediante movimiento de entrada
    record_sale(conn, Sale([SaleLine(PAN, 3)], [Payment("efectivo", 5000)]), caja_id="c1")
    assert stock_on_hand(conn, PAN.id) == 7

def test_record_sale_crea_evento_pendiente_con_secuencia(conn):
    ev1 = record_sale(conn, venta_pan(), caja_id="c1")
    ev2 = record_sale(conn, venta_pan(), caja_id="c1")
    assert [e["seq"] for e in pending_events(conn)] == [1, 2]
    assert ev1["event_id"] != ev2["event_id"]

def test_venta_invalida_no_deja_rastro(conn):
    with pytest.raises(InvalidSaleError):
        record_sale(conn, Sale([SaleLine(PAN, 1)], [Payment("efectivo", 100)]), caja_id="c1")
    assert pending_events(conn) == []
    assert stock_on_hand(conn, PAN.id) == 10

def test_mark_sent_saca_eventos_de_la_cola(conn):
    ev = record_sale(conn, venta_pan(), caja_id="c1")
    mark_sent(conn, [ev["event_id"]])
    assert pending_events(conn) == []

def test_find_by_barcode_desconocido_devuelve_none(conn):
    assert find_by_barcode(conn, "000") is None
```

Fixture `conn`: `open_db(str(tmp_path / "caja.db"))`. `PAN_STOCK` es PAN con una entrada inicial de 10 unidades; `venta_pan()` vende 1 pan con 2000 centavos.

- [ ] **Step 2: Ejecutar y confirmar fallo**

Run: `pytest tests/test_localdb.py -v`
Expected: FAIL con `ModuleNotFoundError: pos.localdb`

- [ ] **Step 3: Implementar `pos/localdb.py`**

Usa `isolation_level=None` y `BEGIN IMMEDIATE` para escribir la venta completa en una transacción; `ROLLBACK` si `validate()` falla. El evento es un dict con `event_id` (uuid4 str), `type: "sale_registered"`, `caja_id`, `seq`, `created_at` (ISO UTC), `lines` (lista de `{product_id, sku, name, qty, unit_price_cents}`) y `payments` (lista de `{method, amount_cents}`), `total_cents`. Se guarda como JSON en `outbox.payload`. `seq` se incrementa en `meta` con la clave `seq:<caja_id>`.

- [ ] **Step 4: Ejecutar y confirmar que pasa**

Run: `pytest tests/test_localdb.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add pos/localdb.py tests/test_localdb.py
git commit -m "Agrega almacén SQLite con venta atómica y cola de eventos pendientes"
```

---

### Task 3: Cliente de sincronización (outbox)

**Files:**
- Create: `pos/sync.py`
- Test: `tests/test_sync.py`

**Interfaces:**
- Consumes: `pending_events`, `mark_sent` (Task 2)
- Produces:
  - `sync_once(conn, client: httpx.Client, caja_token: str, limit: int = 100) -> int`: envía `POST /v1/events` por cada evento pendiente en orden de `seq`, con cabecera `Authorization: Bearer <caja_token>`. Responde con el número de eventos confirmados. Se detiene en el primer error de red o 5xx y deja los demás pendientes.
  - Respuestas 201 y 409 cuentan como confirmadas.
  - 401 se propaga como `SyncAuthError(Exception)` sin marcar nada.

- [ ] **Step 1: Escribir pruebas que fallen**

```python
def test_envia_en_orden_y_marca_enviados(conn):
    # tres ventas pendientes con seq 1,2,3
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(201)))
    assert sync_once(conn, client, "tok") == 3
    assert pending_events(conn) == []

def test_error_de_red_deja_pendientes(conn):
    def boom(request): raise httpx.ConnectError("sin red")
    client = httpx.Client(transport=httpx.MockTransport(boom))
    assert sync_once(conn, client, "tok") == 0
    assert len(pending_events(conn)) == 3

def test_reintento_tras_reconexion_no_duplica(conn):
    # primer intento envía 1 y falla en el 2; el reintento reenvía el 2 y el 3
    ...
    # la respuesta 409 del ya aplicado cuenta como confirmada

def test_401_lanza_error_y_no_marca(conn):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(SyncAuthError):
        sync_once(conn, client, "malo")
    assert len(pending_events(conn)) == 3
```

- [ ] **Step 2: Ejecutar y confirmar fallo**

Run: `pytest tests/test_sync.py -v`
Expected: FAIL con `ModuleNotFoundError: pos.sync`

- [ ] **Step 3: Implementar `pos/sync.py`**

Usa `client.post("/v1/events", json=event, headers=...)`. Marca cada evento confirmado de inmediato con `mark_sent` para no reenviarlo si el proceso se detiene después. Antes de enviar, verifica que el siguiente evento no haya sido confirmado ya.

- [ ] **Step 4: Ejecutar y confirmar que pasa**

Run: `pytest tests/test_sync.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add pos/sync.py tests/test_sync.py
git commit -m "Agrega sincronización por outbox con reintentos e idempotencia"
```

---

### Task 4: Modelo de la nube y aplicación idempotente de eventos

**Files:**
- Create: `api/__init__.py`, `api/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: forma del evento de Task 2
- Produces:
  - `make_engine(url: str) -> Engine`: crea tablas con SQLAlchemy 2 (`events`, `sales`, `sale_lines`, `stock_movements`), donde `events.event_id` es la clave primaria.
  - `apply_event(session: Session, event: dict) -> bool`: devuelve `True` si lo aplicó, `False` si el `event_id` ya existía (no escribe nada en ese caso).
  - `stock_levels(session) -> list[dict]`: `{sku, name, on_hand}` ordenado por `name`.
  - `resumen_del_dia(session, day: date) -> dict`: `{total_cents, ventas, por_metodo: {metodo: cents}, mas_vendidos: [{sku, name, qty}]}`.

- [ ] **Step 1: Escribir pruebas que fallen**

```python
def test_apply_event_es_idempotente(session):
    assert apply_event(session, EVENTO_PAN) is True
    assert apply_event(session, EVENTO_PAN) is False
    assert stock_levels(session)[0]["on_hand"] == -1  # venta de 1 pan sin entrada previa

def test_resumen_suma_por_metodo_y_productos(session):
    apply_event(session, evento_mixto())
    r = resumen_del_dia(session, date_of(evento_mixto()))
    assert r["total_cents"] == 2500
    assert r["por_metodo"] == {"efectivo": 1000, "tarjeta": 1500}
    assert r["mas_vendidos"][0]["qty"] == 1
```

`EVENTO_PAN` y `evento_mixto()` son dicts con la forma del evento de Task 2.

- [ ] **Step 2: Ejecutar y confirmar fallo**

Run: `pytest tests/test_store.py -v`
Expected: FAIL con `ModuleNotFoundError: api.store`

- [ ] **Step 3: Implementar `api/store.py`**

Usa `session.get(Event, event_id)` para detectar duplicados antes de insertar. El inventario se calcula con `SUM(delta)` agrupado por producto, y `apply_event` inserta un movimiento con `delta = -qty` por línea.

- [ ] **Step 4: Ejecutar y confirmar que pasa**

Run: `pytest tests/test_store.py -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Commit**

```bash
git add api/ tests/test_store.py
git commit -m "Agrega modelo de nube con aplicación idempotente de eventos"
```

---

### Task 5: API FastAPI con autenticación y panel

**Files:**
- Create: `api/main.py`, `api/templates/panel.html`, `api/config.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `make_engine`, `apply_event`, `stock_levels`, `resumen_del_dia` (Task 4)
- Produces:
  - `Settings` (pydantic-settings): `database_url: str`, `caja_token_sha256: str` (hash del token de caja), `panel_user: str`, `panel_password_sha256: str`
  - `create_app(settings: Settings) -> FastAPI`
  - Endpoints:
    - `GET /health` → 200 `{"ok": true}`
    - `POST /v1/events` (Bearer token de caja): 201 si se aplicó, 409 si ya existía, 401 sin token o token incorrecto, 422 si falta un campo.
    - `GET /v1/resumen/hoy` (Basic): JSON de `resumen_del_dia` para la fecha de hoy en UTC.
    - `GET /v1/inventario` (Basic): JSON de `stock_levels`.
    - `GET /panel` (Basic): HTML con las dos tablas.

- [ ] **Step 1: Escribir pruebas que fallen**

```python
def test_evento_sin_token_responde_401_y_no_guarda(client):
    assert client.post("/v1/events", json=EVENTO_PAN).status_code == 401
    assert client.get("/v1/inventario", auth=PANEL).json() == []

def test_token_correcto_crea_y_repetido_responde_409(client):
    h = {"Authorization": "Bearer " + TOKEN_CAJA}
    assert client.post("/v1/events", json=EVENTO_PAN, headers=h).status_code == 201
    assert client.post("/v1/events", json=EVENTO_PAN, headers=h).status_code == 409

def test_panel_requiere_autenticacion_basica(client):
    assert client.get("/panel").status_code == 401

def test_resumen_refleja_venta_recibida(client):
    ...
```

`TOKEN_CAJA` es un valor de prueba; `caja_token_sha256` se calcula con `hashlib.sha256` en la fixture. `client` usa `TestClient(create_app(Settings(database_url="sqlite:///<tmp>/nube.db", ...)))`.

- [ ] **Step 2: Ejecutar y confirmar fallo**

Run: `pytest tests/test_api.py -v`
Expected: FAIL con `ModuleNotFoundError: api.main`

- [ ] **Step 3: Implementar `api/config.py`, `api/main.py` y `api/templates/panel.html`**

Compara hashes con `hmac.compare_digest`. La dependencia de Basic Auth lee `Authorization: Basic` y compara el usuario y el hash de la contraseña. El panel usa Jinja2 con las mismas tablas que los endpoints JSON. `POST /v1/events` valida el cuerpo con un modelo pydantic mínimo (`event_id`, `type`, `caja_id`, `seq`, `created_at`, `lines`, `payments`, `total_cents`). Si `apply_event` devuelve `False`, responde 409.

- [ ] **Step 4: Ejecutar y confirmar que pasa**

Run: `pytest tests/test_api.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add api/ tests/test_api.py
git commit -m "Agrega API FastAPI con autenticación por token y panel de ventas e inventario"
```

---

### Task 6: Interfaz de caja en PySide6

**Files:**
- Create: `pos/caja_app.py`
- Test: `tests/test_caja_app.py`

**Interfaces:**
- Consumes: `Product`, `Sale`, `SaleLine`, `Payment` (Task 1); `open_db`, `save_product`, `find_by_barcode`, `record_sale` (Task 2)
- Produces:
  - `class CajaWindow(QMainWindow)`: `__init__(conn, caja_id: str)`; campo `barcode_input: QLineEdit`, tabla `lines_table: QTableWidget`, etiqueta `total_label: QLabel`, botón `cobrar_button: QPushButton`.
  - Al presionar Enter en `barcode_input`: busca el código; si existe agrega una línea con cantidad 1 (o incrementa la existente); si no existe, muestra `statusBar().showMessage("Código no encontrado: <codigo>")` y no agrega nada.
  - `cobrar(amount_tendered_cents: int) -> dict`: arma `Sale` con pago `efectivo`, llama `record_sale`, limpia la venta y devuelve el evento.

- [ ] **Step 1: Escribir pruebas que fallen**

```python
def test_escanear_agrega_linea_y_actualiza_total(qtbot, conn):
    w = CajaWindow(conn, "c1"); qtbot.addWidget(w)
    w.barcode_input.setText(PAN.barcode); qtbot.keyClick(w.barcode_input, Qt.Key_Return)
    assert w.total_label.text() == "Total: $12.00"

def test_codigo_desconocido_no_agrega_linea(qtbot, conn):
    w = CajaWindow(conn, "c1"); qtbot.addWidget(w)
    w.barcode_input.setText("000"); qtbot.keyClick(w.barcode_input, Qt.Key_Return)
    assert w.lines_table.rowCount() == 0

def test_cobrar_registra_venta_en_outbox(qtbot, conn):
    ...
    ev = w.cobrar(2000)
    assert pending_events(conn)[0]["event_id"] == ev["event_id"]
```

Ejecuta con `QT_QPA_PLATFORM=offscreen`.

- [ ] **Step 2: Ejecutar y confirmar fallo**

Run: `QT_QPA_PLATFORM=offscreen pytest tests/test_caja_app.py -v`
Expected: FAIL con `ModuleNotFoundError: pos.caja_app`

- [ ] **Step 3: Implementar `pos/caja_app.py`**

Mantiene la venta en memoria como lista de `SaleLine`. `total_label` usa `f"Total: ${cents/100:.2f}"`. Conecta `returnPressed` de `barcode_input` a `_on_scan`. El botón cobrar pide el monto con `QInputDialog.getInt` en centavos. Añade `main()` que abre la base `caja.db` en el directorio del usuario y lanza la ventana.

- [ ] **Step 4: Ejecutar y confirmar que pasa**

Run: `QT_QPA_PLATFORM=offscreen pytest tests/test_caja_app.py -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Commit**

```bash
git add pos/caja_app.py tests/test_caja_app.py
git commit -m "Agrega interfaz de caja con escaneo, total y cobro en efectivo"
```

---

### Task 7: Prueba de extremo a extremo y ejecución

**Files:**
- Create: `tests/test_end_to_end.py`, `README.md`, `requirements.txt`, `.gitignore`

**Interfaces:**
- Consumes: todo lo anterior
- Produces: instrucciones para ejecutar la API local (`uvicorn api.main:app`), el panel, y la caja.

- [ ] **Step 1: Escribir la prueba que falle**

```python
def test_venta_sin_conexion_llega_a_la_nube_y_al_panel(tmp_path):
    conn = open_db(str(tmp_path / "caja.db"))
    record_sale(conn, venta_pan(), caja_id="c1")       # sin red
    record_sale(conn, venta_mixta(), caja_id="c1")
    api = TestClient(create_app(settings_de_prueba(tmp_path)))
    client = httpx.Client(transport=WSGI_OR_ASGI_TRANSPORT_DEL_TESTCLIENT(api))
    assert sync_once(conn, client, TOKEN_CAJA) == 2
    r = api.get("/v1/resumen/hoy", auth=PANEL).json()
    assert r["ventas"] == 2
    assert pending_events(conn) == []
```

- [ ] **Step 2: Ejecutar y confirmar fallo**

Run: `pytest tests/test_end_to_end.py -v`
Expected: FAIL hasta que el transporte entre `httpx` y `TestClient` esté conectado.

- [ ] **Step 3: Completar la integración**

Usa `httpx.Client(transport=..., base_url="http://testserver")` con el transporte de `TestClient`, o bien `api` directamente si la versión lo permite. Documenta los comandos en `README.md`:

```bash
python -m venv .venv && .venv\Scripts\activate   # Windows
pip install -r requirements.txt
set DATABASE_URL=postgresql://...               # URL de la rama dev de Neon
set CAJA_TOKEN_SHA256=...
set PANEL_USER=...
set PANEL_PASSWORD_SHA256=...
uvicorn api.main:app --host 0.0.0.0 --port 8000
```

- [ ] **Step 4: Ejecutar toda la suite**

Run: `QT_QPA_PLATFORM=offscreen pytest -v`
Expected: PASS en todas las pruebas (23 en total).

- [ ] **Step 5: Commit**

```bash
git add tests/test_end_to_end.py README.md requirements.txt .gitignore
git commit -m "Agrega prueba de extremo a extremo y documentación de ejecución"
```

---

## Fuera de alcance de esta versión

- Impresión térmica, cajón y báscula (se hacen en la fase de hardware).
- Panel con WebSocket: el MVP refresca con recarga manual o automática por HTML.
- Autenticación en dos pasos del panel.
- Snapshot periódico de inventario y alertas de diferencia.
- Timbrado CFDI.
- Despliegue en Render y migraciones de Neon: pasos que haces tú con las instrucciones del README.
