"""Everything that changes warehouse data goes through this module."""
from django.utils import timezone

from warehouse.models import (
    COLUMNS,
    ROWS,
    STORAGE_CAPACITY,
    TRANSFER_CODE,
    Location,
    OccupancySnapshot,
    Pallet,
)


def ensure_locations():
    """Create any of the 25 grid locations that are missing."""
    for column in COLUMNS:
        for row in ROWS:
            code = f"{column}{row}"
            kind = Location.Kind.TRANSFER if code == TRANSFER_CODE else Location.Kind.STORAGE
            Location.objects.get_or_create(
                code=code, defaults={"column": column, "row": row, "kind": kind}
            )


def record_today_snapshot():
    """Save today's occupancy, counted from the pallets in stock."""
    occupied = Pallet.objects.filter(status=Pallet.Status.STORED).count()
    snapshot, _ = OccupancySnapshot.objects.update_or_create(
        date=timezone.localdate(),
        defaults={
            "occupied": occupied,
            "free": STORAGE_CAPACITY - occupied,
            "capacity": STORAGE_CAPACITY,
            "source": OccupancySnapshot.Source.RECORDED,
        },
    )
    return snapshot
