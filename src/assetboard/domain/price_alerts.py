"""Price alert decisions for daily, provider-supplied quotes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from assetboard.domain.prices import is_stale


@dataclass(frozen=True, slots=True)
class AlertQuote:
    date: date
    price: Decimal


def eligible_quote(quote: AlertQuote, today: date) -> bool:
    return quote.date <= today and not is_stale(quote.date, today)


def on_trigger_side(price: Decimal, threshold: Decimal, direction: str) -> bool:
    return price >= threshold if direction == "above" else price <= threshold


def crosses(
    previous: AlertQuote | None, current: AlertQuote, threshold: Decimal, direction: str
) -> bool:
    return (
        previous is not None
        and previous.date < current.date
        and not is_stale(previous.date, current.date)
        and not on_trigger_side(previous.price, threshold, direction)
        and on_trigger_side(current.price, threshold, direction)
    )
