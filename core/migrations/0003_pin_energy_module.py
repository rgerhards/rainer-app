from django.db import migrations


def pin_energy(apps, schema_editor):
    preferences = apps.get_model("core", "DashboardPreferences")
    for row in preferences.objects.using(schema_editor.connection.alias).iterator():
        if "energy" not in row.pinned_modules:
            row.pinned_modules = [*row.pinned_modules, "energy"]
            row.save(update_fields=["pinned_modules"], using=schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [("core", "0002_energysnapshot")]

    operations = [migrations.RunPython(pin_energy, migrations.RunPython.noop)]
