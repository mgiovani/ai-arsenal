import json
import sqlite3
import threading
import time
from collections.abc import Collection
from typing import Any


class StoreStats:
    _lock: threading.RLock
    _db: sqlite3.Connection

    def _run(self, sql: str, params: dict[str, Any] | tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, params).fetchall()

    def counts(self) -> dict[str, dict[str, int]]:
        # source -> status -> unit count
        out: dict[str, dict[str, int]] = {}
        for r in self._run(
            'SELECT source, status, COUNT(*) AS n FROM unit GROUP BY 1, 2'
        ):
            out.setdefault(r['source'], {})[r['status']] = r['n']
        return out

    def token_total(
        self, source: str | None = None, exclude: Collection[int] = ()
    ) -> int:
        rows = self._run(
            "SELECT COALESCE(SUM(tokens), 0) AS t FROM unit WHERE status = 'done' "
            'AND (:source IS NULL OR source = :source) '
            'AND id NOT IN (SELECT value FROM json_each(:dropped))',
            {'source': source, 'dropped': json.dumps(sorted(exclude))},
        )
        return rows[0]['t']

    def token_max(self, source: str | None = None, exclude: Collection[int] = ()) -> int:
        rows = self._run(
            "SELECT COALESCE(MAX(tokens), 0) AS t FROM unit WHERE status = 'done' "
            'AND (:source IS NULL OR source = :source) '
            'AND id NOT IN (SELECT value FROM json_each(:dropped))',
            {'source': source, 'dropped': json.dumps(sorted(exclude))},
        )
        return rows[0]['t']

    def log_throttle(
        self,
        host: str,
        event: str,
        status: int | None = None,
        wait: float = 0.0,
        detail: str | None = None,
    ) -> None:
        self._run(
            'INSERT INTO throttle_event(ts, host, event, status, wait, detail) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            (time.time(), host, event, status, wait, detail),
        )

    def throttle_counts(self) -> dict[str, dict[str, int]]:
        counts: dict[str, dict[str, int]] = {}
        for r in self._run(
            'SELECT host, event, COUNT(*) AS n FROM throttle_event GROUP BY host, event'
        ):
            counts.setdefault(r['host'], {})[r['event']] = r['n']
        return counts

    def throttle_events(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self._run(
            'SELECT * FROM throttle_event ORDER BY id DESC LIMIT ?', (limit,)
        )
        return [dict(r) for r in reversed(rows)]
