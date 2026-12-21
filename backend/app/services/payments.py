"""Mock payment gateway: deterministic, idempotency handled by the caller (checkout service)."""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..schemas import PaymentIn

DECLINE_CARDS = {
    "4000000000000002": "Your card was declined",
    "4000000000009995": "Insufficient funds",
    "4000000000000069": "Your card has expired",
    "4000000000000127": "Incorrect CVC",
}


@dataclass
class GatewayResult:
    ok: bool
    transaction_ref: str
    method: str
    reason: str | None = None


def luhn_valid(number: str) -> bool:
    total, flip = 0, False
    for ch in reversed(number):
        d = int(ch)
        if flip:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        flip = not flip
    return total % 10 == 0


def _expired(expiry: str) -> bool:
    month, year = expiry.split("/")
    y, m = 2000 + int(year), int(month)
    today = date.today()
    return (y, m) < (today.year, today.month)


async def charge(data: PaymentIn, amount: Decimal, currency: str) -> GatewayResult:
    await asyncio.sleep(0.15)  # simulated network latency
    ref = f"TXN-{uuid.uuid4().hex[:12].upper()}"
    if amount <= 0:
        return GatewayResult(False, ref, data.method, "Invalid amount")

    if data.method == "CARD":
        number = (data.card_number or "").replace(" ", "")
        label = f"CARD ****{number[-4:]}"
        if not luhn_valid(number):
            return GatewayResult(False, ref, label, "Invalid card number")
        if _expired(data.card_expiry or "01/00"):
            return GatewayResult(False, ref, label, "Your card has expired")
        if number in DECLINE_CARDS:
            return GatewayResult(False, ref, label, DECLINE_CARDS[number])
        return GatewayResult(True, ref, label)

    provider = data.wallet_provider or ""
    label = f"WALLET {provider}"
    if provider in {"ESEWA", "KHALTI"} and currency != "NPR":
        return GatewayResult(False, ref, label, f"{provider.title()} only supports NPR payments")
    if "fail" in (data.wallet_id or "").lower():
        return GatewayResult(False, ref, label, "Wallet balance is insufficient")
    return GatewayResult(True, ref, label)
