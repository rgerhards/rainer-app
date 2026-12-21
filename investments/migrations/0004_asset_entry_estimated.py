from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("investments", "0003_asset_entry_cost")]

    operations = [
        migrations.AddField(
            model_name="asset",
            name="entry_estimated",
            field=models.BooleanField("Einstand geschätzt", default=False, db_default=False),
        ),
    ]
