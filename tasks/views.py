from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Case, F, Q, When
from django.db.models.functions import Coalesce
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import services
from .forms import TaskForm
from .models import Task


LISTS = {
    "today": ("Heute", "Für heute stehen keine Aufgaben an."),
    "overdue": ("Überfällig", "Du hast keine überfälligen Aufgaben."),
    "upcoming": ("Demnächst", "Für später sind keine Aufgaben geplant."),
    "capture": ("Eingang", "Im Eingang sind keine Aufgaben ohne Termin."),
    "completed": ("Erledigt", "Du hast noch keine Aufgaben erledigt."),
}
TASK_ACTIONS = {"done": services.complete, "tomorrow": services.tomorrow}
ACTION_MESSAGES = {
    "read": "Als gelesen markiert.",
    "done": "Aufgabe erledigt.",
    "tomorrow": "Aufgabe auf morgen verschoben.",
}


def _list_url(section):
    return f"{reverse('tasks:index')}?liste={section}"


def _task_section(task, today):
    if task.revisit and task.revisit > today:
        return "upcoming"
    if task.due and task.due < today:
        return "overdue"
    if task.revisit or task.due == today:
        return "today"
    return "upcoming" if task.due else "capture"


def _tasks_for_section(owner, section, today):
    tasks = Task.objects.filter(owner=owner)
    if section == "completed":
        return tasks.filter(completed_at__isnull=False).order_by("-completed_at", "-pk")
    tasks = tasks.filter(completed_at__isnull=True)
    actionable = Q(revisit__isnull=True) | Q(revisit__lte=today)
    if section == "today":
        pending = Q(due__isnull=True) | Q(due__gte=today)
        planned = Q(due=today) | Q(revisit__lte=today)
        return tasks.filter(actionable & pending & planned).order_by(
            F("due").asc(nulls_last=True), "pk"
        )
    if section == "overdue":
        return tasks.filter(actionable, due__lt=today).order_by("due", "pk")
    if section == "upcoming":
        return tasks.filter(
            Q(revisit__gt=today) | Q(revisit__isnull=True, due__gt=today)
        ).order_by(Coalesce("revisit", "due"), "pk")
    return tasks.filter(due__isnull=True, revisit__isnull=True).order_by("-pk")


def _section_for_request(request):
    section = request.GET.get("liste")
    return section if section in LISTS else "today"


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@sensitive_post_parameters()
def index(request):
    section = _section_for_request(request)
    today = timezone.localdate()
    form = TaskForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        task = form.save(commit=False)
        task.owner = request.user
        services.save_task(task)
        messages.success(request, "Aufgabe hinzugefügt.")
        return redirect(_list_url(_task_section(task, today)))
    rows = _tasks_for_section(request.user, section, today)
    page = Paginator(rows, 30).get_page(request.GET.get("seite"))
    label, empty = LISTS[section]
    counts = {
        key: page.paginator.count if key == section else _tasks_for_section(request.user, key, today).count()
        for key in ("capture", "overdue", "today")
    }
    now = timezone.now()
    return render(request, "tasks/index.html", {
        "form": form,
        "page": page,
        "unread": services.active_notifications(request.user, now=now).filter(
            at__lte=now, read_at__isnull=True
        ).count(),
        "sections": [(key, title, _list_url(key), counts.get(key)) for key, (title, _) in LISTS.items()],
        "section": section,
        "section_name": label,
        "empty": empty,
    })


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@sensitive_post_parameters()
def edit(request, pk):
    tasks = Task.objects.filter(owner=request.user, completed_at__isnull=True)
    section = _section_for_request(request)
    if request.method == "POST":
        with transaction.atomic():
            task = get_object_or_404(tasks.select_for_update(), pk=pk)
            form = TaskForm(request.POST, instance=task)
            if form.is_valid():
                services.save_task(form.save(commit=False))
                messages.success(request, "Aufgabe gespeichert.")
                return redirect(_list_url(_task_section(task, timezone.localdate())))
    else:
        task = get_object_or_404(tasks, pk=pk)
        form = TaskForm(instance=task)
    return render(request, "tasks/edit.html", {"form": form, "back_url": _list_url(section)})


@login_required
@never_cache
@require_POST
def task_action(request, pk):
    action = request.POST.get("action")
    if action not in TASK_ACTIONS:
        return HttpResponseBadRequest()
    task = get_object_or_404(Task, owner=request.user, pk=pk)
    if TASK_ACTIONS[action](task) is not None:
        messages.success(request, ACTION_MESSAGES[action])
    else:
        messages.info(request, "Die Aufgabe wurde inzwischen erledigt oder entfernt.")
    return redirect(_list_url(_section_for_request(request)))


@login_required
@never_cache
@require_safe
def inbox(request):
    now = timezone.now()
    notes = services.active_notifications(request.user, now=now).filter(at__lte=now)
    notes = notes.select_related("task").order_by(
        Case(When(read_at__isnull=True, then=0), default=1), "-at", "-pk"
    )
    page = Paginator(notes, 30).get_page(request.GET.get("seite"))
    return render(request, "tasks/inbox.html", {"page": page})


@login_required
@never_cache
@require_POST
def notification_action(request, pk):
    action = request.POST.get("action")
    if action not in ACTION_MESSAGES:
        return HttpResponseBadRequest()
    if services.act(request.user, pk, request.POST.get("version"), action):
        messages.success(request, ACTION_MESSAGES[action])
    else:
        messages.info(request, "Die Benachrichtigung wurde inzwischen geändert oder ist abgelaufen.")
    return redirect("tasks:inbox")
