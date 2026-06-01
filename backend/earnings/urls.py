from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    CompanyViewSet,
    EarningsWatchViewSet,
    MockPressLatestAPIView,
    TestTelegramView,
    mock_press_detail,
    mock_press_feed,
    mock_press_home,
    mock_press_listing,
)


router = DefaultRouter()
router.register("companies", CompanyViewSet, basename="company")
router.register("earnings-watches", EarningsWatchViewSet, basename="earnings-watch")

urlpatterns = [
    path("", include(router.urls)),
    path("settings/test-telegram", TestTelegramView.as_view(), name="test-telegram"),
    path("mock-press/", mock_press_home, name="mock-press-home"),
    path("mock-press/releases/", mock_press_listing, name="mock-press-listing"),
    path("mock-press/releases/feed.xml", mock_press_feed, name="mock-press-feed"),
    path("mock-press/releases/<slug:slug>/", mock_press_detail, name="mock-press-detail"),
    path("mock-press/api/latest", MockPressLatestAPIView.as_view(), name="mock-press-latest-api"),
]
