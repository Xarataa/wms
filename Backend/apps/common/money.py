"""Money helpers. Doc 02 §5.1, doc 01 §"Prices, discounts, and VAT".

Money is `DecimalField(max_digits=14, decimal_places=4)` everywhere, because 1C
sends unit prices such as `150.0000`. Floating point never touches a currency
value, and DRF renders every amount as a string
(`COERCE_DECIMAL_TO_STRING = True`) so JavaScript cannot quietly turn `240.00`
into a float.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings

QUANT = Decimal("0.0001")  # the four decimal places the columns carry
CENT = Decimal("0.01")  # what a report prints

ZERO = Decimal("0")


def to_amount(value: str | int | Decimal | None) -> Decimal:
    """Parse an amount from a 1C payload into the stored scale.

    1C sends amounts as JSON strings (`"150.0000"`). A float would already have
    lost precision by the time it reaches here, so it is refused rather than
    silently rounded.
    """
    if value is None:
        return ZERO
    if isinstance(value, float):
        raise TypeError("Money must not arrive as a float; 1C sends quoted decimals.")
    return Decimal(str(value)).quantize(QUANT, rounding=ROUND_HALF_UP)


def vat_rate() -> Decimal:
    return Decimal(settings.VAT_RATE)


def vat_of(gross_inclusive: Decimal) -> Decimal:
    """The VAT contained in a VAT-inclusive amount (BR-43).

    the client's documents print `სულ: 350.00` with `მათ შორის დღგ: 53.39` — the total
    already includes VAT, and the report shows the contained portion separately
    rather than adding tax on top.
    """
    rate = vat_rate()
    return (gross_inclusive * rate / (Decimal(1) + rate)).quantize(
        CENT, rounding=ROUND_HALF_UP
    )


def to_cents(value: Decimal) -> Decimal:
    """Round to two decimals for display and export."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)
