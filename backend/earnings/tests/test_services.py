from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from earnings.services.classifier import classify_release
from earnings.services.extractor import AIExtractionPayload, deterministic_extract
from earnings.services.normalization import (
    compare_values,
    normalize_revenue_to_millions,
    parse_decimal,
)
from earnings.services.scraper import (
    canonicalize_url,
    extract_links,
    fetch_release_text,
    local_aether_links,
    page_to_text,
)


class NormalizationTests(SimpleTestCase):
    def test_revenue_units_normalize_to_millions(self):
        self.assertEqual(normalize_revenue_to_millions("2.5", "billion"), Decimal("2500.0000"))
        self.assertEqual(normalize_revenue_to_millions("750", "million"), Decimal("750.0000"))

    def test_parenthetical_negative_eps(self):
        self.assertEqual(parse_decimal("($0.42)"), Decimal("-0.42"))

    def test_negative_eps_beat_math(self):
        result = compare_values(Decimal("-0.50"), Decimal("-0.70"))
        self.assertEqual(result["direction"], "beat")
        self.assertEqual(result["delta"], Decimal("0.2000"))


class ClassifierTests(SimpleTestCase):
    def test_detects_earnings_release(self):
        classification = classify_release(
            title="Acme Reports Q2 Fiscal 2026 Earnings",
            url="https://example.com/news/q2-2026-results",
        )
        self.assertTrue(classification.is_earnings_release)

    def test_skips_low_signal_dividend_release(self):
        classification = classify_release(
            title="Acme Declares Quarterly Dividend",
            url="https://example.com/news/dividend",
        )
        self.assertFalse(classification.is_earnings_release)


class ExtractionTests(SimpleTestCase):
    def test_deterministic_extracts_revenue_eps_and_guidance(self):
        text = """
        Acme Corp Reports Q2 Fiscal 2026 Earnings.
        Total revenue was $2.50 billion, up 12% year over year.
        Non-GAAP diluted EPS was $1.25.
        Outlook: The company expects next quarter revenue of $2.7 billion to $2.8 billion.
        """
        payload = deterministic_extract(text)
        self.assertEqual(payload.actual_revenue_millions, Decimal("2500.0000"))
        self.assertEqual(payload.actual_non_gaap_diluted_eps, Decimal("1.25"))
        self.assertIn("expects next quarter revenue", payload.guidance_text)

    def test_ai_payload_validates_json_schema(self):
        payload = AIExtractionPayload.model_validate_json(
            """
            {
              "actual_revenue_millions": 2500,
              "actual_non_gaap_diluted_eps": 1.25,
              "guidance_text": "Next quarter revenue of $2.7B to $2.8B.",
              "custom_metrics": {"gross margin": "72%"},
              "confidence": 1.4,
              "notes": "ok"
            }
            """
        )
        self.assertEqual(payload.confidence, 1.0)
        self.assertEqual(payload.custom_metrics["gross margin"], "72%")


class ScraperFixtureTests(SimpleTestCase):
    def test_extract_links_from_press_release_listing_fixture(self):
        fixture = Path(__file__).parent / "fixtures" / "listing.html"
        html = fixture.read_text(encoding="utf-8")
        links = extract_links("https://example.com/press-releases", html)
        self.assertEqual(len(links), 2)
        self.assertEqual(links[0].url, "https://example.com/news/acme-q2-earnings-2026")

    def test_page_to_text_preserves_visible_content(self):
        html = "<html><body><script>ignore()</script><h1>Revenue</h1><p>$2.5 billion</p></body></html>"
        self.assertIn("Revenue", page_to_text(html))

    def test_extract_links_preserves_spa_hash_routes(self):
        html = """
        <html><body>
          <a href="#/news/acme-q2-earnings-2026">Acme Q2</a>
          <a href="/news/old-release?utm_source=email&id=12#section">Old</a>
        </body></html>
        """
        links = extract_links("http://localhost:5100/#/?category=tech", html)

        self.assertEqual(links[0].url, "http://localhost:5100/#/news/acme-q2-earnings-2026")
        self.assertEqual(links[1].url, "http://localhost:5100/news/old-release?id=12")

    def test_extract_links_reads_json_ld_articles(self):
        html = """
        <html><head>
          <script type="application/ld+json">
          {
            "@type": "NewsArticle",
            "headline": "Acme Reports Q2 Earnings",
            "url": "/press/acme-q2",
            "datePublished": "2026-06-01T12:34:00Z"
          }
          </script>
        </head><body></body></html>
        """
        links = extract_links("https://example.com/news", html)

        self.assertEqual(links[0].url, "https://example.com/press/acme-q2")
        self.assertEqual(links[0].source, "json-ld")
        self.assertEqual(links[0].published_at.isoformat(), "2026-06-01T12:34:00+00:00")

    def test_canonicalize_url_drops_tracking_params(self):
        url = canonicalize_url(
            "https://example.com/releases/",
            "/news/q2?utm_campaign=x&fbclid=abc&id=7#top",
        )

        self.assertEqual(url, "https://example.com/news/q2?id=7")

    @patch("earnings.services.scraper.requests.get")
    def test_local_aether_api_links_follow_selected_category(self, get_mock):
        response = Mock()
        response.json.return_value = [
            {"id": "1", "title": "Design Post", "category": "design"},
            {"id": "2", "title": "Tech Earnings Post", "category": "tech"},
        ]
        response.raise_for_status.return_value = None
        get_mock.return_value = response

        links = local_aether_links("http://localhost:5100/#/?category=tech")

        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].source, "local-aether-api")
        self.assertEqual(links[0].title, "Tech Earnings Post")
        self.assertEqual(links[0].url, "http://localhost:5100/#/post/2")

    @patch("earnings.services.scraper.requests.get")
    def test_fetch_release_text_reads_local_aether_api_post_body(self, get_mock):
        response = Mock()
        response.json.return_value = [
            {
                "id": "2",
                "title": "Acme Reports Q2 Earnings",
                "category": "tech",
                "date": "Jun 1, 2026",
                "excerpt": "Quick summary",
                "content": "Total revenue was $2.50 billion. Non-GAAP diluted EPS was $1.25.",
            }
        ]
        response.raise_for_status.return_value = None
        get_mock.return_value = response

        text, _content_hash = fetch_release_text("http://localhost:5100/#/post/2")

        self.assertIn("Acme Reports Q2 Earnings", text)
        self.assertIn("Total revenue was $2.50 billion", text)
