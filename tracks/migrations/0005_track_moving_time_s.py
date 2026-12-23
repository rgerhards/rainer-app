from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("tracks", "0004_recheck_time_gaps")]
    operations = [
        migrations.AddField(
            model_name="track",
            name="moving_time_s",
            field=models.PositiveBigIntegerField(null=True, blank=True),
        ),
    ]
