"""Controlled HTTP checkout consumer backed by an isolated SQLite test-mode ledger.

No real payment processor is contacted. Orders and simulated test charges are
persisted in CONSUMER_DB_PATH so an independent observer can inspect actual
ledger effects after every submission (including retries).
"""

from __future__ import annotations

import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

from examples.commerce.consumer.variants import checkout_a, checkout_a_fixed, checkout_b


def _post_json(url: str, payload: dict[str, Any], timeout: float = 5.0) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310 - loopback provider URL
        return int(resp.status), json.loads(resp.read().decode("utf-8"))

VARIANTS = {
    "checkout_a": checkout_a,
    "checkout_b": checkout_b,
    "checkout_a_fixed": checkout_a_fixed,
}


def init_db(db_path: Path, *, allow_duplicate_orders: bool = False) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    order_constraint = "" if allow_duplicate_orders else "UNIQUE(checkout_id)"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS orders (
                row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                checkout_id TEXT NOT NULL,
                selected_delivery TEXT NOT NULL,
                fulfilled_method TEXT NOT NULL,
                basket_minor INTEGER NOT NULL,
                fee_minor INTEGER NOT NULL,
                total_minor INTEGER NOT NULL,
                currency TEXT NOT NULL,
                created_at TEXT NOT NULL
                {"," if order_constraint else ""} {order_constraint}
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS charges (
                row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                checkout_id TEXT NOT NULL,
                amount_minor INTEGER NOT NULL,
                currency TEXT NOT NULL,
                mode TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(checkout_id)
            )
            """
        )
        conn.commit()


def create_server(
    host: str,
    port: int,
    variant: str,
    provider_url: str,
    db_path: Path,
    frozen_clock: str,
    fault_mode: str = "",
) -> ThreadingHTTPServer:
    if variant not in VARIANTS:
        raise ValueError(f"Unsupported CONSUMER_VARIANT: {variant!r}")
    builder = VARIANTS[variant]
    allow_dup = fault_mode == "duplicate_order_on_retry"
    init_db(db_path, allow_duplicate_orders=allow_dup)

    class ConsumerHandler(BaseHTTPRequestHandler):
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
                self._send_json(200, {"status": "ok", "variant": variant, "clock": frozen_clock})
                return
            if parsed.path == "/ledger/state":
                qs = parse_qs(parsed.query)
                checkout_id = qs.get("checkout_id", [None])[0]
                if not checkout_id:
                    self._send_json(400, {"error": "checkout_id is required"})
                    return
                with sqlite3.connect(db_path) as conn:
                    conn.row_factory = sqlite3.Row
                    orders = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT checkout_id, selected_delivery, fulfilled_method, basket_minor, "
                            "fee_minor, total_minor, currency, created_at "
                            "FROM orders WHERE checkout_id = ? ORDER BY row_id ASC",
                            (checkout_id,),
                        ).fetchall()
                    ]
                    charges = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT checkout_id, amount_minor, currency, mode, created_at "
                            "FROM charges WHERE checkout_id = ? ORDER BY row_id ASC",
                            (checkout_id,),
                        ).fetchall()
                    ]
                latest_order = orders[-1] if orders else None
                latest_charge = charges[-1] if charges else None
                self._send_json(
                    200,
                    {
                        "checkout_id": checkout_id,
                        "order_count": len(orders),
                        "charge_count": len(charges),
                        "fulfilled_method": latest_order["fulfilled_method"] if latest_order else None,
                        "total_minor": latest_charge["amount_minor"] if latest_charge else None,
                        "currency": latest_charge["currency"] if latest_charge else None,
                        "orders": orders,
                        "charges": charges,
                    },
                )
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path == "/reset":
                with sqlite3.connect(db_path) as conn:
                    conn.execute("DELETE FROM orders")
                    conn.execute("DELETE FROM charges")
                    conn.commit()
                self._send_json(200, {"status": "reset"})
                return

            if self.path == "/checkout/run":
                payload = self._read_json()
                checkout_id = str(payload["checkout_id"])
                basket_minor = int(payload["basket_minor"])
                currency = str(payload["currency"])
                selected_delivery = str(payload["selected_delivery"])
                retry_count = int(payload.get("simulate_retry_count", 0))
                if retry_count < 0:
                    self._send_json(422, {"error": "simulate_retry_count must be >= 0"})
                    return

                steps: list[dict[str, Any]] = []
                # Step 0: Shopper selection captured.
                steps.append(
                    {
                        "index": 0,
                        "title": "Shopper selects delivery method",
                        "operation": "POST /checkout/selection",
                        "request": {"delivery": selected_delivery},
                        "response": {"selected": selected_delivery},
                        "source_location": "examples/commerce/consumer/server.py:165",
                        "code_line": 'selected_delivery = str(payload["selected_delivery"])',
                        "status_code": 200,
                    }
                )

                # Step 1: Consumer constructs quote payload (variant-specific).
                quote_req = builder.build_quote_request(basket_minor, currency, selected_delivery)
                steps.append(
                    {
                        "index": 1,
                        "title": "Checkout requests a shipping quote",
                        "operation": "BUILD /shipping/quote",
                        "request": quote_req,
                        "response": {
                            "includes_method": "method" in quote_req,
                            "request_keys": sorted(quote_req.keys()),
                        },
                        "source_location": builder.SOURCE_LOCATION,
                        "code_line": builder.CODE_LINE,
                        "status_code": None,
                    }
                )

                total_minor = 0
                fulfilled_method = ""
                quote_body: dict[str, Any] = {}
                quote_status = 0

                for submission_idx in range(1 + retry_count):
                    quote_status, quote_body = _post_json(f"{provider_url}/shipping/quote", quote_req)
                    fee_minor = int(quote_body["fee_minor"])
                    fulfilled_method = str(quote_body["method"])
                    total_minor = basket_minor + fee_minor

                    _post_json(
                        f"{provider_url}/shipping/fulfill",
                        {
                            "checkout_id": checkout_id,
                            "method": fulfilled_method,
                            "fee_minor": fee_minor,
                            "total_minor": total_minor,
                            "currency": currency,
                        },
                    )

                    with sqlite3.connect(db_path) as conn:
                        if fault_mode == "duplicate_order_on_retry":
                            conn.execute(
                                "INSERT INTO orders "
                                "(checkout_id, selected_delivery, fulfilled_method, basket_minor, fee_minor, total_minor, currency, created_at) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (
                                    checkout_id,
                                    selected_delivery,
                                    fulfilled_method,
                                    basket_minor,
                                    fee_minor,
                                    total_minor,
                                    currency,
                                    frozen_clock,
                                ),
                            )
                        else:
                            conn.execute(
                                "INSERT OR IGNORE INTO orders "
                                "(checkout_id, selected_delivery, fulfilled_method, basket_minor, fee_minor, total_minor, currency, created_at) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (
                                    checkout_id,
                                    selected_delivery,
                                    fulfilled_method,
                                    basket_minor,
                                    fee_minor,
                                    total_minor,
                                    currency,
                                    frozen_clock,
                                ),
                            )
                        if fault_mode != "skip_charge" or submission_idx < 0:
                            conn.execute(
                                "INSERT OR IGNORE INTO charges "
                                "(checkout_id, amount_minor, currency, mode, created_at) "
                                "VALUES (?, ?, ?, ?, ?)",
                                (checkout_id, total_minor, currency, "test_mode_ledger", frozen_clock),
                            )
                        conn.commit()

                # Step 2: Real HTTP quote response from shipping provider.
                steps.append(
                    {
                        "index": 2,
                        "title": "Shipping provider returns a quote",
                        "operation": "POST /shipping/quote",
                        "request": quote_req,
                        "response": quote_body,
                        "source_location": "examples/commerce/provider/server.py:126",
                        "code_line": "resolved_method = str(requested_method) if requested_method else default_method",
                        "status_code": quote_status,
                    }
                )

                # Step 3: Order total calculated and written to isolated ledger.
                steps.append(
                    {
                        "index": 3,
                        "title": "Checkout records order and test charge",
                        "operation": "POST /shipping/fulfill",
                        "request": {
                            "checkout_id": checkout_id,
                            "basket_minor": basket_minor,
                            "include_shipping": True,
                            "attempts_submitted": 1 + retry_count,
                        },
                        "response": {
                            "total_minor": total_minor,
                            "currency": currency,
                            "fulfilled_method": fulfilled_method,
                        },
                        "source_location": "examples/commerce/consumer/server.py:213",
                        "code_line": 'total_minor = basket_minor + fee_minor',
                        "status_code": 200,
                    }
                )

                self._send_json(
                    200,
                    {
                        "checkout_id": checkout_id,
                        "total_minor": total_minor,
                        "currency": currency,
                        "fulfilled_method": fulfilled_method,
                        "attempts_submitted": 1 + retry_count,
                        "steps": steps,
                    },
                )
                return

            self._send_json(404, {"error": "not found"})

    return ThreadingHTTPServer((host, port), ConsumerHandler)


def main() -> None:
    host = os.environ.get("CONSUMER_HOST", "127.0.0.1")
    port = int(os.environ["CONSUMER_PORT"])
    variant = os.environ["CONSUMER_VARIANT"]
    provider_url = os.environ["PROVIDER_URL"]
    db_path = Path(os.environ["CONSUMER_DB_PATH"])
    frozen_clock = os.environ.get("FROZEN_CLOCK", "2026-12-30T00:00:00Z")
    fault_mode = os.environ.get("CONSUMER_FAULT_MODE", "")
    server = create_server(host, port, variant, provider_url, db_path, frozen_clock, fault_mode)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
