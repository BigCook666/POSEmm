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
