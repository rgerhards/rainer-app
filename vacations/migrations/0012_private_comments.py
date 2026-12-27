from django.db import migrations
from django.db.models import OuterRef, Subquery


def backfill_private_comments(apps, schema_editor):
    vacations = apps.get_model("vacations", "Vacation").objects.using(schema_editor.connection.alias)
    comments = apps.get_model("vacations", "VacationComment").objects.using(schema_editor.connection.alias)
    trip = vacations.filter(pk=OuterRef("vacation_id"))
    comments.filter(author__isnull=True).update(
        author_id=Subquery(trip.values("source__owner_id")),
        former_trip_title=Subquery(trip.values("destination")),
    )
    for vacation in vacations.exclude(notes="").select_related("source").iterator():
        matching = comments.filter(vacation_id=vacation.pk, author_id=vacation.source.owner_id,
                                   day__isnull=True, text=vacation.notes)
        if not matching.exists():
            comments.create(vacation_id=vacation.pk, author_id=vacation.source.owner_id, day=None,
                            text=vacation.notes, kind="note", former_trip_title=vacation.destination)


class Migration(migrations.Migration):
    dependencies = [('vacations', '0011_location_sharing')]
    operations = [migrations.RunPython(backfill_private_comments, migrations.RunPython.noop)]
