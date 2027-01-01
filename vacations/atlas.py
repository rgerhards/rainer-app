from base64 import b64encode
from collections import Counter

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.utils.safestring import mark_safe
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from markdown_it import MarkdownIt

from .atlas_examples import EXAMPLES
from .atlas_forms import DestinationForm, EntryForm, IdeaForm, QuickLinkForm
from .models import AtlasEntry, AtlasLink, Destination, PlanningDraft, Vacation, VacationShare
from .sharing_views import _named_recipient
from .sharing import OWNER, accessible_trips, can_edit, role_for


def _supplement(dest, sample, *, save=False):
    """Offer missing material and reclassify only unchanged legacy examples."""
    entries = dest.entries.defer("picture")
    if save:
        entries = entries.select_for_update()
    existing = {entry.title: entry for entry in entries}
    changes = 0
    for row in sample["entries"]:
        entry = existing.get(row["title"])
        if not entry:
            changes += 1
            if save:
                dest.entries.create(**row)
        elif entry.version == 1 and entry.source == row["source"] and entry.kind != row["kind"]:
            changes += 1
            if save:
                entry.kind = row["kind"]
                entry.version += 1
                entry.save(update_fields=["kind", "version", "updated"])
    return changes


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


def _save_link(user, form, dest, vacation):
    target = form.cleaned_data.get("target", "")
    idea = None
    if target.startswith("trip-"):
        vacation = get_object_or_404(Vacation.objects.select_for_update(), pk=target[5:])
    elif target.startswith("goal-"):
        dest = get_object_or_404(Destination, owner=user, draft__isnull=True, pk=target[5:])
    elif target.startswith("idea-"):
        idea = get_object_or_404(PlanningDraft.objects.select_for_update(), pk=target[5:])
        if idea.space.owner_id != user.pk and not idea.shares.filter(recipient=user, role="write").exists():
            raise Http404
        dest = idea.space
    if vacation:
        if not can_edit(vacation, user):
            raise Http404
        url = reverse("vacations:atlas_plan", args=[vacation.pk])
        entries = vacation.plan_entries
    else:
        if not dest:
            dest, _ = Destination.objects.get_or_create(
                owner=user, example="private-inbox", defaults={"title": "Merkliste"}
            )
        dest = get_object_or_404(Destination.objects.select_for_update(), pk=dest.pk)
        url = reverse("vacations:atlas_goal", args=[dest.pk])
        idea = PlanningDraft.objects.filter(space=dest).first()
        entries = dest.entries
    fields = form.entry_fields()
    existing = entries.filter(source=fields["source"]).first()
    if not vacation and not existing and idea:
        existing = idea.visible_entries().filter(source=fields["source"]).first()
    if vacation and not existing:
        existing = AtlasEntry.objects.filter(
            links__vacation=vacation, destination__owner_id=vacation.source.owner_id, source=fields["source"]
        ).first()
    entry = existing or entries.create(**fields)
    return f"{url}#entry-{entry.pk}", bool(existing)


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
    if post and trip:
        trips = trips.select_for_update(of=("self",))
    if post and action == "goal":
        list(goals.select_for_update().order_by("pk"))
    drafts = PlanningDraft.objects.select_related("space", "guide")
    if post:
        drafts = drafts.select_for_update(of=("self",))
    draft = drafts.filter(space_id=goal).first() if goal else None
    dest = draft.space if draft else (get_object_or_404(goals, pk=goal) if goal else None)
    vacation = get_object_or_404(trips, pk=trip) if trip else None
    owner = not vacation or role_for(vacation, user) == OWNER
    write = not vacation or can_edit(vacation, user)
    if draft:
        owner = dest.owner_id == user.pk
        role = OWNER if owner else draft.shares.filter(recipient=user).values_list("role", flat=True).first()
        if not role or (not owner and action not in (None, "entry", "quick_link", "favorite", "focus")):
            raise Http404
        write = role in (OWNER, VacationShare.Role.WRITE)
        if action in ("goal", "associate", "detach", "new_draft"):
            raise Http404
    back = request.path
    context = {"dest": dest, "trip": vacation, "owner": owner, "write": write, "draft": draft}
    if draft and post and action == "focus":
        topic = data.get("topic")
        if not write or topic not in AtlasEntry.Kind.values:
            raise Http404
        focus = set(draft.focus)
        if data.get("active") == "yes":
            focus.add(topic)
        else:
            focus.discard(topic)
        draft.focus = sorted(focus)
        draft.save(update_fields=["focus"])
        return redirect(f"{back}?topics=1#topics")
    if dest and not draft and dest.example:
        sample = next((s for s in EXAMPLES if s["title"] == dest.example), None)
        if sample:
            if post and action == "supplement":
                locked = goals.select_for_update().get(pk=goal)
                _supplement(locked, sample, save=True)
                messages.success(request, "Reiseführer ergänzt.")
                return redirect(back)
            context["supplement"] = _supplement(dest, sample)
    if not vacation and not draft and action == "new_draft":
        form = IdeaForm(
            request.POST if post else None,
            instance=Destination(owner=user),
            initial={"title": dest.title if dest else ""},
        )
        if post and form.is_valid():
            space = form.save()
            draft = PlanningDraft.objects.create(space=space, guide=dest)
            return redirect("vacations:itinerary", draft.pk)
        return render(
            request,
            "vacations/atlas_edit.html",
            {
                "form": form,
                "back": back,
                "title": "Reiseidee anlegen",
            },
        )
    if draft and action == "edit_idea":
        form = IdeaForm(request.POST if post else None, instance=dest)
        return _edit(request, form, "Reiseidee bearbeiten", back)
    if draft and post and action == "guide":
        draft.show_as_guide = data.get("show") == "yes"
        draft.save(update_fields=["show_as_guide"])
        return redirect(back)
    if dest and post and action == "select_draft":
        selected = get_object_or_404(drafts.exclude(space=dest), space__owner=user, pk=_id(data, "draft"))
        selected.selections.add(get_object_or_404(dest.entries, pk=_id(data, "entry")))
        messages.success(request, "Original mit der Planung verknüpft.")
        return redirect(back)
    if draft and post and action == "unselect":
        draft.selections.remove(_id(data, "entry"))
        return redirect(back)
    if draft and post and action in ("invite", "withdraw"):
        if action == "withdraw":
            get_object_or_404(draft.shares, pk=_id(data, "share")).delete()
        else:
            recipient = _named_recipient(data.get("username", "").strip(), user)
            if not recipient or data.get("role") not in VacationShare.Role.values:
                messages.error(request, "Bitte Konto und Berechtigung prüfen.")
            else:
                draft.shares.update_or_create(recipient=recipient, defaults={"role": data["role"]})
                messages.success(request, "Planungsfreigabe gespeichert.")
        return redirect(back)
    saving_link = post and action == "quick_link"
    if saving_link and not write:
        raise Http404
    quick = QuickLinkForm(
        request.POST if saving_link else None, overview_user=user if not (dest or vacation) else None
    )
    context["quick"] = quick
    if saving_link and quick.is_valid():
        location, duplicate = _save_link(user, quick, dest, vacation)
        messages.success(request, "Link bereits vorhanden." if duplicate else "Link gespeichert.")
        return redirect(location)
    if not vacation and action == "goal":
        form = DestinationForm(user, request.POST if post else None, instance=dest or Destination(owner=user))
        return _edit(request, form, "Reiseziel bearbeiten" if dest else "Reiseziel anlegen", back)
    if not vacation and not dest:
        if post and not saving_link:
            if action != "seed":
                raise Http404
            _seed(user)
            return redirect(back)
        context.update(
            goals=goals.filter(Q(draft__isnull=True) | Q(draft__show_as_guide=True))
            .select_related("parent", "draft")
            .annotate(total=Count("entries", distinct=True) + Count("draft__selections", distinct=True)),
            plans=PlanningDraft.objects.select_related("space")
            .filter(Q(space__owner=user) | Q(shares__recipient=user))
            .distinct(),
            trips=trips.select_related("source"),
            seeded=goals.filter(example__in=[sample["title"] for sample in EXAMPLES]).count()
            == len(EXAMPLES),
        )
        return render(request, "vacations/atlas.html", context)

    if draft:
        entries = draft.visible_entries()
        if owner:
            context["own"] = own
            context["ideas"] = drafts.filter(space__owner=user).exclude(pk=draft.pk)
    elif dest:
        entries = dest.entries.all()
        context.update(history=dest.vacations.filter(source__owner=user), own=own)
        context["plans"] = drafts.filter(guide=dest, space__owner=user)
        context["ideas"] = drafts.filter(space__owner=user)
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
            if entry.destination_id != goal:
                raise Http404
        else:
            entry = AtlasEntry(destination=dest, vacation=vacation)
        if not entry.pk and request.GET.get("kind") in AtlasEntry.Kind.values:
            entry.kind = request.GET["kind"]
        form = EntryForm(request.POST if post else None, request.FILES, instance=entry)
        if dest:
            form.fields.pop("day")
        return _edit(request, form, "Eintrag bearbeiten" if entry.pk else "Eintrag anlegen", back)
    if post and not saving_link:
        if dest and action in ("associate", "detach", "grant", "revoke"):
            target = get_object_or_404(own.select_for_update(), pk=_id(data, "trip"))
            if action == "associate":
                dest.vacations.add(target)
            elif action == "detach":
                dest.vacations.remove(target)
            else:
                entry = get_object_or_404(dest.entries.select_for_update(), pk=_id(data, "entry"))
                if action == "grant":
                    AtlasLink.objects.get_or_create(entry=entry, vacation=target)
                    messages.success(request, "Original mit der Reise verknüpft.")
                else:
                    entry.links.filter(vacation=target).delete()
            return redirect(back)
        if (
            dest
            and action == "delete_goal"
            and not (draft and (draft.vacation_id or hasattr(draft, "itinerary")
                                or draft.stages.exists() or draft.documents.exists()
                                or draft.planning_tasks.exists()))
            and not dest.drafts.exists()
            and not dest.entries.exists()
            and not dest.children.exists()
        ):
            dest.delete()
            return redirect("vacations:atlas")
        entry = get_object_or_404(entries.select_for_update(of=("self",)), pk=_id(data, "entry"))
        if action == "favorite":
            if entry.favorites.filter(pk=user.pk).exists():
                entry.favorites.remove(user)
            else:
                entry.favorites.add(user)
        elif action == "delete" and owner and entry.destination_id == goal:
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
    counts = Counter(entries.values_list("kind", flat=True))
    kind = request.GET.get("kind")
    if kind not in AtlasEntry.Kind.values:
        kind = None
    if kind:
        entries = entries.filter(kind=kind)
        quick.initial["kind"] = kind
    if request.GET.get("stars"):
        entries = entries.filter(pk__in=starred)
    days = dict(vacation.atlas_links.values_list("entry_id", "day")) if vacation else {}
    grants = {}
    if dest:
        for link in AtlasLink.objects.filter(
            entry__destination=dest, vacation__source__owner=user
        ).select_related("vacation"):
            grants.setdefault(link.entry_id, []).append(link.vacation)
        if owner:
            entries = entries.prefetch_related("selected_by_drafts__space")
    rows = list(entries.order_by("pk"))
    for entry in rows:
        entry.starred = entry.pk in starred
        if entry.picture:
            entry.jpeg = b64encode(entry.picture).decode("ascii")
        entry.content = _markdown(entry.body)
        entry.linked = entry.destination_id != goal
        entry.planned = days.get(entry.pk, entry.day)
        if dest:
            entry.grants = grants.get(entry.pk, [])
    if vacation:
        rows.sort(key=lambda item: (item.planned is None, item.planned))
    else:
        rows.sort(key=lambda item: AtlasEntry.Kind.values.index(item.kind))
    context["topics"] = [
        (key, label, counts[key], bool(draft and key in draft.focus))
        for key, label in AtlasEntry.Kind.choices
    ]
    context.update(entries=rows, kind=kind)
    return render(request, "vacations/atlas.html", context)
