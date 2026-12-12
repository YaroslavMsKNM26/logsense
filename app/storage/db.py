"""Сховище результатів обробки журналів (SQLite)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, created TEXT DEFAULT (datetime('now','localtime')),
    parser TEXT, mode TEXT, log_format TEXT,
    n_lines INTEGER, n_templates INTEGER, n_groups INTEGER,
    timings TEXT, params TEXT
);
CREATE TABLE IF NOT EXISTS records (
    run_id INTEGER, line_no INTEGER, ts TEXT, ts_epoch REAL, level TEXT, component TEXT,
    session TEXT, group_id TEXT, template_id TEXT, message TEXT,
    PRIMARY KEY (run_id, line_no)
);
CREATE INDEX IF NOT EXISTS idx_records_tpl ON records(run_id, template_id);
CREATE INDEX IF NOT EXISTS idx_records_grp ON records(run_id, group_id);
CREATE INDEX IF NOT EXISTS idx_records_lvl ON records(run_id, level);
CREATE TABLE IF NOT EXISTS templates (
    run_id INTEGER, template_id TEXT, template TEXT, count INTEGER, level TEXT,
    PRIMARY KEY (run_id, template_id)
);
CREATE TABLE IF NOT EXISTS detections (
    run_id INTEGER, method TEXT, group_id TEXT, score REAL, is_anomaly INTEGER,
    n_events INTEGER, reason TEXT,
    PRIMARY KEY (run_id, method, group_id)
);
CREATE TABLE IF NOT EXISTS labels (
    run_id INTEGER, group_id TEXT, label INTEGER, kind TEXT,
    PRIMARY KEY (run_id, group_id)
);
"""


class Storage:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._mem: Optional[sqlite3.Connection] = None
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        if self.path == ":memory:":
            if self._mem is None:
                self._mem = sqlite3.connect(":memory:", check_same_thread=False)
                self._mem.row_factory = sqlite3.Row
            yield self._mem
            self._mem.commit()
            return
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # ---- запис ----------------------------------------------------------------
    def create_run(self, **fields: Any) -> int:
        for k in ("timings", "params"):
            if k in fields and not isinstance(fields[k], str):
                fields[k] = json.dumps(fields[k], ensure_ascii=False)
        cols = ", ".join(fields)
        q = ", ".join("?" for _ in fields)
        with self.conn() as c:
            cur = c.execute(f"INSERT INTO runs ({cols}) VALUES ({q})", list(fields.values()))
            return int(cur.lastrowid)

    def insert_many(self, table: str, rows: list[tuple]) -> None:
        if not rows:
            return
        q = ", ".join("?" for _ in rows[0])
        with self.conn() as c:
            c.executemany(f"INSERT OR REPLACE INTO {table} VALUES ({q})", rows)

    def delete_run(self, run_id: int) -> None:
        with self.conn() as c:
            for t in ("records", "templates", "detections", "labels"):
                c.execute(f"DELETE FROM {t} WHERE run_id=?", (run_id,))
            c.execute("DELETE FROM runs WHERE id=?", (run_id,))

    # ---- читання -------------------------------------------------------------
    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> Optional[dict]:
        rows = self.query(sql, params)
        return rows[0] if rows else None
