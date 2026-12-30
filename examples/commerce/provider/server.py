"""Controlled HTTP shipping provider (v1 default=standard, v2 default=express).

Both versions expose identical JSON schemas and HTTP 200 responses. Only the
omitted-option default delivery method changes between v1 and v2.
"""

from __future__ import annotations

import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

# Provider's own fee schedule (kept strictly separate from fixtures/cart_v1.json).
PROVIDER_FEES_MINOR: dict[str, int] = {
    "standard": 5000,
    "express": 15000,
}


def resolve_default_method(version: str) -> str:
    if version == "v1":
        return "standard"
    if version == "v2":
        return "express"
    raise ValueError(f"Unsupported PROVIDER_VERSION: {version!r}")


def init_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS fulfillments (
                row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                checkout_id TEXT NOT NULL,
                method TEXT NOT NULL,
                fee_minor INTEGER NOT NULL,
                total_minor INTEGER NOT NULL,
                currency TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(checkout_id)
            )
            """
        )
        conn.commit()


def create_server(
    host: str,
    port: int,
    version: str,
    db_path: Path,
    frozen_clock: str,
) -> ThreadingHTTPServer:
    default_method = resolve_default_method(version)
    init_db(db_path)

    class ProviderHandler(BaseHTTPRequestHandler):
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
                self._send_json(200, {"status": "ok", "version": version, "clock": frozen_clock})
                return
            if parsed.path == "/ledger/fulfillments":
                qs = parse_qs(parsed.query)
                checkout_id = qs.get("checkout_id", [None])[0]
                if not checkout_id:
                    self._send_json(400, {"error": "checkout_id is required"})
                    return
                with sqlite3.connect(db_path) as conn:
                    conn.row_factory = sqlite3.Row
                    rows = conn.execute(
                        "SELECT checkout_id, method, fee_minor, total_minor, currency, created_at "
                        "FROM fulfillments WHERE checkout_id = ? ORDER BY row_id ASC",
                        (checkout_id,),
                    ).fetchall()
                records = [dict(r) for r in rows]
                latest = records[-1] if records else None
                self._send_json(
                    200,
                    {
                        "checkout_id": checkout_id,
                        "fulfillment_count": len(records),
                        "method": latest["method"] if latest else None,
                        "fee_minor": latest["fee_minor"] if latest else None,
                        "total_minor": latest["total_minor"] if latest else None,
                        "currency": latest["currency"] if latest else None,
                        "records": records,
                    },
                )
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path == "/reset":
                with sqlite3.connect(db_path) as conn:
                    conn.execute("DELETE FROM fulfillments")
                    conn.commit()
                self._send_json(200, {"status": "reset"})
                return

            if self.path == "/shipping/quote":
                payload = self._read_json()
                currency = str(payload.get("currency", "INR"))
                requested_method = payload.get("method")
                resolved_method = str(requested_method) if requested_method else default_method
                if resolved_method not in PROVIDER_FEES_MINOR:
                    self._send_json(422, {"error": f"Unknown delivery method: {resolved_method}"})
                    return
                self._send_json(
                    200,
                    {
                        "method": resolved_method,
                        "fee_minor": PROVIDER_FEES_MINOR[resolved_method],
                        "currency": currency,
                        "timestamp": frozen_clock,
                    },
                )
                return

            if self.path == "/shipping/fulfill":
                payload = self._read_json()
                checkout_id = str(payload["checkout_id"])
                method = str(payload["method"])
                fee_minor = int(payload["fee_minor"])
                total_minor = int(payload["total_minor"])
                currency = str(payload["currency"])
                with sqlite3.connect(db_path) as conn:
                    conn.execute(
                        "INSERT OR IGNORE INTO fulfillments "
                        "(checkout_id, method, fee_minor, total_minor, currency, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (checkout_id, method, fee_minor, total_minor, currency, frozen_clock),
                    )
                    conn.commit()
                self._send_json(
                    200,
                    {
                        "checkout_id": checkout_id,
                        "method": method,
                        "fee_minor": fee_minor,
                        "total_minor": total_minor,
                        "currency": currency,
                        "status": "fulfilled",
                    },
                )
                return

            self._send_json(404, {"error": "not found"})

    return ThreadingHTTPServer((host, port), ProviderHandler)


def main() -> None:
    host = os.environ.get("PROVIDER_HOST", "127.0.0.1")
    port = int(os.environ["PROVIDER_PORT"])
    version = os.environ["PROVIDER_VERSION"]
    db_path = Path(os.environ["PROVIDER_DB_PATH"])
    frozen_clock = os.environ.get("FROZEN_CLOCK", "2026-12-30T00:00:00Z")
    server = create_server(host, port, version, db_path, frozen_clock)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
