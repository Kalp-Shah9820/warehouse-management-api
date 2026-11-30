from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from accounts.tests.helpers import client_for, create_user
from warehouse import services
from warehouse.exceptions import DuplicateBarcode, DuplicatePallet, LocationOccupied
from warehouse.models import OccupancySnapshot, Pallet, Shuttle, StockMovement
from warehouse.tests.helpers import create_shuttle, load, load_data

LOAD = "/api/operations/load/"
UNLOAD = "/api/operations/unload/"


class OperationTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = create_user("tech", "TECHNICIAN")
        cls.shuttle = create_shuttle()

    def setUp(self):
        self.client = client_for(self.user)

    def state(self):
        """Everything an operation may change. A refused operation must leave it alone."""
        return [
            list(model.objects.order_by("id").values())
            for model in (Pallet, StockMovement, OccupancySnapshot, Shuttle)
        ]

    def assert_refused(self, response, status, code, field, state_before):
        self.assertEqual(response.status_code, status, response.data)
        error = response.data["error"]
        self.assertEqual(error["code"], code)
        self.assertEqual(list(error["fields"]), [field])
        self.assertEqual(self.state(), state_before)


class LoadTests(OperationTestCase):
    def load(self, **changes):
        return self.client.post(LOAD, load_data(**changes))

    def assert_load_refused(self, status, code, field, **changes):
        before = self.state()
        self.assert_refused(self.load(**changes), status, code, field, before)

    def test_load(self):
        data = load_data(location_code="C4", quantity=40, product_name="Bearings")
        response = self.client.post(LOAD, data)
        self.assertEqual(response.status_code, 201)

        pallet = Pallet.objects.get()
        self.assertEqual(pallet.pallet_number, data["pallet_number"])
        self.assertEqual(pallet.barcode, data["barcode"])
        self.assertEqual(pallet.product_name, "Bearings")
        self.assertEqual(pallet.quantity, 40)
        self.assertEqual(pallet.status, "STORED")
        self.assertEqual(pallet.location.code, "C4")
        self.assertEqual(pallet.loaded_by, self.user)

        self.assertEqual(response.data["location"], "C4")
        self.assertEqual(response.data["loaded_by"], "tech")
        self.assertIsNone(response.data["unloaded_by"])

    def test_records_a_movement_from_a1(self):
        self.load(location_code="C4")
        movement = StockMovement.objects.get()
        self.assertEqual(movement.type, "LOAD")
        self.assertEqual(movement.from_location.code, "A1")
        self.assertEqual(movement.to_location.code, "C4")
        self.assertEqual(movement.performed_by, self.user)
        self.assertEqual(movement.pallet, Pallet.objects.get())

    def test_updates_the_shuttle_time_only(self):
        self.load()
        shuttle = Shuttle.objects.get()
        self.assertEqual(shuttle.last_operation_at, Pallet.objects.get().loaded_at)
        self.assertEqual(shuttle.updated_at, shuttle.last_operation_at)
        self.assertEqual((shuttle.status, shuttle.battery_percent), ("IDLE", 87))

    def test_updates_todays_snapshot(self):
        for count, code in enumerate(("B2", "C2", "D2"), start=1):
            self.load(location_code=code)
            snapshot = OccupancySnapshot.objects.get()
            self.assertEqual(snapshot.date, timezone.localdate())
            self.assertEqual((snapshot.occupied, snapshot.free), (count, 24 - count))
            self.assertEqual(snapshot.source, "RECORDED")

    def test_replaces_a_sample_snapshot_for_today(self):
        OccupancySnapshot.objects.create(
            date=timezone.localdate(), occupied=20, free=4, source="SAMPLE"
        )
        self.load()
        snapshot = OccupancySnapshot.objects.get()
        self.assertEqual((snapshot.occupied, snapshot.source), (1, "RECORDED"))

    def test_text_is_trimmed_and_upper_cased(self):
        response = self.load(
            pallet_number="  p-77a ",
            barcode=" abc123 ",
            product_name="  Mixed Case  ",
            location_code=" b2 ",
        )
        self.assertEqual(response.status_code, 201)
        pallet = Pallet.objects.get()
        self.assertEqual(
            (pallet.pallet_number, pallet.barcode, pallet.product_name, pallet.location.code),
            ("P-77A", "ABC123", "Mixed Case", "B2"),
        )

    def test_limits_accepted(self):
        accepted = [
            {"pallet_number": "ABC", "location_code": "B2"},
            {"pallet_number": "A" * 32, "location_code": "C2"},
            {"barcode": "AB12", "location_code": "D2"},
            {"barcode": "1" * 64, "location_code": "E2"},
            {"product_name": "x", "location_code": "B3"},
            {"product_name": "x" * 120, "location_code": "C3"},
            {"quantity": 1, "location_code": "D3"},
            {"quantity": 100000, "location_code": "E3"},
        ]
        for changes in accepted:
            with self.subTest(changes):
                self.assertEqual(self.load(**changes).status_code, 201)

    def test_invalid_values(self):
        invalid = {
            "pallet_number": ["", "AB", "A" * 33, "P_1", "P 1", "É-12", "ßßß", None],
            "barcode": ["", "ABC", "1" * 65, "AB-12", "AB 12", "ßßßß", None],
            "product_name": ["", "   ", "x" * 121, None],
            "quantity": [0, -1, 100001, 1.5, "many", "", None, True],
            "location_code": ["", "Z9", "B6", "B0", "B22", None],
        }
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assert_load_refused(400, "VALIDATION_ERROR", field, **{field: value})

    def test_missing_fields_all_reported(self):
        response = self.client.post(LOAD, {})
        self.assertEqual(
            set(response.data["error"]["fields"]),
            {"pallet_number", "barcode", "product_name", "quantity", "location_code"},
        )

    def test_transfer_point_refused(self):
        self.assert_load_refused(400, "TRANSFER_POINT", "location_code", location_code="A1")

    def test_occupied_location_refused(self):
        load(self.user, "B2")
        self.assert_load_refused(409, "LOCATION_OCCUPIED", "location_code", location_code="B2")

    def test_same_load_sent_twice_reports_the_location(self):
        # A double click: the cell, the number and the barcode are all taken.
        data = load_data()
        self.client.post(LOAD, data)
        before = self.state()
        response = self.client.post(LOAD, data)
        self.assert_refused(response, 409, "LOCATION_OCCUPIED", "location_code", before)

    def test_pallet_number_in_stock_refused(self):
        load(self.user, "B2", pallet_number="P-100")
        for number in ("P-100", "p-100 "):
            with self.subTest(number):
                self.assert_load_refused(
                    409,
                    "DUPLICATE_PALLET",
                    "pallet_number",
                    location_code="C2",
                    pallet_number=number,
                )

    def test_barcode_in_stock_refused(self):
        load(self.user, "B2", barcode="BAR100")
        self.assert_load_refused(
            409, "DUPLICATE_BARCODE", "barcode", location_code="C2", barcode="bar100"
        )

    def test_all_24_cells_can_be_filled(self):
        codes = [f"{column}{row}" for column in "ABCDE" for row in range(1, 6)]
        codes.remove("A1")
        for code in codes:
            self.assertEqual(self.load(location_code=code).status_code, 201)
        snapshot = OccupancySnapshot.objects.get()
        self.assertEqual((snapshot.occupied, snapshot.free), (24, 0))
        self.assert_load_refused(409, "LOCATION_OCCUPIED", "location_code", location_code="E5")

    def test_nothing_saved_if_a_later_step_fails(self):
        before = self.state()
        with (
            patch("warehouse.services.record_today_snapshot", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            load(self.user, "B2")
        self.assertEqual(self.state(), before)

    def test_works_without_a_shuttle_row(self):
        Shuttle.objects.all().delete()
        self.assertEqual(self.load().status_code, 201)


class UnloadTests(OperationTestCase):
    def unload(self, code="B2", **extra):
        return self.client.post(UNLOAD, {"location_code": code, **extra})

    def test_unload(self):
        other = create_user("other", "ADMIN")
        pallet = load(other, "B2")
        response = self.unload()
        self.assertEqual(response.status_code, 200)

        pallet.refresh_from_db()
        self.assertEqual(pallet.status, "UNLOADED")
        self.assertIsNone(pallet.location)
        self.assertEqual(pallet.loaded_by, other)
        self.assertEqual(pallet.unloaded_by, self.user)
        self.assertGreaterEqual(pallet.unloaded_at, pallet.loaded_at)

        self.assertEqual(response.data["pallet_number"], pallet.pallet_number)
        self.assertEqual(response.data["status"], "UNLOADED")
        self.assertIsNone(response.data["location"])

    def test_records_a_movement_to_a1(self):
        load(self.user, "B2")
        self.unload()
        movement = StockMovement.objects.get(type="UNLOAD")
        self.assertEqual(movement.from_location.code, "B2")
        self.assertEqual(movement.to_location.code, "A1")
        self.assertEqual(movement.performed_by, self.user)
        # History is kept.
        self.assertTrue(StockMovement.objects.filter(type="LOAD").exists())

    def test_updates_shuttle_and_snapshot(self):
        load(self.user, "B2")
        load(self.user, "C2")
        self.unload()
        pallet = Pallet.objects.get(status="UNLOADED")
        self.assertEqual(Shuttle.objects.get().last_operation_at, pallet.unloaded_at)
        snapshot = OccupancySnapshot.objects.get()
        self.assertEqual((snapshot.occupied, snapshot.free), (1, 23))

    def test_only_the_chosen_location_changes(self):
        load(self.user, "B2")
        kept = load(self.user, "C2")
        self.unload("B2")
        kept.refresh_from_db()
        self.assertEqual((kept.status, kept.location.code), ("STORED", "C2"))

    def test_location_code_normalised(self):
        load(self.user, "B2")
        self.assertEqual(self.unload(" b2 ").status_code, 200)

    def test_number_barcode_and_cell_reusable_after_unloading(self):
        same = {"pallet_number": "P-1", "barcode": "BAR1"}
        for _ in range(3):
            self.assertEqual(self.client.post(LOAD, load_data(**same)).status_code, 201)
            self.assertEqual(self.unload().status_code, 200)
        self.assertEqual(Pallet.objects.filter(pallet_number="P-1").count(), 3)
        self.assertEqual(StockMovement.objects.count(), 6)

    def assert_unload_refused(self, code, status, error, field="location_code", **extra):
        before = self.state()
        self.assert_refused(self.unload(code, **extra), status, error, field, before)

    def test_expected_pallet_unloaded(self):
        for number in ("P-1", " p-1 "):
            with self.subTest(number):
                load(self.user, "B2", pallet_number="P-1")
                self.assertEqual(self.unload(pallet_number=number).status_code, 200)

    def test_replaced_pallet_is_not_unloaded(self):
        # The user opens the dialog for P-1. Meanwhile someone swaps it for P-2.
        load(self.user, "B2", pallet_number="P-1")
        services.unload_pallet(self.user, "B2")
        load(self.user, "B2", pallet_number="P-2")
        self.assert_unload_refused(
            "B2", 409, "PALLET_MISMATCH", "pallet_number", pallet_number="P-1"
        )

    def test_expected_pallet_already_gone(self):
        self.assert_unload_refused("B2", 409, "LOCATION_EMPTY", pallet_number="P-1")

    def test_invalid_expected_pallet_is_not_ignored(self):
        load(self.user, "B2")
        for number in ("", "  ", "AB", "P_1", None):
            with self.subTest(number=number):
                self.assert_unload_refused(
                    "B2", 400, "VALIDATION_ERROR", "pallet_number", pallet_number=number
                )

    def test_empty_location_refused(self):
        self.assert_unload_refused("B2", 409, "LOCATION_EMPTY")

    def test_second_unload_refused(self):
        load(self.user, "B2")
        self.unload()
        self.assert_unload_refused("B2", 409, "LOCATION_EMPTY")

    def test_transfer_point_refused(self):
        self.assert_unload_refused("A1", 400, "TRANSFER_POINT")

    def test_invalid_location(self):
        for code in ("", "Z9", None):
            with self.subTest(code=code):
                self.assert_unload_refused(code, 400, "VALIDATION_ERROR")

    def test_nothing_saved_if_a_later_step_fails(self):
        load(self.user, "B2")
        before = self.state()
        with (
            patch("warehouse.services.record_today_snapshot", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            services.unload_pallet(self.user, "B2")
        self.assertEqual(self.state(), before)


class HistoryIsNotRewrittenTests(OperationTestCase):
    def test_operations_only_touch_todays_snapshot(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        OccupancySnapshot.objects.create(date=yesterday, occupied=9, free=15, source="SAMPLE")
        load(self.user, "B2")
        services.unload_pallet(self.user, "B2")
        snapshot = OccupancySnapshot.objects.get(date=yesterday)
        self.assertEqual((snapshot.occupied, snapshot.source), (9, "SAMPLE"))


class LostRaceTests(OperationTestCase):
    """What happens if another request saves between our check and our save.

    Skipping the check reproduces that moment, so the database has to refuse.
    """

    def assert_database_refusal(self, status, code, field, **changes):
        before = self.state()
        with patch("warehouse.services.check_can_load"):
            response = self.client.post(LOAD, load_data(**changes))
        self.assert_refused(response, status, code, field, before)

    def test_location_taken(self):
        load(self.user, "B2")
        self.assert_database_refusal(409, "LOCATION_OCCUPIED", "location_code")

    def test_pallet_number_taken(self):
        load(self.user, "B2", pallet_number="P-1")
        self.assert_database_refusal(
            409, "DUPLICATE_PALLET", "pallet_number", location_code="C2", pallet_number="P-1"
        )

    def test_barcode_taken(self):
        load(self.user, "B2", barcode="BAR1")
        self.assert_database_refusal(
            409, "DUPLICATE_BARCODE", "barcode", location_code="C2", barcode="BAR1"
        )

    def test_other_integrity_errors_are_not_hidden(self):
        with (
            patch("warehouse.services.check_can_load"),
            self.assertRaisesMessage(IntegrityError, "pallet_quantity_min_1"),
        ):
            load(self.user, "B2", quantity=0)


class ConflictFromTests(SimpleTestCase):
    def test_both_databases(self):
        postgres = 'duplicate key value violates unique constraint "{}"'
        cases = [
            (postgres.format("pallet_one_per_location"), LocationOccupied),
            (postgres.format("pallet_number_unique_in_stock"), DuplicatePallet),
            (postgres.format("pallet_barcode_unique_in_stock"), DuplicateBarcode),
            ("UNIQUE constraint failed: warehouse_pallet.location_id", LocationOccupied),
            ("UNIQUE constraint failed: warehouse_pallet.pallet_number", DuplicatePallet),
            ("UNIQUE constraint failed: warehouse_pallet.barcode", DuplicateBarcode),
        ]
        for message, expected in cases:
            with self.subTest(message):
                conflict = services.conflict_from(IntegrityError(message))
                self.assertIsInstance(conflict, expected)

    def test_anything_else(self):
        self.assertIsNone(services.conflict_from(IntegrityError("FOREIGN KEY constraint failed")))
