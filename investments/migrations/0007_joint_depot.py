from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("investments", "0006_entry_dates")]
    operations = [
        migrations.AddField(
            model_name="depot", name="joint",
            field=models.BooleanField("Gemeinsames Eigentum", default=False, db_default=False,
                                      help_text="Beteiligte unter Depotinhaber eintragen. Das erteilt keine Leserechte."),
        ),
    ]
