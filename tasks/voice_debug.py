"""Private, explicitly requested voice diagnostics. Never write content to application logs."""
import json
import os
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from accounts.services import encryption
from .models import VoiceDebugConsent, VoiceDebugRecord


@transaction.atomic
def set_enabled(user, enabled):
    get_user_model().objects.select_for_update().get(pk=user.pk)
    if enabled:
        VoiceDebugConsent.objects.get_or_create(owner=user)
    else:
        consent = VoiceDebugConsent.objects.select_for_update().filter(owner=user).first()
        if consent:
            consent.delete()


def configured():
    return len(os.environ.get("VOICE_DIAGNOSTIC_TOKEN", "")) >= 32


def active_consent(user):
    if user is None or not configured():
        return None
    return VoiceDebugConsent.objects.filter(owner=user).first()


@sensitive_variables()
@transaction.atomic
def record(consent, source, trace, draft, recorded_on):
    # A user may revoke and grant consent again while inference is running.
    current = VoiceDebugConsent.objects.select_for_update().filter(
        pk=consent.pk, owner_id=consent.owner_id, generation=consent.generation,
    ).first()
    if current is None:
        return
    payload = dict(source=source, trace=trace, draft=draft, recorded_on=str(recorded_on))
    VoiceDebugRecord.objects.create(
        consent=current, encrypted_data=encryption().encrypt(json.dumps(payload).encode()),
    )


def purge():
    VoiceDebugRecord.objects.filter(created_at__lte=timezone.now() - timedelta(days=30)).delete()
