from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from config.env import env_str
from warehouse import services
from warehouse.models import (
    STORAGE_CAPACITY,
    TRANSFER_CODE,
    Location,
    OccupancySnapshot,
    Pallet,
    Shuttle,
    StockMovement,
)

User = get_user_model()

# (location, product, quantity). Pallet numbers are DEMO-0001, DEMO-0002, ...
DEMO_PALLETS = [
    ("B1", "Ball bearings 6204", 240),
    ("C1", "Hex bolts M8", 1200),
    ("D2", "Conveyor rollers", 36),
    ("A3", "Packing tape", 480),
    ("B3", "Safety gloves", 300),
    ("E3", "Hydraulic oil 5 L", 64),
    ("C4", "Electric motors 1.5 kW", 12),
    ("D4", "Cable ties", 5000),
    ("A5", "LED panels", 90),
    ("E5", "Corrugated boxes", 800),
]

# Occupied cells on each past day, by how many days ago it was. Fixed, so a new database
# always shows the same chart.
SAMPLE_OCCUPIED = {6: 5, 5: 7, 4: 6, 3: 9, 2: 11, 1: 9}


def read_accounts():
    """Read the three demo accounts from the environment, or fail listing what is missing."""
    accounts, missing = [], []
    for role in (User.Role.ADMIN, User.Role.AUDITOR, User.Role.TECHNICIAN):
        username = env_str(f"EVAL_{role.value}_USERNAME", f"demo_{role.value.lower()}")
        password = env_str(f"EVAL_{role.value}_PASSWORD")
        if not password:
            missing.append(f"EVAL_{role.value}_PASSWORD")
        accounts.append((role, username, password))

    if missing:
        raise CommandError(f"Missing environment variables: {', '.join(missing)}")
    if len({username.lower() for _, username, _ in accounts}) != len(accounts):
        raise CommandError("The three EVAL_*_USERNAME values must be different.")
    return accounts


class Command(BaseCommand):
    help = "Create the demo accounts and sample data. Safe to run more than once."

    def handle(self, *args, **options):
        accounts = read_accounts()
        # All or nothing: a failure part-way leaves the database as it was.
        with transaction.atomic():
            for role, username, password in accounts:
                self.seed_user(role, username, password)
            services.ensure_locations()
            Shuttle.objects.get_or_create(
                identifier="SHUTTLE-01",
                defaults={"status": Shuttle.Status.IDLE, "battery_percent": 87},
            )
            admin = User.objects.get_by_natural_key(accounts[0][1])
            pallets_created = self.seed_pallets(admin)
            samples_created = self.seed_history()

        # Counts only. Passwords must never be printed.
        self.stdout.write(
            f"Seed complete: {len(accounts)} demo accounts, {Location.objects.count()} locations, "
            f"{Shuttle.objects.count()} shuttle, {pallets_created} demo pallets added, "
            f"{samples_created} sample days added."
        )

    def seed_user(self, role, username, password):
        is_admin = role == User.Role.ADMIN
        values = {
            "role": role,
            "is_active": True,
            "is_staff": is_admin,
            "is_superuser": is_admin,
        }
        user, _ = User.objects.update_or_create(
            username__iexact=username,
            defaults=values,
            create_defaults={**values, "username": username},
        )
        # Only when it changed: re-seeding must not sign people out, but a new password must.
        if not user.check_password(password):
            user.set_password(password)
            user.save(update_fields=["password"])
            Token.objects.filter(user=user).delete()

    def seed_pallets(self, admin):
        # Any pallet at all, even an unloaded one, means the warehouse is already in use.
        if Pallet.objects.exists():
            return 0
        locations = {location.code: location for location in Location.objects.all()}
        for number, (code, product, quantity) in enumerate(DEMO_PALLETS, start=1):
            pallet = Pallet.objects.create(
                pallet_number=f"DEMO-{number:04}",
                barcode=f"DEMO{number:04}",  # barcodes cannot contain a hyphen
                product_name=product,
                quantity=quantity,
                location=locations[code],
                loaded_by=admin,
            )
            StockMovement.objects.create(
                pallet=pallet,
                type=StockMovement.Type.LOAD,
                from_location=locations[TRANSFER_CODE],
                to_location=locations[code],
                performed_by=admin,
            )
        return len(DEMO_PALLETS)

    def seed_history(self):
        today = timezone.localdate()
        created_count = 0
        for days_ago, occupied in SAMPLE_OCCUPIED.items():
            # get_or_create only fills gaps, so recorded days are never overwritten.
            _, created = OccupancySnapshot.objects.get_or_create(
                date=today - timedelta(days=days_ago),
                defaults={
                    "occupied": occupied,
                    "free": STORAGE_CAPACITY - occupied,
                    "source": OccupancySnapshot.Source.SAMPLE,
                },
            )
            created_count += created
        services.record_today_snapshot()
        return created_count
