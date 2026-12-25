from datetime import datetime, time

from django import forms
from django.utils import timezone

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


def task_form_data(post):
    """Split native local date/time controls, keeping the date-only and no-JS formats."""
    data = post.copy()
    for key in ("due", "revisit"):
        if key + "_at" in data:
            day, _, clock = data.pop(key + "_at")[-1].partition("T")
            data[key] = day
            data[key + "_time"] = clock
    return data


class WebTaskForm(TaskForm):
    reminder_mode = forms.ChoiceField(
        label="Erinnerung",
        choices=[
            ("due", "Bei Fälligkeit"),
            ("custom", "Anderer Zeitpunkt"),
            ("off", "Keine Erinnerung"),
        ],
        required=False,
        help_text="Ohne Uhrzeit gilt bei Fälligkeit 09:00 Uhr. Ohne Datum gibt es keine automatische Erinnerung.",
    )

    def __init__(self, data=None, **kwargs):
        super().__init__(task_form_data(data) if data is not None else None, **kwargs)
        task = self.instance
        mode = "due"
        if task.remind_at:
            local = timezone.localtime(task.remind_at)
            if task.due != local.date() or (task.due_time or time(9)) != local.time():
                mode = "custom"
        elif task.due:
            mode = "off"
        self.initial["reminder_mode"] = mode

    def clean(self):
        data = super().clean()
        mode = data.get("reminder_mode")
        if not mode:  # Existing forms opened before the update.
            return data
        reminder = data.get("remind_at")
        if mode == "custom":
            if reminder is None and "remind_at" not in self.errors:
                self.add_error("remind_at", "Bitte wähle Datum und Uhrzeit der Erinnerung.")
            field = "remind_at"
        else:
            field = "reminder_mode"
            reminder = None
            if mode == "due" and data.get("due") and "due_time" not in self.errors:
                local = datetime.combine(data["due"], data.get("due_time") or time(9))
                try:
                    reminder = self.fields["remind_at"].clean(local)
                except forms.ValidationError as error:
                    self.add_error(field, error)
            data["remind_at"] = reminder
        if reminder and reminder != self.instance.remind_at and reminder <= timezone.now():
            clock = timezone.localtime(reminder).strftime("%H:%M")
            self.add_error(field, f"Die Erinnerung um {clock} Uhr liegt in der Vergangenheit. "
                                  "Wähle einen späteren Zeitpunkt oder „Keine Erinnerung“.")
        return data
