from django.contrib import admin

from .models import (
    AppSetting,
    Company,
    EarningsWatch,
    ExtractionResult,
    ReleaseCandidate,
    TelegramAlertLog,
)
from .services.baseline import initialize_watch_baseline
from .services.watch_status import sync_watch_statuses


class ReleaseCandidateInline(admin.TabularInline):
    model = ReleaseCandidate
    extra = 0
    fields = (
        "title",
        "url",
        "status",
        "is_earnings_release",
        "discovered_at",
        "updated_at",
        "error",
    )
    readonly_fields = fields
    can_delete = False
    show_change_link = True


class TelegramAlertInline(admin.TabularInline):
    model = TelegramAlertLog
    extra = 0
    fields = ("alert_type", "success", "sent_at", "candidate", "error")
    readonly_fields = fields
    can_delete = False
    show_change_link = True


class ExtractionResultInline(admin.StackedInline):
    model = ExtractionResult
    extra = 0
    fields = (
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
    )
    readonly_fields = fields
    can_delete = False


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "ticker", "default_press_release_url", "watch_count", "created_at")
    search_fields = ("name", "ticker")
    readonly_fields = ("created_at", "updated_at")

    @admin.display(description="Watches")
    def watch_count(self, obj):
        return obj.watches.count()


@admin.register(EarningsWatch)
class EarningsWatchAdmin(admin.ModelAdmin):
    list_display = (
        "company",
        "status",
        "start_at",
        "end_at",
        "poll_interval_seconds",
        "last_checked_at",
        "started_at",
        "finished_at",
    )
    list_filter = ("status", "revenue_unit")
    search_fields = ("company__name", "company__ticker", "press_release_url")
    readonly_fields = (
        "status",
        "baseline_urls",
        "last_error",
        "last_checked_at",
        "started_at",
        "finished_at",
        "created_at",
        "updated_at",
    )
    list_select_related = ("company",)
    inlines = (ReleaseCandidateInline, TelegramAlertInline)

    def get_queryset(self, request):
        sync_watch_statuses()
        return super().get_queryset(request)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            initialize_watch_baseline(obj)


@admin.register(ReleaseCandidate)
class ReleaseCandidateAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "watch",
        "status",
        "is_earnings_release",
        "discovered_at",
        "updated_at",
    )
    list_filter = ("status", "is_earnings_release")
    search_fields = ("title", "url")
    readonly_fields = (
        "content_hash",
        "raw_text",
        "error",
        "discovered_at",
        "updated_at",
    )
    list_select_related = ("watch", "watch__company")
    inlines = (ExtractionResultInline, TelegramAlertInline)


@admin.register(ExtractionResult)
class ExtractionResultAdmin(admin.ModelAdmin):
    list_display = (
        "candidate",
        "status",
        "actual_revenue_millions",
        "actual_non_gaap_diluted_eps",
        "ai_used",
        "confidence",
    )
    list_filter = ("status", "ai_used")
    search_fields = ("candidate__title", "candidate__url", "candidate__watch__company__name")
    readonly_fields = ("created_at", "updated_at")
    list_select_related = ("candidate", "candidate__watch", "candidate__watch__company")


@admin.register(TelegramAlertLog)
class TelegramAlertLogAdmin(admin.ModelAdmin):
    list_display = ("watch", "candidate", "alert_type", "success", "sent_at")
    list_filter = ("alert_type", "success")
    search_fields = ("watch__company__name", "candidate__title", "message", "error")
    readonly_fields = ("sent_at",)
    list_select_related = ("watch", "watch__company", "candidate", "extraction_result")


@admin.register(AppSetting)
class AppSettingAdmin(admin.ModelAdmin):
    list_display = ("key", "value", "updated_at")
    search_fields = ("key", "value")
    readonly_fields = ("updated_at",)
