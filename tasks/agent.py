"""Write-only endpoints bound to the account of the calling agent."""
import json
import re

from django import forms
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.agents import agent_endpoint, json_error

from . import services
from .forms import TaskForm
from .models import Notification


class NotificationForm(forms.ModelForm):
    at = forms.DateTimeField(required=False)

    class Meta:
        model = Notification
        fields = ("title", "at", "expires")

    def clean_at(self):
        return self.cleaned_data["at"] or timezone.now()

    def clean(self):
        data = super().clean()
        if data.get("expires") and data.get("at") and data["expires"] <= data["at"]:
            self.add_error("expires", "Der Ablauf muss nach dem Versand liegen.")
        return data


def submit(request, form_class):
    if request.content_type != "application/json" or len(request.body) > 8192:
        return json_error("invalid_request", 400)
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError):
        return json_error("invalid_json", 400)
    if (not isinstance(data, dict) or data.keys() - form_class.base_fields.keys()
            or any(not isinstance(value, str) and not (key == "repeat_days" and type(value) is int)
                   for key, value in data.items())):
        return json_error("invalid_fields", 400)
    form = form_class(data)
    errors = form.errors
    for field in ("due_time", "revisit_time"):
        value = data.get(field)
        if value and not re.fullmatch(r"[0-9]{2}:[0-9]{2}", value):
            form.add_error(field, "Die Uhrzeit muss im Format HH:MM angegeben werden.")
    if errors:
        return JsonResponse({"errors": errors}, status=400)
    if form_class is TaskForm:
        result = form.save(commit=False)
        result.owner = request.agent_user
        services.save_task(result)
    else:
        result = services.notify(request.agent_user, source="agent", **form.cleaned_data)
    return JsonResponse({"id": result.pk}, status=201)


@agent_endpoint("tasks.create")
@require_POST
def create_task(request):
    return submit(request, TaskForm)


@agent_endpoint("tasks.notify")
@require_POST
def create_notification(request):
    return submit(request, NotificationForm)
