from django.utils import timezone

from .scraper import fetch_listing


def initialize_watch_baseline(watch):
    try:
        payload = fetch_listing(watch.press_release_url, include_debug=True)
        links = payload[0]
        watch.baseline_urls = list(dict.fromkeys(link.url for link in links))[-500:]
        watch.last_checked_at = timezone.now()
        watch.last_error = ""
        watch.save(
            update_fields=[
                "baseline_urls",
                "last_checked_at",
                "last_error",
                "updated_at",
            ]
        )
        return True, ""
    except Exception as exc:
        watch.last_error = f"Initial baseline failed: {exc}"
        watch.save(update_fields=["last_error", "updated_at"])
        return False, str(exc)
