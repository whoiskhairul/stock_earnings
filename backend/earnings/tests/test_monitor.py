from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TransactionTestCase
from django.utils import timezone

from earnings.models import Company, EarningsWatch, ReleaseCandidate, TelegramAlertLog, WatchStatus
from earnings.services.monitor import monitor_watch_once, process_due_watches
from earnings.services.baseline import initialize_watch_baseline
from earnings.services.scraper import LinkCandidate
from earnings.services.watch_status import sync_watch_statuses


RELEASE_TEXT = """
Acme Corp Reports Q2 Fiscal 2026 Earnings
Total revenue was $2.50 billion.
Non-GAAP diluted EPS was $1.25.
Outlook: The company expects next quarter revenue of $2.7 billion to $2.8 billion.
"""


class MonitorAcceptanceTests(TransactionTestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Acme Corp", ticker="ACME")
        now = timezone.now()
        self.watch = EarningsWatch.objects.create(
            company=self.company,
            press_release_url="https://example.com/press-releases",
            start_at=now - timezone.timedelta(minutes=1),
            end_at=now + timezone.timedelta(minutes=10),
            expected_revenue=Decimal("2400.0000"),
            revenue_unit="million",
            revenue_currency="USD",
            expected_non_gaap_eps=Decimal("1.1000"),
            baseline_urls=["https://example.com/news/old-release"],
        )

    def test_status_sync_marks_due_scheduled_watch_running(self):
        sync_watch_statuses()

        self.watch.refresh_from_db()

        self.assertEqual(self.watch.status, WatchStatus.RUNNING)
        self.assertIsNotNone(self.watch.started_at)

    def test_status_sync_completes_expired_scheduled_watch(self):
        self.watch.end_at = timezone.now() - timezone.timedelta(seconds=1)
        self.watch.save(update_fields=["end_at", "updated_at"])

        sync_watch_statuses()

        self.watch.refresh_from_db()
        self.assertEqual(self.watch.status, WatchStatus.COMPLETED)
        self.assertIsNotNone(self.watch.finished_at)

    @patch("earnings.services.baseline.fetch_listing")
    def test_initialize_watch_baseline_stores_current_urls_on_create(self, fetch_listing_mock):
        fetch_listing_mock.return_value = (
            [
                LinkCandidate("Old Release", "https://example.com/news/old-release"),
                LinkCandidate("Older Release", "https://example.com/news/older-release"),
            ],
            "listing-hash",
            "visible text",
            1024,
        )
        self.watch.baseline_urls = []
        self.watch.save(update_fields=["baseline_urls", "updated_at"])

        ok, error = initialize_watch_baseline(self.watch)

        self.assertTrue(ok)
        self.assertEqual(error, "")
        self.watch.refresh_from_db()
        self.assertEqual(
            self.watch.baseline_urls,
            [
                "https://example.com/news/old-release",
                "https://example.com/news/older-release",
            ],
        )
        self.assertIsNotNone(self.watch.last_checked_at)

    @patch("earnings.services.monitor.verify_with_deepseek", return_value=None)
    @patch("earnings.services.monitor.send_telegram_message", return_value=(True, None))
    @patch("earnings.services.monitor.fetch_release_text", return_value=(RELEASE_TEXT, "hash-new"))
    @patch("earnings.services.monitor.fetch_listing")
    def test_detects_new_release_extracts_numbers_and_alerts(
        self, fetch_listing_mock, _fetch_release_mock, _send_mock, _ai_mock
    ):
        fetch_listing_mock.return_value = (
            [
                LinkCandidate("Old Release", "https://example.com/news/old-release"),
                LinkCandidate(
                    "Acme Corp Reports Q2 Earnings",
                    "https://example.com/news/acme-q2-earnings-2026",
                ),
            ],
            "listing-hash",
        )

        monitor_watch_once(self.watch.id)

        candidate = ReleaseCandidate.objects.get(url="https://example.com/news/acme-q2-earnings-2026")
        self.assertTrue(candidate.is_earnings_release)
        self.assertEqual(candidate.extraction_result.actual_revenue_millions, Decimal("2500.0000"))
        self.assertEqual(candidate.extraction_result.actual_non_gaap_diluted_eps, Decimal("1.2500"))
        self.assertTrue(TelegramAlertLog.objects.filter(alert_type="initial", success=True).exists())

    @patch("earnings.services.monitor.verify_with_deepseek", return_value=None)
    @patch("earnings.services.monitor.send_telegram_message", return_value=(True, None))
    @patch("earnings.services.monitor.fetch_release_text", return_value=(RELEASE_TEXT, "hash-new"))
    @patch("earnings.services.monitor.fetch_listing")
    def test_process_due_watches_handles_overlapping_windows(
        self, fetch_listing_mock, _fetch_release_mock, _send_mock, _ai_mock
    ):
        second = EarningsWatch.objects.create(
            company=self.company,
            press_release_url="https://example.com/press-releases-2",
            start_at=timezone.now() - timezone.timedelta(minutes=1),
            end_at=timezone.now() + timezone.timedelta(minutes=10),
            expected_revenue=Decimal("2.4000"),
            revenue_unit="billion",
            revenue_currency="USD",
            expected_non_gaap_eps=Decimal("1.1000"),
            baseline_urls=["https://example.com/news/old-release-2"],
        )

        def listing_side_effect(url):
            if url.endswith("-2"):
                return (
                    [
                        LinkCandidate("Old Release", "https://example.com/news/old-release-2"),
                        LinkCandidate(
                            "Acme Corp Reports Q2 Earnings",
                            "https://example.com/news/acme-q2-earnings-2026-b",
                        ),
                    ],
                    "listing-hash-2",
                )
            return (
                [
                    LinkCandidate("Old Release", "https://example.com/news/old-release"),
                    LinkCandidate(
                        "Acme Corp Reports Q2 Earnings",
                        "https://example.com/news/acme-q2-earnings-2026-a",
                    ),
                ],
                "listing-hash",
            )

        fetch_listing_mock.side_effect = listing_side_effect

        processed = process_due_watches(max_workers=2)

        self.assertEqual(processed, 2)
        self.assertEqual(ReleaseCandidate.objects.filter(is_earnings_release=True).count(), 2)
        self.assertEqual(TelegramAlertLog.objects.filter(alert_type="initial").count(), 2)
        second.refresh_from_db()
        self.assertEqual(second.status, WatchStatus.RUNNING)

    @patch("earnings.services.monitor.verify_with_deepseek", return_value=None)
    @patch("earnings.services.monitor.send_telegram_message", return_value=(True, None))
    @patch("earnings.services.monitor.fetch_release_text", return_value=(RELEASE_TEXT, "hash-new"))
    @patch("earnings.services.monitor.fetch_listing")
    def test_run_monitors_once_detects_new_release(
        self, fetch_listing_mock, _fetch_release_mock, _send_mock, _ai_mock
    ):
        fetch_listing_mock.return_value = (
            [
                LinkCandidate("Old Release", "https://example.com/news/old-release"),
                LinkCandidate(
                    "Acme Corp Reports Q2 Earnings",
                    "https://example.com/news/acme-q2-earnings-2026",
                ),
            ],
            "listing-hash",
        )
        output = StringIO()

        call_command("run_monitors", "--once", "--workers", "1", stdout=output)

        self.watch.refresh_from_db()
        self.assertEqual(self.watch.status, WatchStatus.RUNNING)
        self.assertIn("Processed 1 active watch(es).", output.getvalue())
        self.assertTrue(
            ReleaseCandidate.objects.filter(
                watch=self.watch,
                url="https://example.com/news/acme-q2-earnings-2026",
                is_earnings_release=True,
            ).exists()
        )
