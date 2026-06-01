from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
import os
import time

from django.db import OperationalError, connection, transaction, close_old_connections
from django.utils import timezone

from earnings.models import (
    AlertType,
    CandidateStatus,
    EarningsWatch,
    ExtractionResult,
    ExtractionStatus,
    ReleaseCandidate,
    TelegramAlertLog,
    WatchStatus,
)

from .classifier import classify_release
from .extractor import deterministic_extract, merge_extractions, verify_with_deepseek
from .scraper import fetch_listing, fetch_release_text
from .telegram import build_alert_message, send_telegram_message
from .watch_status import sync_watch_statuses


MONITOR_LOG_TEXT_LIMIT = int(os.getenv("MONITOR_LOG_TEXT_LIMIT", "4000"))
MONITOR_LOG_LINK_LIMIT = int(os.getenv("MONITOR_LOG_LINK_LIMIT", "25"))


def enable_sqlite_wal():
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=20000;")


def due_watch_ids(now=None):
    now = now or timezone.now()
    rows = (
        EarningsWatch.objects.filter(
            status__in=[WatchStatus.SCHEDULED, WatchStatus.RUNNING],
            start_at__lte=now,
            end_at__gte=now,
        )
        .values("id", "last_checked_at", "poll_interval_seconds")
    )
    return [
        row["id"]
        for row in rows
        if row["last_checked_at"] is None
        or (now - row["last_checked_at"]).total_seconds() >= row["poll_interval_seconds"]
    ]


def complete_expired_watches(now=None):
    return sync_watch_statuses(now)["completed"]


def process_due_watches(max_workers=8):
    enable_sqlite_wal()
    now = timezone.now()
    sync_watch_statuses(now)
    ids = due_watch_ids(now)
    if not ids:
        return 0

    processed = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(monitor_watch_once, watch_id) for watch_id in ids]
        for future in as_completed(futures):
            future.result()
            processed += 1
    return processed


def monitor_log(message):
    timestamp = timezone.localtime(timezone.now()).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] {message}", flush=True)


def monitor_log_block(title, value, limit=MONITOR_LOG_TEXT_LIMIT):
    text = (value or "").strip()
    if limit > 0 and len(text) > limit:
        text = f"{text[:limit]}\n... [truncated {len(value) - limit} chars]"
    if not text:
        text = "[empty]"
    monitor_log(f"{title}:\n{text}")


def monitor_log_links(links):
    if not links:
        monitor_log("Listing links: [none]")
        return
    rows = [
        f"{index}. {link.title or '[no title]'} -> {link.url}"
        for index, link in enumerate(links[:MONITOR_LOG_LINK_LIMIT], start=1)
    ]
    if len(links) > MONITOR_LOG_LINK_LIMIT:
        rows.append(f"... [{len(links) - MONITOR_LOG_LINK_LIMIT} more link(s)]")
    monitor_log("Listing links:\n" + "\n".join(rows))


def monitor_watch_once(watch_id):
    close_old_connections()

    try:
        watch = db_retry(lambda: EarningsWatch.objects.select_related("company").get(id=watch_id))
        now = timezone.now()

        if watch.status == WatchStatus.CANCELLED:
            return
        if now > watch.end_at:
            mark_watch_completed(watch)
            return

        monitor_log(
            "Polling watch "
            f"id={watch.id} company={watch.company} status={watch.status} "
            f"url={watch.press_release_url}"
        )
        try:
            listing_payload = fetch_listing(watch.press_release_url, include_debug=True)
        except TypeError as exc:
            if "include_debug" not in str(exc):
                raise
            listing_payload = fetch_listing(watch.press_release_url)
        links, listing_hash = listing_payload[:2]
        listing_text = listing_payload[2] if len(listing_payload) > 2 else ""
        html_length = listing_payload[3] if len(listing_payload) > 3 else None
        baseline = set(watch.baseline_urls or [])
        if baseline:
            new_links = [link for link in links if link.url not in baseline]
        else:
            new_links = first_run_candidate_links(watch, links)
        current_urls = [link.url for link in links]
        ensure_watch_running(watch, current_urls)
        monitor_log(
            "Fetched listing "
            f"watch_id={watch.id} hash={listing_hash} "
            f"html_chars={html_length if html_length is not None else 'unknown'} "
            f"text_chars={len(listing_text)} links={len(links)} "
            f"baseline={len(baseline)} new_links={len(new_links)}"
        )
        monitor_log_block("Listing visible text", listing_text)
        monitor_log_links(links)
        for link in new_links[:10]:
            process_new_link(watch, link)

        def update_baseline():
            with transaction.atomic():
                locked = EarningsWatch.objects.select_for_update().get(id=watch.id)
                merged = list(dict.fromkeys([*(locked.baseline_urls or []), *current_urls]))
                locked.baseline_urls = merged[-500:]
                locked.last_checked_at = timezone.now()
                locked.last_error = ""
                locked.save(update_fields=["baseline_urls", "last_checked_at", "last_error", "updated_at"])

        db_retry(update_baseline)
    except Exception as exc:
        monitor_log(f"Polling failed watch_id={watch_id}: {exc}")
        db_retry(
            lambda: EarningsWatch.objects.filter(id=watch_id).update(
                last_error=str(exc), last_checked_at=timezone.now()
            )
        )
    finally:
        close_old_connections()


def first_run_candidate_links(watch, links):
    created_floor = watch.created_at - timedelta(minutes=10)
    dated_links = [
        link
        for link in links
        if link.published_at and link.published_at >= created_floor
    ]
    if dated_links:
        monitor_log(
            f"First poll has no baseline; using {len(dated_links)} dated link(s) "
            f"published after {created_floor.isoformat()}."
        )
        return dated_links

    high_signal_links = []
    for link in links[:10]:
        classification = classify_release(link.title, link.url, company=watch.company)
        if classification.score >= 4:
            high_signal_links.append(link)
    if high_signal_links:
        monitor_log(
            "First poll has no baseline and no usable dates; "
            f"processing {len(high_signal_links[:3])} high-signal candidate(s)."
        )
    return high_signal_links[:3]


def db_retry(operation, attempts=8):
    delay = 0.04
    last_error = None
    for _ in range(attempts):
        try:
            return operation()
        except OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            last_error = exc
            close_old_connections()
            time.sleep(delay)
            delay = min(delay * 1.8, 0.5)
    raise last_error


def ensure_watch_running(watch, current_urls):
    if watch.status == WatchStatus.RUNNING and watch.baseline_urls:
        return
    def operation():
        with transaction.atomic():
            locked = EarningsWatch.objects.select_for_update().get(id=watch.id)
            if locked.status == WatchStatus.SCHEDULED:
                locked.status = WatchStatus.RUNNING
                locked.started_at = timezone.now()
            if not locked.baseline_urls:
                locked.baseline_urls = current_urls[-500:]
            locked.last_checked_at = timezone.now()
            locked.save(
                update_fields=[
                    "status",
                    "started_at",
                    "baseline_urls",
                    "last_checked_at",
                    "updated_at",
                ]
            )
            return locked

    locked = db_retry(operation)
    watch.status = locked.status
    watch.started_at = locked.started_at
    watch.baseline_urls = locked.baseline_urls


def process_new_link(watch, link):
    title_classification = classify_release(link.title, link.url, company=watch.company)
    monitor_log(
        "New link candidate "
        f"watch_id={watch.id} score={title_classification.score} "
        f"is_earnings={title_classification.is_earnings_release} "
        f"reason={title_classification.reason} "
        f"published_at={link.published_at.isoformat() if link.published_at else 'unknown'} "
        f"source={link.source} "
        f"title={link.title!r} url={link.url}"
    )
    candidate, created = db_retry(
        lambda: ReleaseCandidate.objects.get_or_create(
            watch=watch,
            url=link.url,
            defaults={
                "title": link.title,
                "is_earnings_release": title_classification.is_earnings_release,
                "published_at": link.published_at,
            },
        )
    )
    if not created and link.published_at and not candidate.published_at:
        candidate.published_at = link.published_at
        db_retry(lambda: candidate.save(update_fields=["published_at", "updated_at"]))
    if not created and candidate.status in [
        CandidateStatus.EXTRACTED,
        CandidateStatus.ALERTED,
        CandidateStatus.SKIPPED,
    ]:
        return

    should_fetch = title_classification.score >= 1
    if not should_fetch:
        monitor_log(f"Skipping low-signal candidate watch_id={watch.id} url={link.url}")
        candidate.status = CandidateStatus.SKIPPED
        candidate.error = title_classification.reason
        db_retry(lambda: candidate.save(update_fields=["status", "error", "updated_at"]))
        return

    try:
        raw_text, content_hash = fetch_release_text(link.url)
        monitor_log(
            f"Fetched release candidate_id={candidate.id} hash={content_hash} "
            f"text_chars={len(raw_text)} url={link.url}"
        )
        monitor_log_block("Release visible text", raw_text)
        content_classification = classify_release(
            link.title, link.url, raw_text, company=watch.company
        )
        monitor_log(
            "Release classification "
            f"candidate_id={candidate.id} score={content_classification.score} "
            f"is_earnings={content_classification.is_earnings_release} "
            f"reason={content_classification.reason}"
        )
        candidate.raw_text = raw_text[:120000]
        candidate.content_hash = content_hash
        candidate.is_earnings_release = content_classification.is_earnings_release
        if not content_classification.is_earnings_release:
            monitor_log(f"Skipping non-earnings release candidate_id={candidate.id}")
            candidate.status = CandidateStatus.SKIPPED
            candidate.error = content_classification.reason
            db_retry(candidate.save)
            return
        candidate.status = CandidateStatus.EXTRACTED
        candidate.error = ""
        db_retry(candidate.save)
        extract_and_alert(watch, candidate, raw_text)
    except Exception as exc:
        monitor_log(f"Candidate processing failed watch_id={watch.id} url={link.url}: {exc}")
        candidate.status = CandidateStatus.FAILED
        candidate.error = str(exc)
        db_retry(lambda: candidate.save(update_fields=["status", "error", "updated_at"]))


def extract_and_alert(watch, candidate, raw_text):
    deterministic = deterministic_extract(raw_text, watch.custom_metric_keywords)
    result = save_extraction(candidate, deterministic)

    sent_initial = False
    if result.has_core_numbers:
        send_alert_for_result(watch, candidate, result, AlertType.INITIAL)
        sent_initial = True

    ai_payload = verify_with_deepseek(raw_text, deterministic, watch.custom_metric_keywords)
    merged = merge_extractions(deterministic, ai_payload)
    result = save_extraction(candidate, merged)

    if result.has_core_numbers and not sent_initial:
        send_alert_for_result(watch, candidate, result, AlertType.INITIAL)
        sent_initial = True

    has_refined_details = bool(result.guidance_text or result.custom_metrics)
    if sent_initial and has_refined_details:
        send_alert_for_result(watch, candidate, result, AlertType.REFINED)

    candidate.status = CandidateStatus.ALERTED if sent_initial else CandidateStatus.EXTRACTED
    db_retry(lambda: candidate.save(update_fields=["status", "updated_at"]))


def save_extraction(candidate, payload):
    status = ExtractionStatus.COMPLETE if payload.has_core_numbers else ExtractionStatus.PARTIAL
    result, _created = db_retry(
        lambda: ExtractionResult.objects.update_or_create(
            candidate=candidate,
            defaults={
                "status": status,
                "actual_revenue_millions": payload.actual_revenue_millions,
                "actual_non_gaap_diluted_eps": payload.actual_non_gaap_diluted_eps,
                "guidance_text": payload.guidance_text,
                "custom_metrics": payload.custom_metrics,
                "ai_used": payload.ai_used,
                "confidence": payload.confidence,
                "notes": payload.notes,
            },
        )
    )
    return result


def send_alert_for_result(watch, candidate, result, alert_type):
    message = build_alert_message(watch, candidate, result, alert_type=alert_type)
    success, error = send_telegram_message(message)
    db_retry(
        lambda: TelegramAlertLog.objects.create(
            watch=watch,
            candidate=candidate,
            extraction_result=result,
            alert_type=alert_type,
            message=message,
            success=success,
            error=error or "",
        )
    )


def mark_watch_completed(watch):
    db_retry(
        lambda: EarningsWatch.objects.filter(id=watch.id).update(
            status=WatchStatus.COMPLETED, finished_at=timezone.now()
        )
    )
