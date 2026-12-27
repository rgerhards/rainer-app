from django.conf import settings
from django.db import models
from django.db.models import Q


class Destination(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField("Reiseziel", max_length=180)
    description = models.TextField("Beschreibung", blank=True)
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        verbose_name="Übergeordnetes Ziel",
    )
    vacations = models.ManyToManyField("Vacation", blank=True, related_name="atlas_destinations")
    example = models.CharField(max_length=180, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["title", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "example"], condition=~Q(example=""), name="atlas_example_owner"
            )
        ]

    def __str__(self):
        return self.title


class AtlasEntry(models.Model):
    class Kind(models.TextChoices):
        GUIDE = "guide", "Reiseführer"
        PLACE = "place", "Sehenswürdigkeit"
        ACTIVITY = "activity", "Unternehmung"
        LODGING = "lodging", "Unterkunft"
        IDEA = "idea", "Idee"
        ROUTE = "route", "Anreise"

    destination = models.ForeignKey(Destination, on_delete=models.CASCADE, null=True, related_name="entries")
    vacation = models.ForeignKey("Vacation", on_delete=models.CASCADE, null=True, related_name="plan_entries")
    title = models.CharField("Titel", max_length=200)
    kind = models.CharField("Bereich", max_length=16, choices=Kind, default=Kind.IDEA)
    body = models.TextField("Beschreibung (Markdown)", blank=True)
    source = models.URLField("Quelle", max_length=1500, blank=True)
    latitude = models.DecimalField("Breitengrad", max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField("Längengrad", max_digits=9, decimal_places=6, null=True, blank=True)
    picture = models.BinaryField(null=True, editable=False)
    climate = models.JSONField("Monatswerte", default=list, blank=True)
    day = models.DateField("Geplant für", blank=True, null=True)
    version = models.PositiveIntegerField(default=1)
    favorites = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(destination=None, vacation__isnull=False)
                | Q(destination__isnull=False, vacation=None),
                name="atlas_one_scope",
            )
        ]


class AtlasLink(models.Model):
    """Explicit read grant to one trip, independent of private archive associations."""

    entry = models.ForeignKey(AtlasEntry, on_delete=models.CASCADE, related_name="links")
    vacation = models.ForeignKey("Vacation", on_delete=models.CASCADE, related_name="atlas_links")
    day = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["entry", "vacation"], name="atlas_link_once")]
