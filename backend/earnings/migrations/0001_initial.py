from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="AppSetting",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("key", models.CharField(max_length=80, unique=True)),
                ("value", models.TextField(blank=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name="Company",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180)),
                ("ticker", models.CharField(blank=True, max_length=24)),
                ("default_press_release_url", models.URLField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["name", "ticker"]},
        ),
        migrations.CreateModel(
            name="EarningsWatch",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("press_release_url", models.URLField()),
                ("start_at", models.DateTimeField()),
                ("end_at", models.DateTimeField()),
                ("expected_revenue", models.DecimalField(decimal_places=4, max_digits=18)),
                ("revenue_unit", models.CharField(choices=[("actual", "Actual"), ("thousand", "Thousand"), ("million", "Million"), ("billion", "Billion")], default="million", max_length=20)),
                ("revenue_currency", models.CharField(default="USD", max_length=8)),
                ("expected_non_gaap_eps", models.DecimalField(decimal_places=4, max_digits=12)),
                ("custom_metric_keywords", models.TextField(blank=True)),
                ("poll_interval_seconds", models.PositiveSmallIntegerField(default=2)),
                ("status", models.CharField(choices=[("scheduled", "Scheduled"), ("running", "Running"), ("completed", "Completed"), ("cancelled", "Cancelled"), ("failed", "Failed")], default="scheduled", max_length=16)),
                ("baseline_urls", models.JSONField(blank=True, default=list)),
                ("last_error", models.TextField(blank=True)),
                ("last_checked_at", models.DateTimeField(blank=True, null=True)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("finished_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="watches", to="earnings.company")),
            ],
            options={"ordering": ["-start_at", "-created_at"]},
        ),
        migrations.CreateModel(
            name="ReleaseCandidate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(blank=True, max_length=500)),
                ("url", models.URLField()),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("content_hash", models.CharField(blank=True, max_length=64)),
                ("is_earnings_release", models.BooleanField(default=False)),
                ("status", models.CharField(choices=[("new", "New"), ("skipped", "Skipped"), ("extracted", "Extracted"), ("alerted", "Alerted"), ("failed", "Failed")], default="new", max_length=16)),
                ("raw_text", models.TextField(blank=True)),
                ("error", models.TextField(blank=True)),
                ("discovered_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("watch", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="release_candidates", to="earnings.earningswatch")),
            ],
            options={"ordering": ["-discovered_at"]},
        ),
        migrations.CreateModel(
            name="ExtractionResult",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("status", models.CharField(choices=[("pending", "Pending"), ("partial", "Partial"), ("complete", "Complete"), ("failed", "Failed")], default="pending", max_length=16)),
                ("actual_revenue_millions", models.DecimalField(blank=True, decimal_places=4, max_digits=18, null=True)),
                ("actual_non_gaap_diluted_eps", models.DecimalField(blank=True, decimal_places=4, max_digits=12, null=True)),
                ("guidance_text", models.TextField(blank=True)),
                ("custom_metrics", models.JSONField(blank=True, default=dict)),
                ("ai_used", models.BooleanField(default=False)),
                ("confidence", models.FloatField(default=0.0)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("candidate", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="extraction_result", to="earnings.releasecandidate")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="TelegramAlertLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("alert_type", models.CharField(choices=[("initial", "Initial"), ("refined", "Refined"), ("test", "Test")], max_length=16)),
                ("message", models.TextField()),
                ("success", models.BooleanField(default=False)),
                ("error", models.TextField(blank=True)),
                ("sent_at", models.DateTimeField(auto_now_add=True)),
                ("candidate", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="alerts", to="earnings.releasecandidate")),
                ("extraction_result", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="alerts", to="earnings.extractionresult")),
                ("watch", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="alerts", to="earnings.earningswatch")),
            ],
            options={"ordering": ["-sent_at"]},
        ),
        migrations.AddIndex(
            model_name="earningswatch",
            index=models.Index(fields=["status", "start_at", "end_at"], name="watch_status_window_idx"),
        ),
        migrations.AddIndex(
            model_name="releasecandidate",
            index=models.Index(fields=["watch", "status"], name="candidate_watch_status_idx"),
        ),
        migrations.AddIndex(
            model_name="releasecandidate",
            index=models.Index(fields=["content_hash"], name="candidate_content_hash_idx"),
        ),
        migrations.AddConstraint(
            model_name="company",
            constraint=models.UniqueConstraint(condition=~models.Q(ticker=""), fields=("ticker",), name="unique_nonempty_company_ticker"),
        ),
        migrations.AddConstraint(
            model_name="releasecandidate",
            constraint=models.UniqueConstraint(fields=("watch", "url"), name="unique_candidate_url_per_watch"),
        ),
    ]
