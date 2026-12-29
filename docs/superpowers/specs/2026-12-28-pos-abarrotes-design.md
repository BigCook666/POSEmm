# Diseño: POS para abarrotes (México)

Estado: **Aprobada** (2026-12-28)

## Intención

Sistema de punto de venta para una tienda de abarrotes con una caja, operable aunque falle internet, que permita consultar desde fuera de la tienda las ventas totales y el inventario casi en tiempo real.

## Objetivos

- Vender rápido con teclado y escáner, sin depender de la red.
- Consultar ventas totales e inventario desde un panel remoto, con retraso de segundos cuando hay conexión.
- Cumplir con facturación electrónica CFDI 4.0 mediante un PAC externo.
- Operar dentro de los recursos del equipo: AMD A6-6400B, 6 GB de RAM, Windows 10 x64, HDD de 466 GB.

## No objetivos (por ahora)

- Varias cajas por tienda o varias sucursales.
- Escritura desde el panel remoto. El panel es de sólo lectura.
- Construir el timbrado CFDI propio.

## Restricciones

- Memoria objetivo de la aplicación de caja: unos 300 a 400 MB.
- La caja es la única fuente de escritura. La nube es un espejo.
- Credenciales y claves nunca van en el repositorio.

## Enfoque elegido

**Python con aplicación de escritorio local y API en la nube.**

| Enfoque | Decisión |
|---|---|
| A. PySide6 en caja + FastAPI en la nube + PostgreSQL | **Elegido** |
| B. CustomTkinter en caja + FastAPI en la nube | Descartado: UI menos adecuada para captura intensiva con teclado |
| C. Sólo web con navegador | Descartado: sin operación offline real y consumo alto de RAM en caja |

## Arquitectura

**Caja (PySide6):**

- Interfaz de venta, cobro, cortes e inventario.
- SQLite en modo WAL como base local. Toda venta se confirma aquí primero.
- Cola de sincronización (outbox): cada evento lleva un UUID y un número de secuencia por caja.
- Periféricos: impresora térmica 58/80 mm (ESC/POS en modo RAW), cajón de dinero (comando ESC p), báscula por puerto serial (pyserial).

**Nube:**

- API en FastAPI, desplegada en Render (plan gratuito para desarrollo; plan de pago antes de operar).
- PostgreSQL en Neon. Ramas: `production` (principal) y `dev` (desarrollo).
- Recibe eventos, guarda el histórico y expone endpoints de sólo lectura.
- WebSocket hacia el panel para actualizaciones en vivo.

**Panel remoto:**

- Jinja2 con HTMX. Inicio de sesión con autenticación en dos pasos. Rol de sólo lectura.
- Muestra: ventas totales del día, acumuladas y por método de pago; ventas por hora y por cajero; productos más vendidos; existencias actuales; productos bajo mínimo; estado de la caja y tiempo desde su última sincronización.

## Flujo de sincronización

1. La caja confirma la venta en SQLite local.
2. Un hilo de sincronización envía el evento a la API por HTTPS.
3. La API lo guarda en PostgreSQL y lo publica por WebSocket.
4. Sin conexión, los eventos se acumulan y se envían en orden al reconectar. El UUID evita duplicados.
5. Los reintentos usan espera creciente, para tolerar el arranque en frío del plan gratuito.

## Inventario

- Cada venta, entrada o ajuste genera un movimiento. La nube calcula las existencias a partir de ellos.
- Cada 15 minutos y al hacer corte, la caja envía un snapshot completo de existencias.
- Una diferencia entre movimientos y snapshot genera una alerta. No se corrige en silencio.

## Seguridad

- Cada caja se autentica con un token rotable. Su valor se guarda como hash en la nube.
- El panel requiere contraseña y autenticación en dos pasos.
- Bitácora de accesos al panel.
- Secretos en variables de entorno, nunca en el código.

## Facturación

- Facturas individuales desde el ticket y factura global diaria, semanal o mensual.
- Timbrado mediante la API de un PAC externo. Pendiente elegir proveedor.

## Módulos (pendientes de detallar)

Los seis módulos de la estructura original se definirán uno por uno. Primero: **1. Caja Rápida (Venta)**.

## Preguntas abiertas

- Proveedor PAC para CFDI.
- Límites reales de almacenamiento y arranque en frío de los planes gratuitos de Neon y Render.
- Migración de Windows 10 o compra de ESU, dado que ya no recibe actualizaciones de seguridad estándar.
