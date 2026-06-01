from django.utils import timezone

from earnings.models import EarningsWatch, WatchStatus


def sync_watch_statuses(now=None):
    """Keep watch window status in step with the clock."""
    now = now or timezone.now()

    completed = EarningsWatch.objects.filter(
        status__in=[WatchStatus.SCHEDULED, WatchStatus.RUNNING],
        end_at__lt=now,
    ).update(status=WatchStatus.COMPLETED, finished_at=now, updated_at=now)

    due_scheduled = EarningsWatch.objects.filter(
        status=WatchStatus.SCHEDULED,
        start_at__lte=now,
        end_at__gte=now,
    )
    already_started = due_scheduled.filter(started_at__isnull=False).update(
        status=WatchStatus.RUNNING,
        updated_at=now,
    )
    newly_started = due_scheduled.filter(started_at__isnull=True).update(
        status=WatchStatus.RUNNING,
        started_at=now,
        updated_at=now,
    )

    return {
        "completed": completed,
        "running": already_started + newly_started,
    }
