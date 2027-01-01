from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Case, Count, F, Q, Value, When, Window
from django.db.models.functions import Coalesce
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.dashboard import selected_date

from . import services
from .forms import WebTaskForm
from .models import Task


LISTS = {
    "today": ("Heute", "Für heute ist aktuell nichts eingeplant."),
    "overdue": ("Überfällig", "Du hast keine überfälligen Aufgaben."),
    "upcoming": ("Demnächst", "Für später sind keine Aufgaben geplant."),
    "capture": ("Ungeplant", "Du hast keine ungeplanten Aufgaben."),
    "completed": ("Erledigt", "Du hast noch keine Aufgaben erledigt."),
}
TASK_ACTIONS = {"done": services.complete, "tomorrow": services.tomorrow}
ACTION_MESSAGES = {
    **{key: f"Erneut erinnern: {label}." for key, label in services.SNOOZE_LABELS.items()},
    "archive": "Hinweis ins Archiv verschoben.",
    "read": "Als gelesen markiert.",
    "done": "Aufgabe erledigt.",
    "tomorrow": "Aufgabe auf morgen verschoben.",
}


def _list_url(section):
    return f"{reverse('tasks:index')}?liste={section}"


def _section_rules(now):
    today, clock = now.date(), now.time()
    deferred = Q(revisit__gt=today) | Q(revisit=today, revisit_time__gt=clock)
    expired = Q(due__lt=today) | Q(due=today, due_time__lte=clock)
    return {
        "upcoming": deferred | Q(revisit__isnull=True, due__gt=today),
        "overdue": ~deferred & expired,
        "today": ~deferred & ~expired & (Q(due=today) | Q(revisit__lte=today)),
        "capture": Q(due__isnull=True, revisit__isnull=True),
    }


def _task_section(task):
    rules = _section_rules(timezone.localtime())
    return Task.objects.filter(pk=task.pk).values_list(
        Case(*(When(rule, then=Value(key)) for key, rule in rules.items())), flat=True
    ).get()


def _tasks_for_section(owner, section, now):
    tasks = Task.objects.filter(owner=owner)
    if section == "completed":
        return tasks.filter(completed_at__isnull=False).order_by("-completed_at", "-pk")
    tasks = tasks.filter(_section_rules(now)[section], completed_at__isnull=True)
    if section == "capture":
        return tasks.order_by("-pk")
    if section == "upcoming":
        return tasks.order_by(
            Coalesce("revisit", "due"),
            Case(When(revisit__isnull=False, then="revisit_time"), default="due_time").asc(nulls_first=True),
            "pk",
        )
    return tasks.order_by(F("due").asc(nulls_last=True), F("due_time").asc(nulls_last=True), "pk")


def _section_for_request(request):
    section = request.GET.get("liste")
    return section if section in LISTS else "today"


def _day_tasks(owner, day, now):
    rules = _section_rules(now)
    if day == now.date():
        on_day = Q(completed_at__isnull=True) & (rules["today"] | rules["overdue"])
    elif day < now.date():
        on_day = Q(due=day) | Q(completed_at__date=day)
    else:
        on_day = Q(completed_at__isnull=True) & (Q(due=day) | Q(revisit=day))

    return Task.objects.filter(on_day, owner=owner).annotate(
        section=Case(
            When(completed_at__isnull=False, then=Value("completed")),
            *(When(rule, then=Value(key)) for key, rule in rules.items()),
            default=Value("today"),
        ),
        preview_time=Case(
            When(revisit=day, due=day, due_time__isnull=False, then="due_time"),
            When(revisit=day, then="revisit_time"),
            default="due_time",
        ),
    ).order_by(
        F("completed_at").asc(nulls_first=True), F("due").asc(nulls_last=True),
        F("preview_time").asc(nulls_last=True), "pk",
    )


def _preview_row(task, day, today):
    if task.completed_at:
        completed = timezone.localtime(task.completed_at)
        return {
            "title": task.title, "url": _list_url("completed"), "status": "Erledigt",
            "clock": completed.time() if completed.date() == day else None,
        }

    deadline = task.due == day
    revisit = task.revisit == day and (not deadline or task.due_time is None)
    clock = task.revisit_time if revisit else task.due_time if deadline else None
    if task.section == "overdue" and day <= today:
        status = "Überfällig"
    elif revisit:
        status = "Wiedervorlage"
    else:
        status = "Fällig" if deadline else "Offen"
    return {
        "title": task.title,
        "url": f"{reverse('tasks:edit', args=[task.pk])}?liste={task.section}",
        "status": status, "clock": clock,
    }


@never_cache
@login_required
@require_safe
@sensitive_variables("tasks", "rows")
def day_preview(request):
    now = timezone.localtime()
    today = now.date()
    day = selected_date(request, today)
    tasks = list(_day_tasks(request.user, day, now)[:4])
    rows = [_preview_row(task, day, today) for task in tasks[:3]]
    details_url = _list_url(tasks[3].section) if len(tasks) > 3 else None
    response = render(request, "tasks/day_preview.html", {
        "rows": rows, "details_url": details_url,
    })
    response.headers["X-Rainer-Task-Preview"] = "1"
    return response


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@sensitive_post_parameters()
def index(request):
    section = _section_for_request(request)
    now = timezone.localtime()
    form = WebTaskForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        task = form.save(commit=False)
        task.owner = request.user
        services.save_task(task)
        messages.success(request, "Aufgabe hinzugefügt.")
        return redirect(_list_url(_task_section(task)))
    rows = _tasks_for_section(request.user, section, now)
    page = Paginator(rows, 30).get_page(request.GET.get("seite"))
    label, empty = LISTS[section]
    counts = {
        key: page.paginator.count if key == section else _tasks_for_section(request.user, key, now).count()
        for key in ("capture", "overdue", "today")
    }
    return render(request, "tasks/index.html", {
        "form": form,
        "page": page,
        "snoozes": services.SNOOZE_LABELS,
        "unplanned": _tasks_for_section(request.user, "capture", now)[:3] if section == "today" else None,
        "unplanned_count": counts["capture"],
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
            form = WebTaskForm(request.POST, instance=task)
            if form.is_valid():
                services.save_task(form.save(commit=False))
                messages.success(request, "Aufgabe gespeichert.")
                return redirect(_list_url(_task_section(task)))
    else:
        task = get_object_or_404(tasks, pk=pk)
        form = WebTaskForm(instance=task)
    return render(request, "tasks/edit.html", {"form": form, "back_url": _list_url(section)})


@login_required
@never_cache
@require_POST
def task_action(request, pk):
    action = request.POST.get("action")
    if action not in TASK_ACTIONS and action not in services.SNOOZE_LABELS:
        return HttpResponseBadRequest()
    task = get_object_or_404(Task, owner=request.user, pk=pk)
    result = services.snooze(task, action) if action in services.SNOOZE_LABELS else TASK_ACTIONS[action](task)
    if result is not None:
        messages.success(request, ACTION_MESSAGES[action])
    else:
        messages.info(request, "Die Aufgabe wurde inzwischen erledigt oder entfernt.")
    return redirect(_list_url(_section_for_request(request)))


@login_required
@never_cache
@require_safe
def due_summary(request):
    now = timezone.now()
    due = services.active_notifications(request.user, now=now).filter(
        at__lte=now, read_at__isnull=True,
    )
    latest = due.annotate(total=Window(Count("pk"))).order_by("-at", "-pk").values(
        "title", "total",
    ).first()
    return JsonResponse(latest or {"total": 0})


@login_required
@never_cache
@require_safe
def inbox(request):
    now = timezone.now()
    notes = services.active_notifications(request.user, now=now).filter(at__lte=now)
    can_archive_read = notes.filter(task__isnull=True, read_at__isnull=False).exists()
    notes = notes.select_related("task").order_by(
        Case(When(read_at__isnull=True, then=0), default=1), "-at", "-pk"
    )
    page = Paginator(notes, 30).get_page(request.GET.get("seite"))
    return render(request, "tasks/inbox.html", {
        "page": page,
        "can_archive_read": can_archive_read,
        "snoozes": services.SNOOZE_LABELS,
    })


@login_required
@never_cache
@require_safe
def notification_archive(request):
    notes = services.archived_notifications(request.user).order_by("-archived_at", "-pk")
    page = Paginator(notes, 30).get_page(request.GET.get("seite"))
    return render(request, "tasks/inbox.html", {"page": page, "show_archive": True})


@login_required
@never_cache
@require_POST
def archive_read_notifications(request):
    count = services.archive_read(request.user)
    if count == 1:
        messages.success(request, "Ein gelesener Hinweis wurde ins Archiv verschoben.")
    elif count:
        messages.success(request, f"{count} gelesene Hinweise wurden ins Archiv verschoben.")
    else:
        messages.info(request, "Es gibt keine gelesenen Hinweise zum Archivieren.")
    return redirect("tasks:inbox")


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
