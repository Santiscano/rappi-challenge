"""Registro de cada notificación enviada (o fallida) en la misma SQLite del motor.
Responde: ¿qué mensaje llegó, cuándo, por qué canal, si lo escribió el LLM y cuánto costó?"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import List

SCHEMA = """
CREATE TABLE IF NOT EXISTS notifications (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sent_at       TEXT NOT NULL,      -- hora real del envío
    engine_time   TEXT NOT NULL,      -- hora del motor (histórica en --simulate)
    source        TEXT NOT NULL,      -- open-meteo | simulate
    alert_ids     TEXT NOT NULL,      -- ids de la tabla alerts incluidos en el mensaje
    channel       TEXT NOT NULL,      -- telegram | console
    ok            INTEGER NOT NULL,
    detail        TEXT,
    composer      TEXT NOT NULL,      -- modelo LLM o "plantilla"
    fallback      TEXT,               -- motivo si se usó plantilla en vez del LLM
    input_tokens  INTEGER,
    output_tokens INTEGER,
    cost_usd      REAL,
    text          TEXT NOT NULL
);
"""


class NotificationLog:
    """Repositorio de notificaciones sobre SQLite."""

    def __init__(self, db_path: Path):
        """Abre (o crea) la tabla de notificaciones en la base compartida con el motor."""
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        with sqlite3.connect(db_path) as c:
            c.executescript(SCHEMA)

    def record(self, *, engine_time: datetime, source: str, alert_ids: List[int], channel: str, ok: bool,
               detail: str, composer: str, fallback: str | None, input_tokens: int, output_tokens: int,
               cost_usd: float, text: str) -> int:
        """Guarda una notificación y devuelve su id."""
        with sqlite3.connect(self.db_path) as c:
            cur = c.execute(
                "INSERT INTO notifications (sent_at, engine_time, source, alert_ids, channel, ok, detail, composer,"
                " fallback, input_tokens, output_tokens, cost_usd, text) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), engine_time.isoformat(), source,
                 json.dumps(alert_ids), channel, int(ok), detail, composer, fallback, input_tokens,
                 output_tokens, cost_usd, text))
            return int(cur.lastrowid)

    def list(self, limit: int = 20) -> List[dict]:
        """Últimas notificaciones (más recientes primero), para el endpoint GET /notifications."""
        with sqlite3.connect(self.db_path) as c:
            c.row_factory = sqlite3.Row
            rows = c.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
