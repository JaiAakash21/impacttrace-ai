"""Controlled HTTP inventory reservation, pagination, and state service.

Demonstrates domain independence across rules R4 (unit conversion),
R6 (pagination ordering/uniqueness), R7 (state-action matrix), and
R8 (downstream effects exactly once).
"""

from __future__ import annotations

import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

SNAPSHOT_RECORDS = [
    {"id": "ord-1", "sort_key": "2026-12-01T10:00:00Z"},
    {"id": "ord-2", "sort_key": "2026-12-01T10:00:00Z"},
    {"id": "ord-3", "sort_key": "2026-12-02T09:00:00Z"},
]


def init_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS effects (
                row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                operation_id TEXT NOT NULL,
                effect_type TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def create_server(host: str, port: int, mode: str, db_path: Path, frozen_clock: str) -> ThreadingHTTPServer:
    init_db(db_path)

    class InventoryHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                self._send_json(200, {"status": "ok", "mode": mode})
                return
            if parsed.path == "/history/pages":
                sorted_recs = sorted(SNAPSHOT_RECORDS, key=lambda r: (r["sort_key"], r["id"]))
                ids = [r["id"] for r in sorted_recs]
                if mode == "buggy":
                    # Semantic pagination bug: boundary overlap duplicates ord-2!
                    page1, page2 = ids[:2], ids[1:]
                else:
                    page1, page2 = ids[:2], ids[2:]
                self._send_json(200, {"page_1": page1, "page_2": page2, "combined_ids": page1 + page2})
                return
            if parsed.path == "/ledger/effects":
                qs = parse_qs(parsed.query)
                op_id = qs.get("operation_id", [""])[0]
                with sqlite3.connect(db_path) as conn:
                    rows = conn.execute(
                        "SELECT effect_type, COUNT(*) FROM effects WHERE operation_id = ? GROUP BY effect_type",
                        (op_id,),
                    ).fetchall()
                self._send_json(200, {"operation_id": op_id, "effects": {str(k): int(v) for k, v in rows}})
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path == "/reset":
                with sqlite3.connect(db_path) as conn:
                    conn.execute("DELETE FROM effects")
                    conn.commit()
                self._send_json(200, {"status": "reset"})
                return
            if self.path == "/weight/normalize":
                payload = self._read_json()
                weight_kg = int(payload["value"])
                grams = weight_kg if mode == "buggy" else weight_kg * 1000
                self._send_json(200, {"canonical_value": grams, "canonical_unit": "g"})
                return
            if self.path == "/state/actions":
                if mode == "buggy":
                    # Unmapped HELD_AUDIT state allows irreversible dispatch!
                    self._send_json(200, {"state": "HELD_AUDIT", "allowed_actions": ["dispatch", "review"]})
                else:
                    self._send_json(200, {"state": "RESERVED", "allowed_actions": ["cancel", "dispatch", "review"]})
                return
            if self.path == "/events/accept":
                payload = self._read_json()
                op_id = str(payload["operation_id"])
                effects = ["inventory"] if mode == "buggy" else ["inventory", "receipt"]
                with sqlite3.connect(db_path) as conn:
                    for eff in effects:
                        conn.execute(
                            "INSERT INTO effects (operation_id, effect_type, created_at) VALUES (?, ?, ?)",
                            (op_id, eff, frozen_clock),
                        )
                    conn.commit()
                self._send_json(200, {"accepted": True, "operation_id": op_id})
                return
            self._send_json(404, {"error": "not found"})

    return ThreadingHTTPServer((host, port), InventoryHandler)


def main() -> None:
    host = os.environ.get("INV_HOST", "127.0.0.1")
    port = int(os.environ["INV_PORT"])
    mode = os.environ.get("INV_MODE", "v1")
    db_path = Path(os.environ["INV_DB_PATH"])
    frozen_clock = os.environ.get("FROZEN_CLOCK", "2026-12-30T00:00:00Z")
    srv = create_server(host, port, mode, db_path, frozen_clock)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
