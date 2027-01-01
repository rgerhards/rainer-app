from django.core.management.base import BaseCommand
from django.utils import timezone

from tasks.models import Notification
from tasks.services import ARCHIVE_RETENTION


class Command(BaseCommand):
    help = "Löscht seit mindestens 90 Tagen archivierte Hinweise."

    def handle(self, **options):
        count, _ = Notification.objects.filter(
            task__isnull=True, archived_at__lte=timezone.now() - ARCHIVE_RETENTION,
        ).delete()
        self.stdout.write(f"{count} archivierte Hinweise gelöscht.")
