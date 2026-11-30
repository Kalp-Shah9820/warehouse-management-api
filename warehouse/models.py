from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

# The fixed warehouse grid. A1 is the transfer point, the other 24 cells store pallets.
COLUMNS = "ABCDE"
ROWS = range(1, 6)
TRANSFER_CODE = "A1"
STORAGE_CAPACITY = 24


class Location(models.Model):
    class Kind(models.TextChoices):
        TRANSFER = "TRANSFER", "Transfer point"
        STORAGE = "STORAGE", "Storage"

    code = models.CharField(max_length=2, unique=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=10, choices=Kind.choices)

    class Meta:
        ordering = ["row", "column"]

    def __str__(self):
        return self.code


class Pallet(models.Model):
    class Status(models.TextChoices):
        STORED = "STORED", "Stored"
        UNLOADED = "UNLOADED", "Unloaded"

    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STORED)
    # PROTECT: a location or user that appears in stock history cannot be deleted.
    location = models.ForeignKey(
        Location, null=True, blank=True, on_delete=models.PROTECT, related_name="pallets"
    )
    loaded_at = models.DateTimeField(default=timezone.now)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    unloaded_at = models.DateTimeField(null=True, blank=True)
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        ordering = ["-loaded_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["location"],
                condition=Q(location__isnull=False),
                name="pallet_one_per_location",
            ),
            # Only among stored pallets, so a number can be used again after unloading.
            models.UniqueConstraint(
                fields=["pallet_number"],
                condition=Q(status="STORED"),
                name="pallet_number_unique_in_stock",
            ),
            models.UniqueConstraint(
                fields=["barcode"],
                condition=Q(status="STORED"),
                name="pallet_barcode_unique_in_stock",
            ),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="pallet_quantity_min_1"),
            models.CheckConstraint(
                condition=Q(status="STORED", location__isnull=False)
                | Q(status="UNLOADED", location__isnull=True),
                name="pallet_status_matches_location",
            ),
        ]

    def __str__(self):
        return self.pallet_number


class StockMovement(models.Model):
    """History of loads and unloads. Rows are only ever added."""

    class Type(models.TextChoices):
        LOAD = "LOAD", "Load"
        UNLOAD = "UNLOAD", "Unload"

    pallet = models.ForeignKey(Pallet, on_delete=models.PROTECT, related_name="movements")
    type = models.CharField(max_length=10, choices=Type.choices)
    from_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    to_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.type} {self.pallet}"


class Shuttle(models.Model):
    class Status(models.TextChoices):
        IDLE = "IDLE", "Idle"
        BUSY = "BUSY", "Busy"
        CHARGING = "CHARGING", "Charging"
        MAINTENANCE = "MAINTENANCE", "Maintenance"
        OFFLINE = "OFFLINE", "Offline"

    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IDLE)
    battery_percent = models.PositiveSmallIntegerField()
    last_operation_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(battery_percent__gte=0, battery_percent__lte=100),
                name="shuttle_battery_0_to_100",
            ),
        ]

    def __str__(self):
        return self.identifier


class OccupancySnapshot(models.Model):
    """Occupancy at the end of one UTC day."""

    class Source(models.TextChoices):
        SAMPLE = "SAMPLE", "Sample"  # invented by seed_demo
        RECORDED = "RECORDED", "Recorded"  # counted from real stock

    date = models.DateField(unique=True)
    occupied = models.PositiveSmallIntegerField()
    free = models.PositiveSmallIntegerField()
    capacity = models.PositiveSmallIntegerField(default=STORAGE_CAPACITY)
    source = models.CharField(max_length=10, choices=Source.choices)

    class Meta:
        ordering = ["date"]
        constraints = [
            models.CheckConstraint(
                condition=Q(capacity=F("occupied") + F("free")),
                name="snapshot_occupied_plus_free_is_capacity",
            ),
        ]

    def __str__(self):
        return f"{self.date}: {self.occupied}/{self.capacity}"
