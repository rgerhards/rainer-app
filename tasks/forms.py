from django import forms

from .models import Task


def optional_time(label):
    return forms.TimeField(
        label=label, required=False, input_formats=["%H:%M"],
        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
    )


class TaskForm(forms.ModelForm):
    due_time = optional_time("Fällig um (optional)")
    revisit_time = optional_time("Wiedervorlegen um (optional)")
    repeat_days = forms.IntegerField(
        label="Wiederholen alle … Tage",
        help_text="Leer oder 0 für eine einmalige Aufgabe.",
        min_value=0,
        max_value=36500,
        required=False,
    )

    class Meta:
        model = Task
        fields = ("title", "due", "due_time", "revisit", "revisit_time", "remind_at", "repeat_days")
        labels = {
            "title": "Aufgabe",
            "due": "Fällig am",
            "revisit": "Wiedervorlegen am",
            "remind_at": "Erinnern am",
        }
        help_texts = {
            "due": "Nach Ablauf der Frist ist die Aufgabe überfällig.",
            "revisit": "Bis dahin bleibt die Aufgabe unter „Demnächst“.",
            "remind_at": "Nur hier legst du eine Benachrichtigung fest.",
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
