"""Checkout A (unpatched): omits delivery method and relies on provider default."""

from __future__ import annotations

from typing import Any

SOURCE_LOCATION = "examples/commerce/consumer/variants/checkout_a.py:13"
CODE_LINE = 'return {"basket_minor": basket_minor, "currency": currency}'


def build_quote_request(basket_minor: int, currency: str, selected_delivery: str) -> dict[str, Any]:
    _ = selected_delivery  # Intentionally omitted in unpatched Checkout A.
    return {"basket_minor": basket_minor, "currency": currency}
