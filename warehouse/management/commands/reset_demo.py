from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from config.env import env_str
from warehouse.management.commands.seed_demo import read_accounts
from warehouse.models import OccupancySnapshot, Pallet, Shuttle, StockMovement


def check_allowed(confirmed):
    """Raise CommandError unless every safety condition holds."""
    if not confirmed:
        raise CommandError("This deletes ALL data. Add --confirm-reset to continue.")
    if env_str("DATABASE_URL"):
        raise CommandError("Refusing to reset: DATABASE_URL is set.")
    sqlite_path = env_str("SQLITE_PATH")
    if not sqlite_path:
        raise CommandError("Refusing to reset: SQLITE_PATH is not set.")
    # Compare with the open connection, so the check covers the database we would delete from.
    if connection.vendor != "sqlite" or (
        Path(connection.settings_dict["NAME"]).resolve() != Path(sqlite_path).resolve()
    ):
        raise CommandError("Refusing to reset: the database in use is not the SQLITE_PATH file.")


class Command(BaseCommand):
    help = "Delete ALL users and warehouse data from the local SQLite file, then seed it again."

    def add_arguments(self, parser):
        parser.add_argument("--confirm-reset", action="store_true")

    def handle(self, *args, **options):
        check_allowed(options["confirm_reset"])
        read_accounts()  # fail before deleting anything if seeding cannot work

        with transaction.atomic():
            # Movements and pallets first: they protect the users they refer to.
            StockMovement.objects.all().delete()
            Pallet.objects.all().delete()
            OccupancySnapshot.objects.all().delete()
            Shuttle.objects.all().delete()
            get_user_model().objects.all().delete()  # also deletes their tokens
            call_command("seed_demo", stdout=self.stdout)
