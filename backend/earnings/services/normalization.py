from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re


REVENUE_UNIT_TO_MILLIONS = {
    "actual": Decimal("0.000001"),
    "thousand": Decimal("0.001"),
    "million": Decimal("1"),
    "millions": Decimal("1"),
    "m": Decimal("1"),
    "billion": Decimal("1000"),
    "billions": Decimal("1000"),
    "b": Decimal("1000"),
    "bn": Decimal("1000"),
}


def parse_decimal(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    is_parenthetical_negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    text = re.sub(r"[$€£,\s]", "", text)
    try:
        parsed = Decimal(text)
    except InvalidOperation:
        return None
    return -parsed if is_parenthetical_negative else parsed


def normalize_revenue_to_millions(value, unit):
    parsed = parse_decimal(value)
    if parsed is None:
        return None
    multiplier = REVENUE_UNIT_TO_MILLIONS.get((unit or "million").lower(), Decimal("1"))
    return (parsed * multiplier).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def revenue_from_millions(value, unit):
    parsed = parse_decimal(value)
    if parsed is None:
        return None
    multiplier = REVENUE_UNIT_TO_MILLIONS.get((unit or "million").lower(), Decimal("1"))
    if multiplier == 0:
        return parsed
    return (parsed / multiplier).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def compare_values(actual, expected):
    actual_dec = parse_decimal(actual)
    expected_dec = parse_decimal(expected)
    if actual_dec is None or expected_dec is None:
        return {
            "direction": "unknown",
            "delta": None,
            "percent_delta": None,
            "emoji": "",
        }

    delta = actual_dec - expected_dec
    if expected_dec == 0:
        percent_delta = None
    else:
        percent_delta = (delta / abs(expected_dec) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    direction = "inline"
    if delta > 0:
        direction = "beat"
    elif delta < 0:
        direction = "miss"

    return {
        "direction": direction,
        "delta": delta.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
        "percent_delta": percent_delta,
        "emoji": "🟢" if direction == "beat" else "🔴" if direction == "miss" else "⚪",
    }


def format_decimal(value, places=2):
    parsed = parse_decimal(value)
    if parsed is None:
        return "n/a"
    quant = Decimal("1") if places == 0 else Decimal("0." + ("0" * (places - 1)) + "1")
    return f"{parsed.quantize(quant, rounding=ROUND_HALF_UP):,}"


def format_signed(value, places=2):
    parsed = parse_decimal(value)
    if parsed is None:
        return "n/a"
    sign = "+" if parsed > 0 else ""
    return f"{sign}{format_decimal(parsed, places)}"
