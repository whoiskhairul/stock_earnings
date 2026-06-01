from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from xml.sax.saxutils import escape

from .models import (
    AlertType,
    Company,
    EarningsWatch,
    MockPressRelease,
    TelegramAlertLog,
    WatchStatus,
)
from .serializers import (
    CompanySerializer,
    EarningsWatchSerializer,
    ReleaseCandidateSerializer,
    TelegramAlertLogSerializer,
)
from .services.telegram import send_telegram_message
from .services.baseline import initialize_watch_baseline
from .services.watch_status import sync_watch_statuses


class CompanyViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    queryset = Company.objects.all()
    serializer_class = CompanySerializer


class EarningsWatchViewSet(
    mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet
):
    queryset = EarningsWatch.objects.select_related("company").all()
    serializer_class = EarningsWatchSerializer

    def get_queryset(self):
        sync_watch_statuses()
        return super().get_queryset()

    def perform_create(self, serializer):
        watch = serializer.save()
        initialize_watch_baseline(watch)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        watch = self.get_object()
        if watch.status not in [WatchStatus.COMPLETED, WatchStatus.CANCELLED]:
            watch.cancel()
        return Response(self.get_serializer(watch).data)

    @action(detail=True, methods=["get"])
    def results(self, request, pk=None):
        watch = self.get_object()
        candidates = (
            watch.release_candidates.select_related("extraction_result")
            .prefetch_related("alerts")
            .all()
        )
        alerts = watch.alerts.all()
        return Response(
            {
                "watch": self.get_serializer(watch).data,
                "candidates": ReleaseCandidateSerializer(candidates, many=True).data,
                "alerts": TelegramAlertLogSerializer(alerts, many=True).data,
            }
        )


class TestTelegramView(APIView):
    def post(self, request):
        message = "Earnings Release Monitor test message."
        success, error = send_telegram_message(message)
        log = TelegramAlertLog.objects.create(
            watch=EarningsWatch.objects.order_by("-created_at").first()
            if EarningsWatch.objects.exists()
            else None,
            alert_type=AlertType.TEST,
            message=message,
            success=success,
            error=error or "",
        )
        return Response(
            {
                "success": success,
                "error": error,
                "log": TelegramAlertLogSerializer(log).data,
            },
            status=status.HTTP_200_OK if success else status.HTTP_400_BAD_REQUEST,
        )


def mock_press_home(request):
    if request.method == "POST":
        title = (request.POST.get("title") or "").strip()
        summary = (request.POST.get("summary") or "").strip()
        content = (request.POST.get("content") or "").strip()
        publish_now = request.POST.get("publish_now") == "on"

        if not title or not content:
            context = {
                "error": "Title and content are required.",
                "listing_url": request.build_absolute_uri(reverse("mock-press-listing")),
                "latest_api_url": request.build_absolute_uri(reverse("mock-press-latest-api")),
                "form_values": {"title": title, "summary": summary, "content": content},
                "published_releases": MockPressRelease.objects.filter(is_published=True)[:10],
            }
            return render(request, "earnings/mock_press_home.html", context, status=400)

        release = MockPressRelease.objects.create(
            title=title,
            summary=summary,
            content=content,
            is_published=publish_now,
            published_at=timezone.now() if publish_now else None,
        )
        return redirect(
            f"{reverse('mock-press-home')}?created=1&published={1 if release.is_published else 0}"
        )

    context = {
        "created": request.GET.get("created") == "1",
        "published": request.GET.get("published") == "1",
        "listing_url": request.build_absolute_uri(reverse("mock-press-listing")),
        "latest_api_url": request.build_absolute_uri(reverse("mock-press-latest-api")),
        "form_values": {"title": "", "summary": "", "content": ""},
        "published_releases": MockPressRelease.objects.filter(is_published=True)[:10],
    }
    return render(request, "earnings/mock_press_home.html", context)


def mock_press_listing(request):
    releases = MockPressRelease.objects.filter(is_published=True).exclude(published_at=None)[:50]
    return render(request, "earnings/mock_press_listing.html", {"releases": releases})


def mock_press_detail(request, slug):
    release = get_object_or_404(MockPressRelease, slug=slug, is_published=True)
    return render(request, "earnings/mock_press_detail.html", {"release": release})


def mock_press_feed(request):
    releases = MockPressRelease.objects.filter(is_published=True).exclude(published_at=None)[:30]
    xml_items = []
    for release in releases:
        url = request.build_absolute_uri(
            reverse("mock-press-detail", kwargs={"slug": release.slug})
        )
        xml_items.append(
            f"""
    <item>
      <title>{escape(release.title)}</title>
      <link>{url}</link>
      <guid isPermaLink="true">{url}</guid>
      <pubDate>{release.published_at.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>
      <description>{escape(release.summary or release.title)}</description>
    </item>"""
        )

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Mock Press Releases</title>
    <link>{request.build_absolute_uri(reverse("mock-press-listing"))}</link>
    <description>Mock publisher feed for earnings monitor testing.</description>
    {''.join(xml_items)}
  </channel>
</rss>
"""
    return HttpResponse(xml, content_type="application/rss+xml; charset=utf-8")


class MockPressLatestAPIView(APIView):
    def get(self, request):
        release = (
            MockPressRelease.objects.filter(is_published=True)
            .exclude(published_at=None)
            .order_by("-published_at")
            .first()
        )
        if not release:
            return Response({"latest": None, "count": 0})

        return Response(
            {
                "latest": {
                    "id": release.id,
                    "title": release.title,
                    "slug": release.slug,
                    "summary": release.summary,
                    "published_at": release.published_at.isoformat(),
                    "url": request.build_absolute_uri(
                        reverse("mock-press-detail", kwargs={"slug": release.slug})
                    ),
                },
                "count": MockPressRelease.objects.filter(is_published=True).count(),
            }
        )
