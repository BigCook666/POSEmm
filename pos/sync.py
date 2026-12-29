"""Envía a la nube los eventos pendientes de la caja, en orden y de forma idempotente."""
from __future__ import annotations

import sqlite3

import httpx

from pos.localdb import mark_sent, pending_events

CONFIRMADOS = {201, 409}  # 409: la nube ya aplicó ese evento


class SyncAuthError(Exception):
    """El token de la caja fue rechazado; no se marca nada como enviado."""


def sync_once(
    conn: sqlite3.Connection,
    client: httpx.Client,
    caja_token: str,
    limit: int = 100,
) -> int:
    confirmados = 0
    headers = {"Authorization": f"Bearer {caja_token}"}
    for event in pending_events(conn, limit=limit):
        try:
            response = client.post("/v1/events", json=event, headers=headers)
        except httpx.TransportError:
            break
        if response.status_code == 401:
            raise SyncAuthError("Token de caja rechazado")
        if response.status_code not in CONFIRMADOS:
            break
        mark_sent(conn, [event["event_id"]])
        confirmados += 1
    return confirmados
