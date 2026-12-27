from base64 import b64encode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from markdown_it import MarkdownIt

from .atlas_examples import EXAMPLES
from .atlas_forms import DestinationForm, EntryForm
from .models import AtlasEntry, AtlasLink, Destination, Vacation
from .sharing import OWNER, accessible_trips, can_edit, role_for


def _markdown(text):
    # No raw HTML, embedded remote images or unsafe link protocols.
    parser = MarkdownIt("commonmark", {"html": False}).disable("image")
    return mark_safe(parser.render(text))


def _id(data, field):
    value = data.get(field, "")
    if not value.isascii() or not value.isdigit() or len(value) > 18:
        raise Http404
    return int(value)


def _edit(request, form, title, back):
    if request.method == "POST":
        current = form.instance.version
        if form.instance.pk and request.POST.get("version") != str(current):
            messages.error(request, "Inzwischen geändert. Bitte öffne den aktuellen Eintrag erneut.")
            return redirect(back)
        if form.is_valid():
            if form.instance.pk:
                form.instance.version += 1
            obj = form.save()
            if isinstance(obj, Destination):
                return redirect("vacations:atlas_goal", goal=obj.pk)
            return redirect(f"{back}#entry-{obj.pk}")
    return render(request, "vacations/atlas_edit.html", {"form": form, "title": title, "back": back})


def _seed(user):
    for sample in EXAMPLES:
        goal, created = Destination.objects.get_or_create(
            owner=user,
            example=sample["title"],
            defaults={"title": sample["title"], "description": sample["description"]},
        )
        if created:
            for row in sample["entries"]:
                goal.entries.create(**row)


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@transaction.atomic
def atlas(request, goal=None, trip=None):
    user = request.user
    post = request.method == "POST"
    data = request.POST if post else request.GET
    action = data.get("action")
    goals = Destination.objects.filter(owner=user)
    own = Vacation.objects.filter(source__owner=user)
    trips = accessible_trips(user)
    if post:
        trips = trips.select_for_update(of=("self",))
        if action == "goal":
            list(goals.select_for_update().order_by("pk"))
    dest = get_object_or_404(goals, pk=goal) if goal else None
    vacation = get_object_or_404(trips, pk=trip) if trip else None
    owner = not vacation or role_for(vacation, user) == OWNER
    write = not vacation or can_edit(vacation, user)
    back = request.path
    context = {"dest": dest, "trip": vacation, "owner": owner, "write": write, "goals": goals}
    if not vacation and action == "goal":
        form = DestinationForm(user, request.POST if post else None, instance=dest or Destination(owner=user))
        return _edit(request, form, "Reiseziel bearbeiten" if dest else "Reiseziel anlegen", back)
    if not vacation and not dest:
        if post:
            if action != "seed":
                raise Http404
            _seed(user)
            return redirect(back)
        context.update(
            goals=goals.select_related("parent").annotate(total=Count("entries")),
            trips=trips.select_related("source"),
            seeded=goals.exclude(example="").count() == len(EXAMPLES),
        )
        return render(request, "vacations/atlas.html", context)

    if dest:
        entries = dest.entries.all()
        context.update(history=dest.vacations.filter(source__owner=user), own=own)
    else:
        entries = AtlasEntry.objects.filter(
            Q(vacation=vacation)
            | Q(
                pk__in=vacation.atlas_links.values("entry_id"), destination__owner_id=vacation.source.owner_id
            )
        )
        if owner:
            context["related"] = goals.filter(vacations=vacation)
    if action == "entry":
        if not write:
            raise Http404
        if data.get("entry"):
            entry = get_object_or_404(
                entries.select_for_update(of=("self",)) if post else entries, pk=_id(data, "entry")
            )
            if vacation and entry.destination_id:
                raise Http404
        else:
            entry = AtlasEntry(destination=dest, vacation=vacation)
        form = EntryForm(request.POST if post else None, request.FILES, instance=entry)
        if dest:
            form.fields.pop("day")
        return _edit(request, form, "Eintrag bearbeiten" if entry.pk else "Eintrag anlegen", back)
    if post:
        if dest and action in ("associate", "detach", "grant", "revoke"):
            target = get_object_or_404(own.select_for_update(), pk=_id(data, "trip"))
            if action == "associate":
                dest.vacations.add(target)
            elif action == "detach":
                dest.vacations.remove(target)
            else:
                entry = get_object_or_404(entries.select_for_update(of=("self",)), pk=_id(data, "entry"))
                if action == "grant":
                    AtlasLink.objects.get_or_create(entry=entry, vacation=target)
                    messages.success(request, "Original mit der Reise verknüpft.")
                else:
                    entry.links.filter(vacation=target).delete()
            return redirect(back)
        if dest and action == "delete_goal" and not dest.entries.exists() and not dest.children.exists():
            dest.delete()
            return redirect("vacations:atlas")
        entry = get_object_or_404(entries.select_for_update(of=("self",)), pk=_id(data, "entry"))
        if action == "favorite":
            if entry.favorites.filter(pk=user.pk).exists():
                entry.favorites.remove(user)
            else:
                entry.favorites.add(user)
        elif action == "delete" and owner and not (vacation and entry.destination_id):
            if str(entry.version) != data.get("version"):
                return HttpResponseBadRequest("Eintrag wurde geändert.")
            entry.delete()
            return redirect(back)
        elif vacation and write and action == "schedule":
            link = get_object_or_404(vacation.atlas_links.select_for_update(), entry=entry)
            if (link.day.isoformat() if link.day else "") != data.get("previous"):
                return HttpResponseBadRequest("Termin wurde geändert. Bitte neu laden.")
            try:
                day = parse_date(data.get("day", ""))
            except ValueError:
                day = None
            if data.get("day") and not day:
                return HttpResponseBadRequest("Ungültiges Datum.")
            link.day = day
            link.save(update_fields=["day"])
        else:
            raise Http404
        return redirect(f"{back}#entry-{entry.pk}")

    starred = set(entries.filter(favorites=user).values_list("pk", flat=True))
    kind = request.GET.get("kind")
    if kind:
        entries = entries.filter(kind=kind)
    if request.GET.get("stars"):
        entries = entries.filter(pk__in=starred)
    days = dict(vacation.atlas_links.values_list("entry_id", "day")) if vacation else {}
    grants = {}
    if dest:
        for link in AtlasLink.objects.filter(
            entry__destination=dest, vacation__source__owner=user
        ).select_related("vacation"):
            grants.setdefault(link.entry_id, []).append(link.vacation)
    rows = list(entries.order_by("pk"))
    for entry in rows:
        entry.starred = entry.pk in starred
        if entry.picture:
            entry.jpeg = b64encode(entry.picture).decode("ascii")
        entry.content = _markdown(entry.body)
        entry.linked = entry.pk in days
        entry.planned = days.get(entry.pk, entry.day)
        if dest:
            entry.grants = grants.get(entry.pk, [])
    if vacation:
        rows.sort(key=lambda item: (item.planned is None, item.planned))
    context.update(entries=rows, kinds=AtlasEntry.Kind.choices)
    return render(request, "vacations/atlas.html", context)
