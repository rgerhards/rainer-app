from django.core.management.base import BaseCommand, CommandError

from accounts.services import console_bootstrap, normalize_username


class Command(BaseCommand):
    help = "Startet an der VM-Konsole eine einmalige Kontoeinrichtung."

    def add_arguments(self, parser):
        parser.add_argument("user_id")

    def handle(self, *args, **options):
        username = normalize_username(options["user_id"])
        if not username:
            raise CommandError("Ungültige User-ID.")
        try:
            secret = console_bootstrap(username)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(f"User-ID: {username}")
        self.stdout.write(f"Initialpasswort / Einmalcode (20 Minuten gültig): {secret}")
        self.stdout.write(
            "Bei der Erstanmeldung als Passwort eingeben und den App-Code leer lassen. "
            "Für ein bereits eingerichtetes Konto den Einmalcode unter „Konto einrichten“ eingeben."
        )
