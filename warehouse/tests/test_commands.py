import os
import secrets
import subprocess
import sys
import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token

from warehouse.management.commands.reset_demo import check_allowed
from warehouse.models import Location, OccupancySnapshot, Pallet, Shuttle, StockMovement

User = get_user_model()


def demo_env():
    """The six EVAL_* variables, with passwords generated for this run."""
    env = {}
    for role in ("ADMIN", "AUDITOR", "TECHNICIAN"):
        env[f"EVAL_{role}_USERNAME"] = f"demo_{role.lower()}"
        env[f"EVAL_{role}_PASSWORD"] = secrets.token_urlsafe(15)
    return env


class SeedDemoTests(TestCase):
    def setUp(self):
        self.env = demo_env()

    def seed(self, **changes):
        # A value of None removes the variable.
        env = {**os.environ, **self.env, **changes}
        env = {name: value for name, value in env.items() if value is not None}
        out = StringIO()
        with patch.dict(os.environ, env, clear=True):
            call_command("seed_demo", stdout=out)
        return out.getvalue()

    def state(self):
        """Everything seeding could change, except password hashes."""
        return {
            "users": list(
                User.objects.order_by("id").values_list(
                    "id", "username", "role", "is_active", "is_staff", "is_superuser", "password"
                )
            ),
            "locations": list(Location.objects.order_by("id").values()),
            "shuttles": list(Shuttle.objects.values("id", "identifier", "status")),
            "pallets": list(Pallet.objects.order_by("id").values()),
            "movements": list(StockMovement.objects.order_by("id").values()),
            "snapshots": list(OccupancySnapshot.objects.order_by("id").values()),
        }

    def test_creates_accounts_with_roles_and_passwords(self):
        self.seed()
        for role in ("ADMIN", "AUDITOR", "TECHNICIAN"):
            with self.subTest(role=role):
                user = User.objects.get(username=f"demo_{role.lower()}")
                self.assertEqual(user.role, role)
                self.assertTrue(user.is_active)
                self.assertTrue(user.check_password(self.env[f"EVAL_{role}_PASSWORD"]))
                self.assertEqual(user.is_staff, role == "ADMIN")
                self.assertEqual(user.is_superuser, role == "ADMIN")

    def test_creates_warehouse_data(self):
        self.seed()
        self.assertEqual(Location.objects.count(), 25)
        shuttle = Shuttle.objects.get()
        self.assertEqual(
            (shuttle.identifier, shuttle.status, shuttle.battery_percent), ("SHUTTLE-01", "IDLE", 87)
        )
        self.assertEqual(Pallet.objects.filter(status="STORED").count(), 10)
        self.assertEqual(StockMovement.objects.filter(type="LOAD").count(), 10)
        self.assertFalse(Pallet.objects.filter(location__kind="TRANSFER").exists())

    def test_creates_seven_days_of_history(self):
        self.seed()
        today = timezone.localdate()
        history = list(OccupancySnapshot.objects.values_list("date", "occupied", "source"))
        self.assertEqual(
            history,
            [
                (today - timedelta(days=6), 5, "SAMPLE"),
                (today - timedelta(days=5), 7, "SAMPLE"),
                (today - timedelta(days=4), 6, "SAMPLE"),
                (today - timedelta(days=3), 9, "SAMPLE"),
                (today - timedelta(days=2), 11, "SAMPLE"),
                (today - timedelta(days=1), 9, "SAMPLE"),
                (today, 10, "RECORDED"),
            ],
        )

    def test_three_runs_change_nothing(self):
        self.seed()
        after_first = self.state()
        self.seed()
        self.seed()
        self.assertEqual(self.state(), after_first)

    def test_other_users_and_stock_survive(self):
        other = User.objects.create_user("real_person", password=secrets.token_urlsafe(15))
        pallet = Pallet.objects.create(
            pallet_number="REAL-1",
            barcode="REAL1",
            product_name="Real stock",
            quantity=5,
            location=Location.objects.get(code="B2"),
            loaded_by=other,
        )
        password_hash = other.password
        for _ in range(3):
            self.seed()
        other.refresh_from_db()
        self.assertEqual((other.role, other.password), ("AUDITOR", password_hash))
        self.assertEqual(User.objects.count(), 4)
        # The warehouse was in use, so no demo pallets were added.
        self.assertEqual(list(Pallet.objects.all()), [pallet])
        today = OccupancySnapshot.objects.get(date=timezone.localdate())
        self.assertEqual((today.occupied, today.source), (1, "RECORDED"))

    def test_no_demo_pallets_if_only_unloaded_ones_exist(self):
        self.seed()
        Pallet.objects.update(status="UNLOADED", location=None)
        self.seed()
        self.assertEqual(Pallet.objects.count(), 10)
        self.assertFalse(Pallet.objects.filter(status="STORED").exists())

    def test_recorded_day_is_never_overwritten(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        OccupancySnapshot.objects.create(date=yesterday, occupied=20, free=4, source="RECORDED")
        self.seed()
        snapshot = OccupancySnapshot.objects.get(date=yesterday)
        self.assertEqual((snapshot.occupied, snapshot.source), (20, "RECORDED"))

    def test_existing_shuttle_is_kept(self):
        Shuttle.objects.create(identifier="SHUTTLE-01", status="CHARGING", battery_percent=12)
        self.seed()
        shuttle = Shuttle.objects.get()
        self.assertEqual((shuttle.status, shuttle.battery_percent), ("CHARGING", 12))

    def test_repairs_demo_account(self):
        self.seed()
        User.objects.filter(username="demo_auditor").update(role="TECHNICIAN", is_active=False)
        self.seed()
        auditor = User.objects.get(username="demo_auditor")
        self.assertEqual((auditor.role, auditor.is_active), ("AUDITOR", True))

    def test_username_matched_ignoring_case(self):
        self.seed()
        self.seed(EVAL_ADMIN_USERNAME="Demo_ADMIN")
        self.assertEqual(User.objects.count(), 3)
        self.assertTrue(User.objects.filter(username="demo_admin").exists())

    def test_default_usernames(self):
        self.seed(
            EVAL_ADMIN_USERNAME=None, EVAL_AUDITOR_USERNAME=None, EVAL_TECHNICIAN_USERNAME=None
        )
        self.assertEqual(
            set(User.objects.values_list("username", flat=True)),
            {"demo_admin", "demo_auditor", "demo_technician"},
        )

    def test_tokens_kept_unless_the_password_changes(self):
        self.seed()
        token = Token.objects.create(user=User.objects.get(username="demo_admin"))
        self.seed()
        self.assertTrue(Token.objects.filter(pk=token.pk).exists())
        self.seed(EVAL_ADMIN_PASSWORD=secrets.token_urlsafe(15))
        self.assertFalse(Token.objects.filter(pk=token.pk).exists())

    def test_missing_passwords_listed_and_nothing_created(self):
        with self.assertRaises(CommandError) as caught:
            self.seed(EVAL_ADMIN_PASSWORD=None, EVAL_TECHNICIAN_PASSWORD="")
        self.assertEqual(
            str(caught.exception),
            "Missing environment variables: EVAL_ADMIN_PASSWORD, EVAL_TECHNICIAN_PASSWORD",
        )
        self.assertFalse(User.objects.exists())

    def test_usernames_must_differ(self):
        with self.assertRaisesMessage(CommandError, "must be different"):
            self.seed(EVAL_AUDITOR_USERNAME="DEMO_ADMIN")

    def test_output_has_no_passwords(self):
        output = self.seed()
        self.assertIn("10 demo pallets added, 6 sample days added", output)
        for name, value in self.env.items():
            if name.endswith("_PASSWORD"):
                self.assertNotIn(value, output)


class ResetGuardTests(SimpleTestCase):
    """Each condition alone must be enough to refuse."""

    def check(self, confirmed=True, **env):
        with patch.dict(os.environ, {"DATABASE_URL": "", "SQLITE_PATH": "", **env}):
            check_allowed(confirmed)

    def test_needs_confirmation(self):
        with self.assertRaisesMessage(CommandError, "--confirm-reset"):
            self.check(confirmed=False, SQLITE_PATH="x.sqlite3")

    def test_refuses_hosted_database(self):
        with self.assertRaisesMessage(CommandError, "DATABASE_URL is set"):
            self.check(DATABASE_URL="postgresql://u@db.example/wms", SQLITE_PATH="x.sqlite3")

    def test_refuses_without_sqlite_path(self):
        with self.assertRaisesMessage(CommandError, "SQLITE_PATH is not set"):
            self.check()

    def test_refuses_another_file(self):
        with self.assertRaisesMessage(CommandError, "not the SQLITE_PATH file"):
            self.check(SQLITE_PATH="some-other-file.sqlite3")


class ResetDemoTests(SimpleTestCase):
    """Run the real commands on a temporary file, because reset checks the file path."""

    def manage(self, *args, **env):
        base = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "SQLITE_PATH")}
        return subprocess.run(
            [sys.executable, "manage.py", *args],
            cwd=settings.BASE_DIR,
            env={**base, **env},
            capture_output=True,
            text=True,
        )

    def test_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {**demo_env(), "SQLITE_PATH": str(Path(folder) / "test.sqlite3")}
            count = "from accounts.models import User; print('users', User.objects.count())"
            add_user = "from accounts.models import User; User.objects.create_user('extra')"

            def run(*args, **changes):
                return self.manage(*args, **{**env, **changes})

            self.assertEqual(run("migrate", "--noinput").returncode, 0)
            self.assertEqual(run("seed_demo").returncode, 0)
            self.assertEqual(run("shell", "-c", add_user).returncode, 0)

            # Neither a missing flag nor a missing password may delete anything.
            self.assertEqual(run("reset_demo").returncode, 1)
            no_password = run("reset_demo", "--confirm-reset", EVAL_ADMIN_PASSWORD="")
            self.assertEqual(no_password.returncode, 1)
            self.assertIn("EVAL_ADMIN_PASSWORD", no_password.stderr)
            self.assertIn("users 4", run("shell", "-c", count).stdout)

            result = run("reset_demo", "--confirm-reset")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("10 demo pallets added, 6 sample days added", result.stdout)
            self.assertIn("users 3", run("shell", "-c", count).stdout)
