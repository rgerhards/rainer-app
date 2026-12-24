from django import forms

from .models import Task


class TaskForm(forms.ModelForm):
    repeat_days = forms.IntegerField(
        label="Wiederholen alle … Tage",
        help_text="Leer oder 0 für eine einmalige Aufgabe.",
        min_value=0,
        max_value=36500,
        required=False,
    )

    class Meta:
        model = Task
        fields = ("title", "due", "revisit", "remind_at", "repeat_days")
        labels = {
            "title": "Aufgabe",
            "due": "Fällig am",
            "revisit": "Wiedervorlegen am",
            "remind_at": "Erinnern am",
        }
        widgets = {
            "title": forms.TextInput(attrs={"autocomplete": "off"}),
            "due": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "revisit": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "remind_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}
            ),
        }

    def clean_repeat_days(self):
        return self.cleaned_data["repeat_days"] or 0
