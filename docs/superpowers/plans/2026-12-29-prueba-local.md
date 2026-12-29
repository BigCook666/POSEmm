# Prueba local: venta y consulta desde la API

Estado: **Completada** (2026-12-29)

**Objetivo:** demostrar en este equipo, antes de Render y Neon, que una venta de la caja llega a la API y se consulta en el panel.

**Pasos y resultado**

1. Verificar dependencias de producción en un entorno limpio (`requirements-api.txt`). Resultado: instalan; las pruebas de la API pasan (14).
2. Correr la suite completa en el entorno de desarrollo. Resultado: 40 pruebas pasan.
3. Levantar la API localmente con SQLite y las variables de `.env.example`. Resultado: `/health` responde 200 y el panel exige autenticación.
4. Ejecutar `scripts/prueba_local.py`: da de alta productos, cobra dos ventas en la ventana de caja, sincroniza por HTTP y consulta resumen, inventario y panel. Resultado: 4 eventos confirmados y todas las verificaciones en OK.

**Decisiones**

- Se usa SQLite local para la prueba; Neon y Render se conectan después con las mismas variables.
- La prueba pasa por la ventana de caja real (modo offscreen), no por llamadas directas, para cubrir el flujo de escaneo y cobro.
- `requirements-api.txt` no incluye `httpx2`, porque la API en producción no lo necesita; sólo las pruebas con `TestClient`.

**Pendiente antes de producción**

- Probar la ventana de caja con pantalla en el equipo de la tienda.
- Probar la conexión real a Neon y el arranque en frío de Render.
