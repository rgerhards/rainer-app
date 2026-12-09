from django import forms


KIND_LABELS = {
    "visit": "Aufenthalt",
    "activity": "Aktivität",
    "timelinePath": "Aufgezeichneter Weg",
    "timelineMemory": "Erinnerung",
    "position": "Rohposition",
    "activityRecord": "Aktivitätssignal",
    "wifiScan": "WLAN-Signal",
    "profile": "Standortprofil",
    "unknown": "Unbekannter Datentyp",
}


class TimelineSearch(forms.Form):
    from_day = forms.DateField(label="Ab", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    to_day = forms.DateField(label="Bis", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    kind = forms.ChoiceField(label="Datentyp", choices=[
        ("", "Aufenthalte, Aktivitäten, Wege und Erinnerungen"),
        ("all", "Alle Datentypen"),
        *KIND_LABELS.items(),
    ], required=False)
    latitude = forms.DecimalField(label="Breitengrad", required=False, min_value=-90, max_value=90)
    longitude = forms.DecimalField(label="Längengrad", required=False, min_value=-180, max_value=180)
    accuracy = forms.DecimalField(
        label="Suchfenster ± Grad", required=False, min_value=0.000001, max_value=10,
        initial="0.01", help_text="Wird bei einer Koordinatensuche angewendet.",
    )
    place = forms.CharField(label="Ortskennung oder Google-Ortslabel", required=False, max_length=128)

    def clean(self):
        data = super().clean()
        first, last = data.get("from_day"), data.get("to_day")
        if first is not None and last is not None and first > last:
            self.add_error("to_day", "Das Enddatum muss am oder nach dem Startdatum liegen.")
        if (data.get("latitude") is None) != (data.get("longitude") is None):
            raise forms.ValidationError("Für die Ortssuche bitte beide Koordinaten angeben.")
        return data
