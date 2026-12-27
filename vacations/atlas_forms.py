from urllib.parse import unquote, urlsplit

from django import forms
from django.db.models import Q

from core.images import ACCEPT, normalize_photo
from .models import AtlasEntry, Destination, PlanningDraft, Vacation, VacationShare


def _link_kind(host):
    sites = {
        "lodging": ("booking.com", "airbnb.com", "airbnb.de", "fewo-direkt.de", "hrs.de"),
        "outing": ("komoot.com", "komoot.de", "outdooractive.com", "alltrails.com", "bergfex.de"),
        "flight": ("lufthansa.com", "eurowings.com", "sixt.de", "rentalcars.com"),
        "place": ("maps.app.goo.gl", "maps.google.com", "openstreetmap.org"),
    }
    for kind, domains in sites.items():
        if any(host == domain or host.endswith("." + domain) for domain in domains):
            return kind
    return AtlasEntry.Kind.IDEA


class QuickLinkForm(forms.Form):
    source = forms.URLField(
        label="Link",
        assume_scheme="https",
        max_length=1500,
        widget=forms.TextInput(
            attrs={
                "inputmode": "url",
                "autocapitalize": "none",
                "placeholder": "Link zu Hotel, Wanderung oder Ausflugsziel einfügen",
            }
        ),
    )
    kind = forms.ChoiceField(
        label="Kategorie",
        required=False,
        choices=[("", "Automatisch"), *AtlasEntry.Kind.choices],
    )
    title = forms.CharField(label="Eigener Titel", required=False, max_length=200)

    def __init__(self, *args, overview_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if overview_user is None:
            return
        goals = (
            Destination.objects.filter(owner=overview_user, draft__isnull=True)
            .exclude(example="private-inbox")
            .values_list("pk", "title")
        )
        ideas = (
            PlanningDraft.objects.filter(
                Q(space__owner=overview_user) | Q(shares__recipient=overview_user, shares__role="write")
            )
            .values_list("pk", "space__title")
            .distinct()
        )
        writable = VacationShare.objects.filter(recipient=overview_user, role=VacationShare.Role.WRITE)
        trips = Vacation.objects.filter(
            Q(source__owner=overview_user) | Q(pk__in=writable.values("vacation_id"))
        ).values_list("pk", "destination", "year")
        self.fields["target"] = forms.ChoiceField(
            label="Speichern in",
            required=False,
            choices=[
                ("", "Merkliste · privat"),
                ("Reiseideen · für alle mit Zugriff", [(f"idea-{pk}", title) for pk, title in ideas]),
                ("Private Reiseziele", [(f"goal-{pk}", title) for pk, title in goals]),
                (
                    "Reisepläne · für alle mit Zugriff",
                    [(f"trip-{pk}", f"{title or 'Reise'} {year or ''} · #{pk}") for pk, title, year in trips],
                ),
            ],
        )

    def clean_source(self):
        value = self.cleaned_data["source"]
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or parts.username is not None:
            raise forms.ValidationError("Bitte einen Weblink ohne Zugangsdaten einfügen.")
        return value

    def entry_fields(self):
        source = self.cleaned_data["source"]
        parts = urlsplit(source)
        host = parts.hostname.removeprefix("www.")
        slug = unquote(parts.path.rstrip("/").split("/")[-1]).replace("-", " ").replace("_", " ")
        slug = " ".join(slug.replace("\x00", "").split())[:80]
        title = f"{host} · {slug}" if slug else host
        return {
            "title": self.cleaned_data["title"] or title[:200],
            "kind": self.cleaned_data["kind"] or _link_kind(host),
            "source": source,
        }


class EntryForm(forms.ModelForm):
    photo = forms.FileField(label="Bild", required=False, widget=forms.FileInput(attrs={"accept": ACCEPT}))
    remove_image = forms.BooleanField(label="Bild entfernen", required=False)

    def clean_photo(self):
        image = self.cleaned_data["photo"]
        if image:
            self.instance.picture = normalize_photo(image, max_edge=960, max_bytes=180000)[1]
        return image

    def clean_remove_image(self):
        if self.cleaned_data["remove_image"]:
            self.instance.picture = None
        return self.cleaned_data["remove_image"]

    class Meta:
        model = AtlasEntry
        fields = ["title", "kind", "body", "source", "latitude", "longitude", "climate", "day"]
        widgets = {
            "day": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "climate": forms.TextInput(),
            "body": forms.Textarea(attrs={"rows": 7}),
        }
        help_texts = {
            "climate": "Optional, zwölf Tageshöchstwerte in °C, z. B. [2,4,9,14,18,22,25,24,20,14,8,4]"
        }

    def clean_source(self):
        value = self.cleaned_data["source"]
        if value and not value.lower().startswith(("https://", "http://")):
            raise forms.ValidationError("Bitte eine Webadresse angeben.")
        return value

    def clean_climate(self):
        values = self.cleaned_data.get("climate")
        if values is None or values == []:
            return []
        if (
            not isinstance(values, list)
            or len(values) != 12
            or not all(type(n) in (float, int) and -90 <= n <= 70 for n in values)
        ):
            raise forms.ValidationError("Bitte zwölf Temperaturen von Januar bis Dezember eingeben.")
        return values

    def clean(self):
        data = super().clean()
        lat, lon = data.get("latitude"), data.get("longitude")
        if (
            (lat is None) != (lon is None)
            or lat is not None
            and not (-90 <= lat <= 90 and -180 <= lon <= 180)
        ):
            raise forms.ValidationError("Bitte ein gültiges Koordinatenpaar angeben.")
        return data


class IdeaForm(forms.ModelForm):
    class Meta:
        model = Destination
        fields = ["title", "description"]
        labels = {"title": "Reiseidee"}


class DestinationForm(forms.ModelForm):
    class Meta:
        model = Destination
        fields = ["title", "description", "parent"]

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["parent"].queryset = Destination.objects.filter(owner=user, draft__isnull=True).exclude(
            pk=self.instance.pk
        )

    def clean_parent(self):
        parent = self.cleaned_data["parent"]
        node = parent
        while node:
            if node.pk == self.instance.pk:
                raise forms.ValidationError("Das Ziel liegt bereits in dieser Region.")
            node = node.parent
        return parent
