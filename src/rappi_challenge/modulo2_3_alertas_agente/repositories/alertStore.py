"""Memoria del motor en SQLite: evita alertas duplicadas y deja un log auditable de cada decisión
(qué se alertó, cuándo, por qué, qué se suprimió y si llegó al usuario).
Cambiar a Postgres = reescribir solo este archivo."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, List, Optional

from ..models.alert import Alert, RiskLevel

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at          TEXT NOT NULL,     -- hora real de ejecución (auditoría)
    created_at      TEXT NOT NULL,     -- hora "del motor" (en --simulate es la hora histórica)
    zone            TEXT NOT NULL,
    event_key       TEXT NOT NULL,     -- zona + inicio de la lluvia
    risk            TEXT NOT NULL,
    risk_level      INTEGER NOT NULL,
    projected_ratio REAL,
    precip_mm       REAL,
    earnings_from   INTEGER,
    earnings_to     INTEGER,
    status          TEXT NOT NULL,     -- NEW | ESCALATION | SUPPRESSED
    delivered       INTEGER NOT NULL DEFAULT 0,  -- 1 = llegó al usuario (consola o Telegram)
    source          TEXT NOT NULL,     -- open-meteo | simulate
    payload         TEXT NOT NULL      -- alerta completa en JSON
);
CREATE INDEX IF NOT EXISTS idx_alerts_zone_time ON alerts(zone, created_at);
"""
SENT = ("NEW", "ESCALATION")


class AlertStore:
    """Repositorio de alertas sobre SQLite."""

    def __init__(self, db_path: Path):
        """Abre (o crea) la base de datos y su esquema."""
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        """Conexión de corta duración: abre, hace commit y cierra (seguro con varios procesos)."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def last_delivered(self, zone: str, since: datetime) -> Optional[sqlite3.Row]:
        """Última alerta de la zona que SÍ llegó al usuario desde `since`. Si Telegram falló,
        la alerta no cuenta como enviada y se vuelve a intentar en la siguiente corrida."""
        with self._conn() as c:
            return c.execute(
                f"SELECT * FROM alerts WHERE zone=? AND created_at>=? AND status IN {SENT} AND delivered=1 "
                "ORDER BY created_at DESC, id DESC LIMIT 1", (zone, since.isoformat())).fetchone()

    def apply_dedup(self, alerts: List[Alert], now: datetime, cooldown_h: float, source: str) -> List[Alert]:
        """Regla 4 del motor: misma zona dentro del cooldown → SUPPRESSED, salvo que el riesgo suba
        (ESCALATION). Guarda TODAS las alertas (incluidas las suprimidas) y les asigna su id."""
        since = now - timedelta(hours=cooldown_h)
        for alert in alerts:
            prev = self.last_delivered(alert.zone, since)
            if prev is None:
                alert.status = "NEW"
            elif alert.risk > RiskLevel(prev["risk_level"]):
                alert.status = "ESCALATION"
            else:
                alert.status = "SUPPRESSED"
            alert.id = self._insert(alert, source)
        return alerts

    def mark_delivered(self, ids: Iterable[int]) -> None:
        """Marca alertas como entregadas al usuario (se llama después de imprimir / enviar a Telegram)."""
        ids = [i for i in ids if i is not None]
        if ids:
            with self._conn() as c:
                c.execute(f"UPDATE alerts SET delivered=1 WHERE id IN ({','.join('?' * len(ids))})", ids)

    def list_alerts(self, limit: int = 50) -> List[dict]:
        """Últimas alertas registradas (más recientes primero), para el endpoint GET /alerts."""
        with self._conn() as c:
            rows = c.execute("SELECT id, run_at, created_at, zone, risk, projected_ratio, precip_mm, earnings_from,"
                             " earnings_to, status, delivered, source FROM alerts ORDER BY id DESC LIMIT ?",
                             (limit,)).fetchall()
        return [dict(r) for r in rows]

    def _insert(self, a: Alert, source: str) -> int:
        """Inserta una alerta y devuelve su id."""
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO alerts (run_at, created_at, zone, event_key, risk, risk_level, projected_ratio,"
                " precip_mm, earnings_from, earnings_to, status, source, payload)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), a.created_at.isoformat(), a.zone, a.event_key,
                 a.risk.label, int(a.risk), a.projected_ratio, a.precip_mm, a.earnings_from, a.earnings_to,
                 a.status, source, json.dumps(a.to_dict(), ensure_ascii=False, default=str)))
            return int(cur.lastrowid)
