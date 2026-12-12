import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('health', '0003_archivestream_paused_backfill'),
    ]

    operations = [
        migrations.AddField(
            model_name='googlehealthauthorization',
            name='routes_consent',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='googlehealthconnection',
            name='routes_authorized',
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name='ExerciseRoute',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('encrypted_identifier', models.BinaryField()),
                ('revision', models.CharField(max_length=64)),
                ('file_revision', models.CharField(blank=True, max_length=64)),
                ('encrypted_tcx', models.BinaryField(null=True)),
                ('pending', models.BooleanField(default=True)),
                ('retry_at', models.DateTimeField(null=True)),
                ('last_error', models.CharField(blank=True, max_length=20)),
                ('measurement', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='route', to='health.archivemeasurement')),
            ],
        ),
    ]
