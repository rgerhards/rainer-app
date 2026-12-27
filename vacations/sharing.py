from django.contrib.auth import get_user_model
from django.db.models import Exists, F, OuterRef, Q
from django.db.models.functions import Coalesce

from .models import Vacation, VacationComment, VacationCommentShare, VacationShare


OWNER = "owner"
ROLE_LABELS = {OWNER: "Eigentümer", **dict(VacationShare.Role.choices)}


def person_name(user):
    return user.get_full_name() or user.get_username()


def role_for(vacation, user):
    if not user.is_authenticated or not user.is_active:
        return None
    if vacation.source.owner_id == user.pk:
        return OWNER
    return vacation.shares.filter(recipient=user).values_list("role", flat=True).first()


def can_edit(vacation, user):
    return role_for(vacation, user) in (OWNER, VacationShare.Role.WRITE)


def accessible_trips(user):
    if not user.is_authenticated or not user.is_active:
        return Vacation.objects.none()
    received = VacationShare.objects.filter(vacation_id=OuterRef("pk"), recipient=user)
    return Vacation.objects.filter(Q(source__owner=user) | Exists(received))


def member_accounts(vacation):
    recipients = vacation.shares.values_list("recipient_id", flat=True)
    return get_user_model().objects.filter(
        Q(pk=vacation.source.owner_id) | Q(pk__in=recipients), is_active=True,
    ).order_by("first_name", "username", "pk")


def owned_comments(user):
    return VacationComment.objects.filter(Q(author=user) | Q(author__isnull=True, vacation__source__owner=user))


def trip_comment_scope(vacation):
    return Q(vacation=vacation) | Q(guest_vacation=vacation)


def visible_comments(vacation, user):
    comments = VacationComment.objects.filter(trip_comment_scope(vacation)).order_by(
        F("day").asc(nulls_first=True), "pk",
    )
    if role_for(vacation, user) is None:
        return comments.none()
    author_is_member = VacationShare.objects.filter(vacation=vacation, recipient_id=OuterRef("author_id"))
    explicitly_shared = VacationCommentShare.objects.filter(comment_id=OuterRef("pk"), recipient=user)
    return comments.filter(
        Q(author=user) | Q(author__isnull=True, vacation__source__owner=user)
        | (Q(author__is_active=True) & (Q(author_id=vacation.source.owner_id) | Exists(author_is_member))
           & Exists(explicitly_shared)),
    ).select_related("author", "vacation__source__owner")


def outgoing_shares(user):
    return VacationShare.objects.filter(vacation__source__owner=user).select_related(
        "vacation", "recipient",
    ).order_by("vacation__destination", "recipient__username", "pk")


def incoming_personal_shares(user):
    """Include personal grants to the trip owner as well as grants between guests."""
    from .location_models import VacationLocationShare

    trips = accessible_trips(user)
    texts = VacationCommentShare.objects.filter(recipient=user, comment__author__is_active=True).annotate(
        trip_id=Coalesce("comment__vacation_id", "comment__guest_vacation_id"),
        sender_id=F("comment__author_id"),
    ).select_related("comment__author", "comment__vacation", "comment__guest_vacation")
    locations = VacationLocationShare.objects.filter(recipient=user, owner__is_active=True).annotate(
        trip_id=F("vacation_id"), sender_id=F("owner_id"),
    ).defer("segments").select_related("vacation", "owner")
    member = trips.filter(pk=OuterRef("trip_id")).filter(
        Q(source__owner_id=OuterRef("sender_id")) | Q(shares__recipient_id=OuterRef("sender_id")),
    )
    return {"comments": texts.filter(Exists(member)), "locations": locations.filter(Exists(member))}


def outgoing_comment_shares(user):
    return VacationCommentShare.objects.filter(comment__author=user).filter(
        Q(comment__vacation__isnull=False) | Q(comment__guest_vacation__isnull=False),
    ).select_related("comment__vacation", "comment__guest_vacation", "recipient").order_by("recipient__username", "pk")
