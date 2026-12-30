from django.db.models import Exists, F, OuterRef, Q

from .models import DraftShare, PlanningDraft, VacationShare


def editable_drafts(user):
    ideas = DraftShare.objects.filter(draft_id=OuterRef("pk"), recipient=user, role="write")
    trips = VacationShare.objects.filter(vacation_id=OuterRef("vacation_id"), recipient=user, role="write")
    return PlanningDraft.objects.filter(
        Q(vacation=None) | Q(vacation__source__owner_id=F("space__owner_id"))
    ).filter(Q(space__owner=user) | (Q(vacation=None) & Exists(ideas)) | Exists(trips))
