from django.db import migrations


def create_locations(apps, schema_editor):
    """Create the 25 grid cells. Safe to run again: existing cells are left alone.

    The values are written out here instead of imported from the app, because a migration
    must keep doing the same thing even if the app code changes later.
    """
    Location = apps.get_model("warehouse", "Location")
    for column in "ABCDE":
        for row in range(1, 6):
            code = f"{column}{row}"
            Location.objects.get_or_create(
                code=code,
                defaults={
                    "column": column,
                    "row": row,
                    "kind": "TRANSFER" if code == "A1" else "STORAGE",
                },
            )


class Migration(migrations.Migration):
    dependencies = [("warehouse", "0001_initial")]

    operations = [
        # Nothing to undo: reversing 0001 drops the table.
        migrations.RunPython(create_locations, migrations.RunPython.noop),
    ]
