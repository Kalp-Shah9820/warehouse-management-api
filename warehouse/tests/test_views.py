from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from accounts.tests.helpers import client_for, create_user
from warehouse import services
from warehouse.models import OccupancySnapshot, Shuttle
from warehouse.tests.helpers import create_shuttle, load


class ViewTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = create_user("boss", "ADMIN")
        cls.shuttle = create_shuttle()

    def setUp(self):
        self.client = client_for(self.user)

    def get(self, url, **params):
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, 200, response.data)
        # What the UI receives, with dates as text.
        return response.json()


class LocationTests(ViewTestCase):
    def test_list_has_every_cell_in_grid_order(self):
        codes = [location["code"] for location in self.get("/api/locations/")]
        expected = [f"{column}{row}" for row in range(1, 6) for column in "ABCDE"]
        self.assertEqual(codes, expected)

    def test_pallet_is_nested(self):
        load(self.user, "C3", pallet_number="P-9", barcode="BAR9", quantity=7)
        locations = {location["code"]: location for location in self.get("/api/locations/")}
        self.assertEqual(
            {key: locations["C3"][key] for key in ("column", "row", "kind")},
            {"column": "C", "row": 3, "kind": "STORAGE"},
        )
        pallet = locations["C3"]["pallet"]
        self.assertEqual(
            (pallet["pallet_number"], pallet["barcode"], pallet["quantity"], pallet["location"]),
            ("P-9", "BAR9", 7, "C3"),
        )
        self.assertEqual(pallet["loaded_by"], "boss")
        self.assertEqual(locations["A1"]["kind"], "TRANSFER")
        others = [location for code, location in locations.items() if code != "C3"]
        self.assertTrue(all(location["pallet"] is None for location in others))

    def test_unloaded_pallet_disappears(self):
        load(self.user, "C3")
        services.unload_pallet(self.user, "C3")
        self.assertIsNone(self.get("/api/locations/C3/")["pallet"])

    def test_number_of_queries_does_not_grow_with_stock(self):
        # Polled every 3 seconds: the token, the locations, the pallets.
        with self.assertNumQueries(3):
            self.get("/api/locations/")
        for code in ("B1", "C1", "D1", "E1", "B2"):
            load(self.user, code)
        with self.assertNumQueries(3):
            self.get("/api/locations/")

    def test_detail(self):
        load(self.user, "C3", pallet_number="P-9")
        for code in ("C3", "c3"):
            location = self.get(f"/api/locations/{code}/")
            self.assertEqual((location["code"], location["pallet"]["pallet_number"]), ("C3", "P-9"))

    def test_unknown_location(self):
        response = self.client.get("/api/locations/Z9/")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data["error"]["code"], "NOT_FOUND")


class PalletTests(ViewTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        load(cls.user, "B1", pallet_number="P-100", barcode="AAA111", product_name="Steel bolts")
        load(cls.user, "C1", pallet_number="P-200", barcode="BBB222", product_name="Copper wire")
        load(cls.user, "D1", pallet_number="P-300", barcode="CCC333", product_name="Steel nuts")
        services.unload_pallet(cls.user, "D1")

    def numbers(self, **params):
        return [pallet["pallet_number"] for pallet in self.get("/api/pallets/", **params)]

    def test_all_newest_first(self):
        self.assertEqual(self.numbers(), ["P-300", "P-200", "P-100"])

    def test_status_filter(self):
        self.assertEqual(self.numbers(status="STORED"), ["P-200", "P-100"])
        self.assertEqual(self.numbers(status="UNLOADED"), ["P-300"])

    def test_search(self):
        cases = {
            "p-1": ["P-100"],
            "bbb": ["P-200"],
            "STEEL": ["P-300", "P-100"],
            "b1": ["P-100"],
            "nothing": [],
            "": ["P-300", "P-200", "P-100"],
            # Special characters of SQL LIKE are ordinary text here.
            "%": [],
            "_": [],
        }
        for search, expected in cases.items():
            with self.subTest(search=search):
                self.assertEqual(self.numbers(search=search), expected)

    def test_status_and_search_together(self):
        self.assertEqual(self.numbers(status="STORED", search="steel"), ["P-100"])

    def test_invalid_parameters(self):
        for params in ({"status": "LOST"}, {"search": "x" * 121}, {"search": "a\x00b"}):
            with self.subTest(params):
                response = self.client.get("/api/pallets/", params)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(list(response.data["error"]["fields"]), list(params))

    def test_result_is_capped(self):
        with patch("warehouse.views.MAX_PALLETS", 2):
            self.assertEqual(self.numbers(), ["P-300", "P-200"])

    def test_number_of_queries(self):
        with self.assertNumQueries(2):
            self.get("/api/pallets/")


class ShuttleTests(ViewTestCase):
    def test_shuttle(self):
        data = self.get("/api/shuttle/")
        self.assertEqual(
            {key: data[key] for key in ("identifier", "status", "battery_percent")},
            {"identifier": "SHUTTLE-01", "status": "IDLE", "battery_percent": 87},
        )
        self.assertIsNone(data["last_operation_at"])

    def test_values_come_from_the_database(self):
        Shuttle.objects.update(status="CHARGING", battery_percent=12)
        data = self.get("/api/shuttle/")
        self.assertEqual((data["status"], data["battery_percent"]), ("CHARGING", 12))

    def test_missing_shuttle(self):
        Shuttle.objects.all().delete()
        self.assertEqual(self.client.get("/api/shuttle/").status_code, 404)


class DashboardTests(ViewTestCase):
    URL = "/api/dashboard/summary/"

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()

    def snapshot(self, days_ago, occupied, source="RECORDED"):
        OccupancySnapshot.objects.create(
            date=self.today - timedelta(days=days_ago),
            occupied=occupied,
            free=24 - occupied,
            source=source,
        )

    def history(self):
        """[(days ago, occupied, source)] in the order the API returns them."""
        history = self.get(self.URL)["history"]
        self.assertEqual(
            [day["date"] for day in history],
            [str(self.today - timedelta(days=days)) for days in range(6, -1, -1)],
        )
        for day in history:
            self.assertEqual(day["occupied"] + day["free"], 24)
        return [(day["occupied"], day["source"]) for day in history]

    def test_counts(self):
        for code in ("B1", "C1", "D1", "E1", "B2"):
            load(self.user, code)
        services.unload_pallet(self.user, "B2")
        data = self.get(self.URL)
        self.assertEqual(
            {key: data[key] for key in ("capacity", "occupied", "free", "utilisation_pct")},
            {"capacity": 24, "occupied": 4, "free": 20, "utilisation_pct": 16.7},
        )

    def test_empty_warehouse(self):
        data = self.get(self.URL)
        self.assertEqual((data["occupied"], data["free"], data["utilisation_pct"]), (0, 24, 0.0))
        self.assertEqual(data["recent_movements"], [])
        self.assertEqual(self.history(), [(0, "CARRIED")] * 6 + [(0, "RECORDED")])

    def test_history_uses_snapshots(self):
        for days_ago, occupied in {6: 5, 5: 7, 4: 6, 3: 9, 2: 11}.items():
            self.snapshot(days_ago, occupied, "SAMPLE")
        self.snapshot(1, 8, "RECORDED")
        load(self.user, "B1")
        self.assertEqual(
            self.history(),
            [
                (5, "SAMPLE"),
                (7, "SAMPLE"),
                (6, "SAMPLE"),
                (9, "SAMPLE"),
                (11, "SAMPLE"),
                (8, "RECORDED"),
                (1, "RECORDED"),
            ],
        )

    def test_missing_days_carry_the_previous_value_forward(self):
        self.snapshot(5, 7, "SAMPLE")
        self.snapshot(2, 12, "RECORDED")
        self.assertEqual(
            self.history(),
            [
                (0, "CARRIED"),
                (7, "SAMPLE"),
                (7, "CARRIED"),
                (7, "CARRIED"),
                (12, "RECORDED"),
                (12, "CARRIED"),
                (0, "RECORDED"),
            ],
        )

    def test_first_day_carries_from_before_the_window(self):
        self.snapshot(40, 3)
        self.snapshot(10, 15)
        self.assertEqual(self.history(), [(15, "CARRIED")] * 6 + [(0, "RECORDED")])

    def test_today_is_live_whatever_its_snapshot_says(self):
        load(self.user, "B1")
        OccupancySnapshot.objects.update(occupied=20, free=4, source="SAMPLE")
        self.assertEqual(self.history()[-1], (1, "RECORDED"))

    def test_future_snapshots_ignored(self):
        self.snapshot(-1, 24)
        self.assertEqual(self.history(), [(0, "CARRIED")] * 6 + [(0, "RECORDED")])

    def test_reading_saves_nothing(self):
        self.get(self.URL)
        self.assertFalse(OccupancySnapshot.objects.exists())

    def test_recent_movements_are_the_last_ten_newest_first(self):
        for number in range(12):
            load(self.user, "B1", pallet_number=f"P-{number:03}", quantity=5)
            services.unload_pallet(self.user, "B1")
        movements = self.get(self.URL)["recent_movements"]
        self.assertEqual(len(movements), 10)
        created = [movement["created_at"] for movement in movements]
        self.assertEqual(created, sorted(created, reverse=True))
        newest = dict(movements[0])
        newest.pop("id")
        newest.pop("created_at")
        self.assertEqual(
            newest,
            {
                "type": "UNLOAD",
                "pallet_number": "P-011",
                "product_name": "Test product",
                "quantity": 5,
                "from_location": "B1",
                "to_location": "A1",
                "performed_by": "boss",
            },
        )

    def test_number_of_queries_does_not_grow(self):
        # The token, the count, the movements, the snapshots, the snapshot before them.
        load(self.user, "B1")
        with self.assertNumQueries(5):
            self.get(self.URL)
        for code in ("C1", "D1", "E1"):
            load(self.user, code)
        with self.assertNumQueries(5):
            self.get(self.URL)


class MovementTests(ViewTestCase):
    URL = "/api/movements/"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for code in ("B1", "C1", "D1"):
            load(cls.user, code)

    def test_newest_first(self):
        destinations = [movement["to_location"] for movement in self.get(self.URL)]
        self.assertEqual(destinations, ["D1", "C1", "B1"])

    def test_limit(self):
        self.assertEqual(len(self.get(self.URL, limit=2)), 2)
        self.assertEqual(len(self.get(self.URL, limit=200)), 3)

    def test_invalid_limit(self):
        for limit in ("0", "-1", "201", "many"):
            with self.subTest(limit):
                response = self.client.get(self.URL, {"limit": limit})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(list(response.data["error"]["fields"]), ["limit"])
