from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class DashboardPreferences(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    pinned_modules = models.JSONField(default=list)
    visible_options = models.JSONField(default=list)


class EnergySnapshot(models.Model):
    source = models.CharField(max_length=32, primary_key=True)
    data = models.JSONField(encoder=DjangoJSONEncoder)
    updated_at = models.DateTimeField(auto_now=True)


class AppConfiguration(models.Model):
    """Gemeinsame Einstellungen der App. Es gibt genau eine Zeile (pk=1)."""

    # Bewusst unverschlüsselt: Der Schlüssel landet ohnehin in den Kachel-URLs im Browser.
    esri_api_key = models.CharField(max_length=1024, blank=True)
    esri_expires_on = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def current(cls):
        return cls.objects.filter(pk=1).first() or cls(pk=1)


class EsriTileUsage(models.Model):
    date = models.DateField(primary_key=True)
    count = models.PositiveBigIntegerField()


class AgentToken(models.Model):
    """Widerrufbarer Zugang für einen Agenten mit Rechten je Modul.

    Gespeichert wird nur ein HMAC des Tokens. Ein Token gilt nur, solange Konto,
    Konto-Epoche (Passwort- und Faktorwechsel) und Ablaufdatum passen.
    """

    account = models.ForeignKey("accounts.Account", on_delete=models.CASCADE)
    account_epoch = models.PositiveBigIntegerField()
    name = models.CharField("Bezeichnung", max_length=80)
    token_digest = models.CharField(max_length=64, unique=True)
    scopes = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def has_scope(self, scope):
        return scope in self.scopes
