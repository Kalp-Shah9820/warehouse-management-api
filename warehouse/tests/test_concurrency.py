from threading import Barrier, Thread
from unittest import skipUnless

from django.db import connection, connections
from django.test import TransactionTestCase

from accounts.tests.helpers import create_user
from warehouse import services
from warehouse.models import OccupancySnapshot, Pallet, StockMovement
from warehouse.tests.helpers import create_shuttle, load, load_data


@skipUnless(connection.vendor == "postgresql", "needs real row locks (set DATABASE_URL)")
class ConcurrencyTests(TransactionTestCase):
    """Real simultaneous transactions. TransactionTestCase commits, which threads need."""

    THREADS = 8
    ROUNDS = 5

    def setUp(self):
        # Emptied after each test of this kind, so the grid has to be created again.
        services.ensure_locations()
        create_shuttle()
        self.user = create_user("tech", "TECHNICIAN")

    def run_together(self, operations):
        """Run the operations at the same moment. Return the code of each error, or "ok"."""
        barrier = Barrier(len(operations))
        results = []

        def run(operation):
            try:
                barrier.wait(timeout=10)
                operation()
                results.append("ok")
            except Exception as error:
                results.append(getattr(error, "default_code", repr(error)))
            finally:
                connections.close_all()

        threads = [Thread(target=run, args=[operation]) for operation in operations]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        return sorted(results)

    def loading(self, **changes):
        data = load_data(**changes)
        return lambda: services.load_pallet(self.user, data)

    def assert_consistent(self, occupied):
        """Stock, history and the snapshot must all agree."""
        self.assertEqual(Pallet.objects.filter(status="STORED").count(), occupied)
        self.assertEqual(OccupancySnapshot.objects.get().occupied, occupied)
        loads = StockMovement.objects.filter(type="LOAD").count()
        unloads = StockMovement.objects.filter(type="UNLOAD").count()
        self.assertEqual(loads - unloads, occupied)

    def test_same_cell_loaded_once(self):
        for _ in range(self.ROUNDS):
            results = self.run_together([self.loading() for _ in range(self.THREADS)])
            self.assertEqual(results, ["location_occupied"] * (self.THREADS - 1) + ["ok"])
            self.assert_consistent(1)
            services.unload_pallet(self.user, "B2")

    def test_same_pallet_number_loaded_once(self):
        codes = ["B1", "C1", "D1", "E1", "B3", "C3", "D3", "E3"]
        for number in range(self.ROUNDS):
            results = self.run_together(
                [self.loading(location_code=code, pallet_number=f"P-{number:03}") for code in codes]
            )
            self.assertEqual(results, ["duplicate_pallet"] * 7 + ["ok"])
            self.assert_consistent(1)
            services.unload_pallet(self.user, Pallet.objects.get(status="STORED").location.code)

    def test_different_cells_all_counted(self):
        codes = ["B1", "C1", "D1", "E1", "B3", "C3", "D3", "E3"]
        for _ in range(self.ROUNDS):
            results = self.run_together([self.loading(location_code=code) for code in codes])
            self.assertEqual(results, ["ok"] * 8)
            self.assert_consistent(8)
            for code in codes:
                services.unload_pallet(self.user, code)

    def test_pallet_unloaded_once(self):
        for _ in range(self.ROUNDS):
            load(self.user, "B2")
            results = self.run_together(
                [lambda: services.unload_pallet(self.user, "B2")] * self.THREADS
            )
            self.assertEqual(results, ["location_empty"] * (self.THREADS - 1) + ["ok"])
            self.assert_consistent(0)

    def test_expected_pallet_checked_under_the_lock(self):
        # Both expect P-1. Only one may get it, and the other must not remove anything else.
        for _ in range(self.ROUNDS):
            load(self.user, "B2", pallet_number="P-1")
            results = self.run_together(
                [lambda: services.unload_pallet(self.user, "B2", "P-1")] * self.THREADS
            )
            self.assertEqual(results, ["location_empty"] * (self.THREADS - 1) + ["ok"])
            self.assert_consistent(0)

    def test_first_operations_of_the_day(self):
        # No snapshot row exists yet, so every thread tries to create it.
        for _ in range(self.ROUNDS):
            OccupancySnapshot.objects.all().delete()
            codes = ["B1", "C1", "D1", "E1"]
            results = self.run_together([self.loading(location_code=code) for code in codes])
            self.assertEqual(results, ["ok"] * 4)
            self.assert_consistent(4)
            for code in codes:
                services.unload_pallet(self.user, code)
