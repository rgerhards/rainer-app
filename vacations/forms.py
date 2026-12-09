from io import BytesIO

from django import forms
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Vacation, VacationStop


class VacationReviewForm(forms.ModelForm):
    year = forms.IntegerField(label="Jahr", min_value=1, max_value=9999, required=False)
    notes = forms.CharField(label="Eigene Notizen", required=False, max_length=50_000, widget=forms.Textarea)

    class Meta:
        model = Vacation
        fields = ["destination", "year", "start_date", "end_date", "period", "notes", "status"]
        labels = {
            "destination": "Reiseziel oder Titel",
            "start_date": "Beginn",
            "end_date": "Ende",
            "period": "Zeitraum in Worten",
            "status": "Status",
        }
        widgets = {
            "start_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "end_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        }

    def clean(self):
        data = super().clean()
        start = data.get("start_date")
        end = data.get("end_date")
        year = data.get("year")
        if start:
            if year is None:
                data["year"] = start.year
            elif year != start.year:
                self.add_error("year", "Das Jahr muss dem Beginn der Reise entsprechen.")
        if end and (not start or end < start):
            self.add_error("end_date", "Das Ende setzt einen Beginn voraus und darf nicht davor liegen.")
        if data.get("status") == Vacation.Status.CONFIRMED and not data.get("destination"):
            self.add_error("destination", "Gib einen Titel für die bestätigte Reise an.")
        return data


class VacationPhotoForm(forms.Form):
    MAX_UPLOAD_BYTES = 12 * 1024 * 1024
    MAX_PIXELS = 50_000_000
    FORMATS = ("JPEG", "PNG", "WEBP")

    photo = forms.FileField(
        label="Bilddatei",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    def clean_photo(self):
        uploaded = self.cleaned_data["photo"]
        if uploaded.size > self.MAX_UPLOAD_BYTES:
            raise forms.ValidationError("Das Bild darf höchstens 12 MB groß sein.")
        original = uploaded.read(self.MAX_UPLOAD_BYTES + 1)
        if len(original) > self.MAX_UPLOAD_BYTES:
            raise forms.ValidationError("Das Bild darf höchstens 12 MB groß sein.")
        try:
            with Image.open(BytesIO(original), formats=self.FORMATS) as image:
                if image.width * image.height > self.MAX_PIXELS:
                    raise forms.ValidationError("Das Bild darf höchstens 50 Megapixel haben.")
                if getattr(image, "is_animated", False):
                    raise forms.ValidationError("Bitte wähle ein einzelnes Bild ohne Animation.")

                # Normalize orientation and encode only pixels, with no EXIF, GPS or other metadata.
                oriented = ImageOps.exif_transpose(image)
                oriented.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
                if "A" in oriented.getbands() or "transparency" in oriented.info:
                    transparent = oriented.convert("RGBA")
                    rgb = Image.new("RGB", oriented.size, "white")
                    rgb.paste(transparent, mask=transparent.getchannel("A"))
                else:
                    rgb = oriented.convert("RGB")
                    rgb.info.clear()
                output = BytesIO()
                rgb.save(output, format="JPEG", quality=88, optimize=True)
                return original, output.getvalue()
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            raise forms.ValidationError("Bitte wähle eine lesbare JPEG-, PNG- oder WebP-Datei.") from error


class VacationStopForm(forms.ModelForm):
    latitude = forms.DecimalField(label="Breitengrad", min_value=-90, max_value=90, decimal_places=6)
    longitude = forms.DecimalField(label="Längengrad", min_value=-180, max_value=180, decimal_places=6)

    class Meta:
        model = VacationStop
        fields = ["name", "latitude", "longitude"]
        labels = {"name": "Ortsname"}
