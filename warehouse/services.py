"""Everything that changes warehouse data goes through this module."""
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from warehouse.exceptions import (
    DuplicateBarcode,
    DuplicatePallet,
    LocationEmpty,
    LocationOccupied,
    PalletMismatch,
    TransferPoint,
)
from warehouse.models import (
    COLUMNS,
    ROWS,
    STORAGE_CAPACITY,
    TRANSFER_CODE,
    Location,
    OccupancySnapshot,
    Pallet,
    Shuttle,
    StockMovement,
)

# How each database names a broken unique rule: Postgres by constraint, SQLite by column.
UNIQUE_RULES = [
    ("pallet_one_per_location", "warehouse_pallet.location_id", LocationOccupied),
    ("pallet_number_unique_in_stock", "warehouse_pallet.pallet_number", DuplicatePallet),
    ("pallet_barcode_unique_in_stock", "warehouse_pallet.barcode", DuplicateBarcode),
]


# --- Stock operations ---------------------------------------------------------


def load_pallet(user, data):
    """Create a pallet at A1 and store it. data is the validated LoadSerializer data."""
    try:
        # Everything is saved together, or nothing is.
        with transaction.atomic():
            location = lock_storage_location(data["location_code"])
            check_can_load(location, data["pallet_number"], data["barcode"])
            now = timezone.now()
            pallet = Pallet.objects.create(
                pallet_number=data["pallet_number"],
                barcode=data["barcode"],
                product_name=data["product_name"],
                quantity=data["quantity"],
                location=location,
                loaded_at=now,
                loaded_by=user,
            )
            record_operation(pallet, StockMovement.Type.LOAD, location, user, now)
    except IntegrityError as error:
        # Another request got in between the check and the save, and the database refused
        # the second one. Answer as if the check had seen it.
        conflict = conflict_from(error)
        if conflict is None:
            raise
        raise conflict from error
    return pallet


@transaction.atomic
def unload_pallet(user, location_code, expected_number=None):
    """Return the pallet at a storage location to A1 and take it out of stock.

    expected_number is the pallet the user saw and confirmed. If another user has replaced it
    in the meantime, the operation is refused instead of removing the wrong pallet.
    """
    location = lock_storage_location(location_code)
    pallet = Pallet.objects.filter(location=location).first()
    if pallet is None:
        raise LocationEmpty()
    if expected_number is not None and pallet.pallet_number != expected_number:
        raise PalletMismatch()
    now = timezone.now()
    pallet.status = Pallet.Status.UNLOADED
    pallet.location = None
    pallet.unloaded_at = now
    pallet.unloaded_by = user
    pallet.save(update_fields=["status", "location", "unloaded_at", "unloaded_by"])
    record_operation(pallet, StockMovement.Type.UNLOAD, location, user, now)
    return pallet


def lock_storage_location(code):
    """Return the location, locked until the transaction ends.

    A second request for the same cell waits here and then sees the new state. SQLite ignores
    select_for_update: there the whole transaction already holds the write lock (settings.py).
    """
    location = Location.objects.select_for_update().filter(code=code).first()
    if location is None:
        raise ValidationError({"location_code": ["This location does not exist."]})
    if location.kind == Location.Kind.TRANSFER:
        raise TransferPoint()
    return location


def check_can_load(location, pallet_number, barcode):
    if Pallet.objects.filter(location=location).exists():
        raise LocationOccupied()
    stored = Pallet.objects.filter(status=Pallet.Status.STORED)
    if stored.filter(pallet_number=pallet_number).exists():
        raise DuplicatePallet()
    if stored.filter(barcode=barcode).exists():
        raise DuplicateBarcode()


def conflict_from(error):
    """Return the stock error for a broken unique rule, or None if it was something else."""
    message = str(error)
    for postgres_name, sqlite_name, conflict in UNIQUE_RULES:
        if postgres_name in message or sqlite_name in message:
            return conflict()
    return None


def record_operation(pallet, movement_type, location, user, now):
    """Save what every operation has in common: movement, shuttle time, daily snapshot."""
    transfer = Location.objects.get(code=TRANSFER_CODE)
    is_load = movement_type == StockMovement.Type.LOAD
    StockMovement.objects.create(
        pallet=pallet,
        type=movement_type,
        from_location=transfer if is_load else location,
        to_location=location if is_load else transfer,
        performed_by=user,
        created_at=now,
    )
    # Update the shuttle before counting. The update locks its row, so on Postgres a second
    # operation waits here and then counts the first one's pallet too. In the other order,
    # both could miss each other's pallet and save a wrong count.
    Shuttle.objects.update(last_operation_at=now, updated_at=now)
    record_today_snapshot()


# --- Occupancy and grid -------------------------------------------------------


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


def ensure_locations():
    """Create any of the 25 grid locations that are missing."""
    for column in COLUMNS:
        for row in ROWS:
            code = f"{column}{row}"
            kind = Location.Kind.TRANSFER if code == TRANSFER_CODE else Location.Kind.STORAGE
            Location.objects.get_or_create(
                code=code, defaults={"column": column, "row": row, "kind": kind}
            )
