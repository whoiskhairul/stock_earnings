from rest_framework import serializers

from .models import Company, EarningsWatch, ExtractionResult, ReleaseCandidate, TelegramAlertLog


class CompanySerializer(serializers.ModelSerializer):
    class Meta:
        model = Company
        fields = [
            "id",
            "name",
            "ticker",
            "default_press_release_url",
            "created_at",
            "updated_at",
        ]


class EarningsWatchSerializer(serializers.ModelSerializer):
    company = CompanySerializer(read_only=True)
    company_id = serializers.PrimaryKeyRelatedField(
        queryset=Company.objects.all(), source="company", write_only=True
    )

    class Meta:
        model = EarningsWatch
        fields = [
            "id",
            "company",
            "company_id",
            "press_release_url",
            "start_at",
            "end_at",
            "expected_revenue",
            "revenue_unit",
            "revenue_currency",
            "expected_non_gaap_eps",
            "custom_metric_keywords",
            "poll_interval_seconds",
            "status",
            "last_error",
            "last_checked_at",
            "started_at",
            "finished_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "status",
            "last_error",
            "last_checked_at",
            "started_at",
            "finished_at",
            "created_at",
            "updated_at",
        ]

    def validate(self, attrs):
        start_at = attrs.get("start_at", getattr(self.instance, "start_at", None))
        end_at = attrs.get("end_at", getattr(self.instance, "end_at", None))
        if start_at and end_at and end_at <= start_at:
            raise serializers.ValidationError("end_at must be after start_at.")
        poll_interval = attrs.get("poll_interval_seconds")
        if poll_interval is not None and poll_interval < 1:
            raise serializers.ValidationError("poll_interval_seconds must be at least 1.")
        return attrs


class ExtractionResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExtractionResult
        fields = [
            "id",
            "status",
            "actual_revenue_millions",
            "actual_non_gaap_diluted_eps",
            "guidance_text",
            "custom_metrics",
            "ai_used",
            "confidence",
            "notes",
            "created_at",
            "updated_at",
        ]


class ReleaseCandidateSerializer(serializers.ModelSerializer):
    extraction_result = ExtractionResultSerializer(read_only=True)

    class Meta:
        model = ReleaseCandidate
        fields = [
            "id",
            "title",
            "url",
            "published_at",
            "content_hash",
            "is_earnings_release",
            "status",
            "error",
            "discovered_at",
            "updated_at",
            "extraction_result",
        ]


class TelegramAlertLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = TelegramAlertLog
        fields = ["id", "alert_type", "message", "success", "error", "sent_at"]
