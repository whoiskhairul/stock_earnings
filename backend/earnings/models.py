from django.db import models
from django.utils import timezone
from django.utils.text import slugify


class RevenueUnit(models.TextChoices):
    ACTUAL = "actual", "Actual"
    THOUSAND = "thousand", "Thousand"
    MILLION = "million", "Million"
    BILLION = "billion", "Billion"


class WatchStatus(models.TextChoices):
    SCHEDULED = "scheduled", "Scheduled"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"
    FAILED = "failed", "Failed"


class CandidateStatus(models.TextChoices):
    NEW = "new", "New"
    SKIPPED = "skipped", "Skipped"
    EXTRACTED = "extracted", "Extracted"
    ALERTED = "alerted", "Alerted"
    FAILED = "failed", "Failed"


class ExtractionStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PARTIAL = "partial", "Partial"
    COMPLETE = "complete", "Complete"
    FAILED = "failed", "Failed"


class AlertType(models.TextChoices):
    INITIAL = "initial", "Initial"
    REFINED = "refined", "Refined"
    TEST = "test", "Test"


class Company(models.Model):
    name = models.CharField(max_length=180)
    ticker = models.CharField(max_length=24, blank=True)
    default_press_release_url = models.URLField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "ticker"]
        constraints = [
            models.UniqueConstraint(
                fields=["ticker"],
                condition=~models.Q(ticker=""),
                name="unique_nonempty_company_ticker",
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.ticker})" if self.ticker else self.name


class EarningsWatch(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="watches")
    press_release_url = models.URLField()
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    expected_revenue = models.DecimalField(max_digits=18, decimal_places=4)
    revenue_unit = models.CharField(
        max_length=20, choices=RevenueUnit.choices, default=RevenueUnit.MILLION
    )
    revenue_currency = models.CharField(max_length=8, default="USD")
    expected_non_gaap_eps = models.DecimalField(max_digits=12, decimal_places=4)
    custom_metric_keywords = models.TextField(blank=True)
    poll_interval_seconds = models.PositiveSmallIntegerField(default=2)
    status = models.CharField(
        max_length=16, choices=WatchStatus.choices, default=WatchStatus.SCHEDULED
    )
    baseline_urls = models.JSONField(default=list, blank=True)
    last_error = models.TextField(blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_at", "-created_at"]
        indexes = [
            models.Index(fields=["status", "start_at", "end_at"], name="watch_status_window_idx"),
        ]

    def __str__(self):
        return f"{self.company} {self.start_at:%Y-%m-%d %H:%M}"

    def cancel(self):
        self.status = WatchStatus.CANCELLED
        self.finished_at = timezone.now()
        self.save(update_fields=["status", "finished_at", "updated_at"])


class ReleaseCandidate(models.Model):
    watch = models.ForeignKey(
        EarningsWatch, on_delete=models.CASCADE, related_name="release_candidates"
    )
    title = models.CharField(max_length=500, blank=True)
    url = models.URLField()
    published_at = models.DateTimeField(null=True, blank=True)
    content_hash = models.CharField(max_length=64, blank=True)
    is_earnings_release = models.BooleanField(default=False)
    status = models.CharField(
        max_length=16, choices=CandidateStatus.choices, default=CandidateStatus.NEW
    )
    raw_text = models.TextField(blank=True)
    error = models.TextField(blank=True)
    discovered_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-discovered_at"]
        constraints = [
            models.UniqueConstraint(fields=["watch", "url"], name="unique_candidate_url_per_watch")
        ]
        indexes = [
            models.Index(fields=["watch", "status"], name="candidate_watch_status_idx"),
            models.Index(fields=["content_hash"], name="candidate_content_hash_idx"),
        ]

    def __str__(self):
        return self.title or self.url


class ExtractionResult(models.Model):
    candidate = models.OneToOneField(
        ReleaseCandidate, on_delete=models.CASCADE, related_name="extraction_result"
    )
    status = models.CharField(
        max_length=16, choices=ExtractionStatus.choices, default=ExtractionStatus.PENDING
    )
    actual_revenue_millions = models.DecimalField(
        max_digits=18, decimal_places=4, null=True, blank=True
    )
    actual_non_gaap_diluted_eps = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True
    )
    guidance_text = models.TextField(blank=True)
    custom_metrics = models.JSONField(default=dict, blank=True)
    ai_used = models.BooleanField(default=False)
    confidence = models.FloatField(default=0.0)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def has_core_numbers(self):
        return (
            self.actual_revenue_millions is not None
            and self.actual_non_gaap_diluted_eps is not None
        )


class TelegramAlertLog(models.Model):
    watch = models.ForeignKey(
        EarningsWatch,
        on_delete=models.CASCADE,
        related_name="alerts",
        null=True,
        blank=True,
    )
    candidate = models.ForeignKey(
        ReleaseCandidate,
        on_delete=models.CASCADE,
        related_name="alerts",
        null=True,
        blank=True,
    )
    extraction_result = models.ForeignKey(
        ExtractionResult,
        on_delete=models.CASCADE,
        related_name="alerts",
        null=True,
        blank=True,
    )
    alert_type = models.CharField(max_length=16, choices=AlertType.choices)
    message = models.TextField()
    success = models.BooleanField(default=False)
    error = models.TextField(blank=True)
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-sent_at"]


class AppSetting(models.Model):
    key = models.CharField(max_length=80, unique=True)
    value = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.key


class MockPressRelease(models.Model):
    title = models.CharField(max_length=240)
    slug = models.SlugField(max_length=260, unique=True, blank=True)
    summary = models.TextField(blank=True)
    content = models.TextField()
    is_published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_at", "-created_at"]

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.title)[:220] or "press-release"
            candidate = base_slug
            index = 2
            while MockPressRelease.objects.filter(slug=candidate).exclude(pk=self.pk).exists():
                candidate = f"{base_slug}-{index}"
                index += 1
            self.slug = candidate
        if self.is_published and not self.published_at:
            self.published_at = timezone.now()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title
