"""Checkout A (repaired): explicitly forwards the shopper's selected delivery method."""

from __future__ import annotations

from typing import Any

SOURCE_LOCATION = "examples/commerce/consumer/variants/checkout_a_fixed.py:12"
CODE_LINE = 'return {"basket_minor": basket_minor, "currency": currency, "method": selected_delivery}'


def build_quote_request(basket_minor: int, currency: str, selected_delivery: str) -> dict[str, Any]:
    return {"basket_minor": basket_minor, "currency": currency, "method": selected_delivery}
