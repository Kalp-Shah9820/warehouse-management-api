from datetime import date
from importlib import import_module

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from warehouse.models import Location, OccupancySnapshot, Pallet, Shuttle


class LocationTests(TestCase):
    def test_migration_creates_the_grid(self):
        expected = {f"{column}{row}" for column in "ABCDE" for row in range(1, 6)}
        self.assertEqual(set(Location.objects.values_list("code", flat=True)), expected)
        for location in Location.objects.all():
            self.assertEqual(location.code, f"{location.column}{location.row}")

    def test_only_a1_is_the_transfer_point(self):
        transfer = Location.objects.filter(kind="TRANSFER").values_list("code", flat=True)
        self.assertEqual(list(transfer), ["A1"])
        self.assertEqual(Location.objects.filter(kind="STORAGE").count(), 24)

    def test_migration_is_idempotent_and_restores_missing_cells(self):
        Location.objects.get(code="C3").delete()
        migration = import_module("warehouse.migrations.0002_locations")
        for _ in range(2):
            migration.create_locations(apps, None)
            self.assertEqual(Location.objects.count(), 25)


class ConstraintTests(TestCase):
    """The database itself must refuse bad data, whatever the code above it does."""

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("worker")
        cls.b2 = Location.objects.get(code="B2")
        cls.c2 = Location.objects.get(code="C2")
        cls.pallet = cls.create_pallet()

    @classmethod
    def create_pallet(cls, **changes):
        values = {
            "pallet_number": "P-1",
            "barcode": "BAR1",
            "product_name": "Bolts",
            "quantity": 1,
            "location": cls.b2,
            "loaded_by": cls.user,
        }
        return Pallet.objects.create(**{**values, **changes})

    def assert_refused(self, rule, create, **values):
        """rule is the name in the error. A pair gives the SQLite and the Postgres name."""
        names = (rule,) if isinstance(rule, str) else rule
        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            create(**values)
        message = str(caught.exception)
        self.assertTrue(any(name in message for name in names), message)

    def test_one_pallet_per_location(self):
        self.assert_refused(
            ("warehouse_pallet.location_id", "pallet_one_per_location"),
            self.create_pallet,
            pallet_number="P-2",
            barcode="BAR2",
        )

    def test_pallet_number_unique_in_stock(self):
        self.assert_refused(
            ("warehouse_pallet.pallet_number", "pallet_number_unique_in_stock"),
            self.create_pallet,
            barcode="BAR2",
            location=self.c2,
        )

    def test_barcode_unique_in_stock(self):
        self.assert_refused(
            ("warehouse_pallet.barcode", "pallet_barcode_unique_in_stock"),
            self.create_pallet,
            pallet_number="P-2",
            location=self.c2,
        )

    def test_everything_reusable_after_unloading(self):
        Pallet.objects.update(status="UNLOADED", location=None)
        self.create_pallet()
        Pallet.objects.update(status="UNLOADED", location=None)
        self.create_pallet()
        self.assertEqual(Pallet.objects.filter(pallet_number="P-1").count(), 3)

    def test_quantity_at_least_one(self):
        self.assert_refused(
            "pallet_quantity_min_1",
            self.create_pallet,
            pallet_number="P-2",
            barcode="BAR2",
            location=self.c2,
            quantity=0,
        )

    def test_stored_pallet_needs_a_location(self):
        self.assert_refused(
            "pallet_status_matches_location",
            self.create_pallet,
            pallet_number="P-2",
            barcode="BAR2",
            location=None,
        )

    def test_unloaded_pallet_has_no_location(self):
        self.assert_refused(
            "pallet_status_matches_location",
            self.create_pallet,
            pallet_number="P-2",
            barcode="BAR2",
            location=self.c2,
            status="UNLOADED",
        )

    def test_unknown_status_refused(self):
        self.assert_refused(
            "pallet_status_matches_location",
            self.create_pallet,
            pallet_number="P-2",
            barcode="BAR2",
            location=self.c2,
            status="LOST",
        )

    def test_user_and_location_in_history_cannot_be_deleted(self):
        for protected in (self.user, self.b2):
            with self.subTest(protected=protected), self.assertRaises(ProtectedError):
                protected.delete()

    def test_location_code_unique(self):
        self.assert_refused(
            ("warehouse_location.code", "warehouse_location_code_key"),
            Location.objects.create,
            code="B2",
            column="B",
            row=2,
            kind="STORAGE",
        )

    def test_shuttle_battery_limits(self):
        for battery in (0, 100):
            Shuttle.objects.create(identifier=f"S-{battery}", battery_percent=battery)
        for battery in (-1, 101):
            with self.subTest(battery=battery):
                # Both the positive-integer check and ours reject -1, so match either.
                self.assert_refused(
                    "battery", Shuttle.objects.create, identifier="S-X", battery_percent=battery
                )

    def test_shuttle_identifier_unique(self):
        Shuttle.objects.create(identifier="S-1", battery_percent=50)
        self.assert_refused(
            ("warehouse_shuttle.identifier", "warehouse_shuttle_identifier_key"),
            Shuttle.objects.create,
            identifier="S-1",
            battery_percent=50,
        )

    def test_snapshot_adds_up_to_capacity(self):
        values = {"date": date(2026, 1, 1), "source": "SAMPLE"}
        self.assert_refused(
            "snapshot_occupied_plus_free_is_capacity",
            OccupancySnapshot.objects.create,
            occupied=10,
            free=15,
            **values,
        )
        snapshot = OccupancySnapshot.objects.create(occupied=10, free=14, **values)
        self.assertEqual(snapshot.capacity, 24)

    def test_one_snapshot_per_day(self):
        values = {"date": date(2026, 1, 1), "source": "SAMPLE", "occupied": 0, "free": 24}
        OccupancySnapshot.objects.create(**values)
        self.assert_refused(
            ("warehouse_occupancysnapshot.date", "warehouse_occupancysnapshot_date_key"),
            OccupancySnapshot.objects.create,
            **values,
        )
