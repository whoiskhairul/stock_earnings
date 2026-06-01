from decimal import Decimal
import os

import requests
from django.utils import timezone

from .normalization import (
    compare_values,
    format_decimal,
    format_signed,
    revenue_from_millions,
)


def send_telegram_message(message):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False, "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required."

    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": message, "disable_web_page_preview": True},
            timeout=5,
        )
        if not response.ok:
            return False, telegram_error_message(response)
        return True, None
    except Exception as exc:
        return False, sanitize_telegram_error(str(exc), token)


def telegram_error_message(response):
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    description = payload.get("description") or response.text or response.reason
    return f"Telegram API error {response.status_code}: {description}"


def sanitize_telegram_error(error, token):
    if token:
        return error.replace(token, "[redacted]")
    return error


def build_alert_message(watch, candidate, result, alert_type="initial"):
    company = watch.company
    title = f"{company.name} ({company.ticker})" if company.ticker else company.name
    label = "EARNINGS ALERT" if alert_type == "initial" else "EARNINGS UPDATE"
    lines = [
        f"{label}: {title}",
        f"Detected: {timezone.localtime(candidate.discovered_at):%Y-%m-%d %H:%M:%S}",
    ]

    revenue_actual_unit = revenue_from_millions(
        result.actual_revenue_millions, watch.revenue_unit
    )
    revenue_compare = compare_values(revenue_actual_unit, watch.expected_revenue)
    lines.append(
        "Revenue: "
        f"{revenue_compare['emoji']} "
        f"Actual {watch.revenue_currency} {format_decimal(revenue_actual_unit, 2)} {watch.revenue_unit} "
        f"vs Expected {watch.revenue_currency} {format_decimal(watch.expected_revenue, 2)} {watch.revenue_unit} "
        f"| Delta {format_signed(revenue_compare['delta'], 2)} "
        f"| {format_signed(revenue_compare['percent_delta'], 2)}%"
    )

    eps_compare = compare_values(result.actual_non_gaap_diluted_eps, watch.expected_non_gaap_eps)
    lines.append(
        "Non-GAAP diluted EPS: "
        f"{eps_compare['emoji']} "
        f"Actual {format_decimal(result.actual_non_gaap_diluted_eps, 2)} "
        f"vs Expected {format_decimal(watch.expected_non_gaap_eps, 2)} "
        f"| Delta {format_signed(eps_compare['delta'], 2)} "
        f"| {format_signed(eps_compare['percent_delta'], 2)}%"
    )

    if alert_type == "refined":
        if result.guidance_text:
            lines.append(f"Guidance: {result.guidance_text[:900]}")
        for metric, value in (result.custom_metrics or {}).items():
            lines.append(f"{metric}: {value}")

    lines.append(f"Release: {candidate.url}")
    return "\n".join(lines)
