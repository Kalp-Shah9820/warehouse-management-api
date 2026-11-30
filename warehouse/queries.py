"""Read-only figures for the dashboard."""
from datetime import timedelta

from django.utils import timezone

from warehouse.models import STORAGE_CAPACITY, OccupancySnapshot, Pallet

HISTORY_DAYS = 7
# A past day without a snapshot: nothing changed, so it repeats the day before.
CARRIED = "CARRIED"


def count_occupied():
    return Pallet.objects.filter(status=Pallet.Status.STORED).count()


def occupancy_history(occupied_now):
    """Occupancy for the last 7 days in UTC, oldest first. The last day is today."""
    today = timezone.localdate()
    first_day = today - timedelta(days=HISTORY_DAYS - 1)

    snapshots = {
        snapshot.date: snapshot
        for snapshot in OccupancySnapshot.objects.filter(date__gte=first_day, date__lt=today)
    }
    # Where to start if the first day has no snapshot. With no earlier snapshot at all,
    # nothing was ever loaded.
    earlier = OccupancySnapshot.objects.filter(date__lt=first_day).order_by("-date").first()
    occupied = earlier.occupied if earlier else 0

    history = []
    for offset in range(HISTORY_DAYS - 1):
        day = first_day + timedelta(days=offset)
        source = CARRIED
        if day in snapshots:
            occupied = snapshots[day].occupied
            source = snapshots[day].source
        history.append(history_row(day, occupied, source))
    history.append(history_row(today, occupied_now, OccupancySnapshot.Source.RECORDED.value))
    return history


def history_row(day, occupied, source):
    return {
        "date": day,
        "occupied": occupied,
        "free": STORAGE_CAPACITY - occupied,
        "source": source,
    }
