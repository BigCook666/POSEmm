# POS Abarrotes (versión preliminar)

Caja de venta en PySide6 con cola de sincronización hacia una API FastAPI, y panel de consulta de ventas e inventario.

Diseño: `docs/superpowers/specs/2026-12-28-pos-abarrotes-design.md`
Plan: `docs/superpowers/plans/2026-12-28-pos-abarrotes-mvp.md`

## Pruebas

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
set QT_QPA_PLATFORM=offscreen   # sólo para pruebas de interfaz sin pantalla
pytest
```

## Configuración de la nube

Variables de entorno (nunca en el repositorio):

| Variable | Descripción |
|---|---|
| `DATABASE_URL` | Cadena de conexión de la rama `dev` (o `production`) de Neon, con `sslmode=require` |
| `CAJA_TOKEN_SHA256` | SHA-256 del token de la caja |
| `PANEL_USER` | Usuario del panel |
| `PANEL_PASSWORD_SHA256` | SHA-256 de la contraseña del panel |

Generar un secreto y su hash:

```bash
python -c "import secrets,hashlib; t=secrets.token_urlsafe(32); print(t); print(hashlib.sha256(t.encode()).hexdigest())"
```

Guarda el token en la caja y el hash en la nube.

## Ejecutar la API

```bash
uvicorn api.main:build_app --factory --host 0.0.0.0 --port 8000
```

Endpoints:

- `GET /health`
- `POST /v1/events` (token de caja)
- `GET /v1/resumen/hoy`, `GET /v1/inventario`, `GET /panel` (usuario y contraseña del panel)

## Ejecutar la caja

```bash
set CAJA_API_URL=https://tu-api.onrender.com
set CAJA_TOKEN=token-de-la-caja
python -m pos.caja_app
```

La base local queda en `%USERPROFILE%\POSAbarrotes\caja.db`. Si defines `CAJA_API_URL` y `CAJA_TOKEN`, la caja intenta sincronizar cada 10 segundos; sin conexión, los eventos se quedan en la cola local.

## Fuera de alcance de esta versión

Impresión térmica, cajón, báscula, timbrado CFDI, WebSocket del panel, autenticación en dos pasos y snapshot periódico de inventario.

## Primera venta de prueba (paso a paso)

1. Genera el token de la caja y el hash del panel:

   ```bash
   python -c "import secrets,hashlib; t=secrets.token_urlsafe(32); print('CAJA_TOKEN=' + t); print('CAJA_TOKEN_SHA256=' + hashlib.sha256(t.encode()).hexdigest())"
   python -c "import hashlib,getpass; p=getpass.getpass('Contraseña del panel: '); print('PANEL_PASSWORD_SHA256=' + hashlib.sha256(p.encode()).hexdigest())"
   ```

   Pon `CAJA_TOKEN` en la caja y `CAJA_TOKEN_SHA256` en Render. Pon el hash del panel en Render.

2. En Render (Web Service, Python 3.12):
   - Build command: `pip install -r requirements-api.txt`
   - Start command: `uvicorn api.main:build_app --factory --host 0.0.0.0 --port $PORT`
   - Health check path: `/health`
   - Variables: `DATABASE_URL`, `CAJA_TOKEN_SHA256`, `PANEL_USER`, `PANEL_PASSWORD_SHA256`

3. En el equipo de la caja, instala `requirements.txt` y define `CAJA_API_URL`, `CAJA_TOKEN` y `CAJA_ID`.

4. Da de alta productos y existencias:

   ```bash
   python -m pos.alta --sku PAN1 --barcode 7500000001 --name "Pan blanco" --precio 12.00 --entrada 20
   ```

5. Abre la caja con `python -m pos.caja_app`, escanea `7500000001` y cobra. La venta se envía a la nube en menos de 10 segundos.

6. Consulta el panel en `https://tu-api.onrender.com/panel` desde el celular, con el usuario y la contraseña del panel.

## Prueba local de extremo a extremo

Con la API corriendo en `127.0.0.1:8000` (SQLite local, mismas variables que en la nube):

```bash
python scripts/prueba_local.py
```

El script vende desde la ventana de caja, sincroniza por HTTP y verifica resumen, inventario y panel.

## Ecosistema completo en este equipo (una sola orden)

```bash
python -m pos.ecosistema
```

Arranca la API local, abre la ventana de caja con productos de prueba y abre el panel en el navegador. Las credenciales se generan una vez y quedan en `%USERPROFILE%\POSAbarrotes-prueba\prueba.env`. Códigos de prueba: `7500000001` (pan), `7500000002` (leche), `7500000003` (refresco).

La caja sincroniza cada 5 segundos. El botón **Sincronizar ahora** fuerza el envío, y la barra de estado muestra cuántos eventos siguen en cola.
