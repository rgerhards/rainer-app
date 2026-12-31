import json
from datetime import timedelta
from urllib.parse import urlsplit
from uuid import UUID

from django.apps import apps
from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST
from fido2.server import Fido2Server
from fido2.webauthn import (
    AttestationConveyancePreference,
    AttestedCredentialData,
    AuthenticationResponse,
    AuthenticatorAttachment,
    AuthenticatorData,
    PublicKeyCredentialRpEntity,
    PublicKeyCredentialUserEntity,
    RegistrationResponse,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from core.branding import APP_NAME

from .models import Account, Challenge, Enrollment, SecurityKey
from .services import (
    audit,
    current_enrollment,
    digest,
    fresh,
    invalidate,
    lock_account,
    rate_limited,
    start_authenticated_session,
)

UV_REQUIRED = UserVerificationRequirement.REQUIRED
CHALLENGE_LIFETIME = timedelta(seconds=90)
REJECTION_MESSAGES = {
    "rejected": "Sicherheitsschlüssel-Vorgang fehlgeschlagen.",
    "forbidden": "Dieser Sicherheitsschlüssel-Vorgang ist derzeit nicht verfügbar.",
    "rate_limited": "Zu viele Anfragen. Bitte später erneut versuchen.",
    "invalid_label": "Gib dem Sicherheitsschlüssel einen Namen.",
    "challenge_unavailable": "Der Vorgang ist nicht mehr gültig. Bitte starte ihn erneut.",
    "backup_eligibility": "Wähle für einen synchronisierbaren Passkey einen unterstützten Passwortmanager.",
}
CEREMONY_ERRORS = (
    AssertionError, KeyError, TypeError, ValueError, IndexError,
    OSError, AttributeError, RecursionError, RequestDataTooBig,
)


def server():
    origin = settings.WEBAUTHN_ORIGIN
    rp_id = settings.WEBAUTHN_RP_ID
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "https"
        or not rp_id
        or parsed.hostname != rp_id
        or origin != f"https://{parsed.netloc}"
        or parsed.username is not None
    ):
        raise ValueError("WebAuthn requires the configured HTTPS host as RP ID.")
    service = Fido2Server(
        PublicKeyCredentialRpEntity(id=rp_id, name=APP_NAME),
        attestation=AttestationConveyancePreference.NONE,
        verify_origin=lambda supplied: supplied == origin,
    )
    service.timeout = int(CHALLENGE_LIFETIME.total_seconds() * 1000)
    return service


def rejected(code="rejected", status=400):
    return JsonResponse({"error": REJECTION_MESSAGES[code], "code": code}, status=status)


def session_scope(request):
    if not request.session.session_key:
        request.session.create()
    return digest(request.session.session_key)


def ceremony_payload(request):
    body = request.body
    if len(body) > 65536:
        raise ValueError("WebAuthn response exceeds 64 KiB.")
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError("WebAuthn expects a JSON object.")
    return payload


def registration_context(request):
    enrollment = current_enrollment(request)
    if enrollment:
        if enrollment.recovery_receipt:
            return None, None
        return enrollment.account, enrollment
    account = getattr(request, "account", None)
    if account and fresh(request):
        return account, None
    return None, None


def candidate_keys(account, enrollment):
    return SecurityKey.objects.filter(account=account, enrollment=enrollment, revoked=False)


@never_cache
@require_POST
@sensitive_variables("body")
def begin(request, purpose):
    if not request.is_secure():
        return rejected("forbidden", 403)
    account = getattr(request, "account", None)
    enrollment = None
    if purpose in ("register", "test"):
        account, enrollment = registration_context(request)
        if account is None:
            return rejected("forbidden", 403)
    elif purpose != "login" or (request.session.get("enrollment") and account is None):
        return rejected("forbidden", 403)

    if rate_limited(request, "webauthn_begin", account):
        return rejected("rate_limited", 429)
    try:
        body = ceremony_payload(request)
        service = server()
        details = {
            "account": account.pk if account else None,
            "epoch": account.epoch if account else None,
            "enrollment": enrollment.pk if enrollment else None,
        }
        if purpose == "register":
            label = body.get("label", "").strip()
            if not 1 <= len(label) <= 80:
                return rejected("invalid_label")
            kind = body.get("kind", "hardware")
            if kind not in ("hardware", "passkey"):
                return rejected()
            backup_eligible = kind == "passkey"
            if account.emergency and backup_eligible:
                return rejected("forbidden", 403)
            keys = SecurityKey.objects.filter(revoked=False)
            if enrollment is not None:
                keys = keys.exclude(account=account, enrollment__isnull=True)
            options, state = service.register_begin(
                PublicKeyCredentialUserEntity(
                    id=account.handle.bytes, name=account.user.username,
                    display_name=account.user.username,
                ),
                credentials=[AttestedCredentialData(bytes(key.credential)) for key in keys],
                user_verification=UV_REQUIRED,
                resident_key_requirement=ResidentKeyRequirement.REQUIRED,
                authenticator_attachment=(
                    None if backup_eligible else AuthenticatorAttachment.CROSS_PLATFORM
                ),
            )
            details["label"] = label
            details["backup_eligible"] = backup_eligible
        else:
            if purpose == "test":
                key = candidate_keys(account, enrollment).filter(
                    pk=int(body["key"]), tested_at__isnull=True
                ).first()
                if not key:
                    return rejected()
                details["key"] = key.pk
            # Test the selected key using the same discoverable request as login.
            options, state = service.authenticate_begin(user_verification=UV_REQUIRED)
    except CEREMONY_ERRORS:
        return rejected()

    scope = session_scope(request)
    now = timezone.now()
    Challenge.objects.filter(expires_at__lte=now).delete()
    challenge = Challenge.objects.create(
        purpose=purpose, session_hash=scope, details={**details, "state": state},
        expires_at=now + CHALLENGE_LIFETIME,
    )
    return JsonResponse({"challenge_id": str(challenge.pk), **dict(options)})


def consume_challenge(request, purpose, identifier):
    if not request.session.session_key:
        return None
    with transaction.atomic():
        challenge = Challenge.objects.select_for_update().filter(
            pk=UUID(identifier), purpose=purpose, session_hash=session_scope(request),
            expires_at__gt=timezone.now(),
        ).first()
        if challenge:
            challenge.delete()
        return challenge


def check_client_data(client_data):
    data = json.loads(bytes(client_data))
    if data.get("crossOrigin", False) is not False or "topOrigin" in data:
        raise ValueError("Embedded WebAuthn is disabled.")


def backup_eligibility(data):
    eligible = bool(data.flags & AuthenticatorData.FLAG.BE)
    if not eligible and data.flags & AuthenticatorData.FLAG.BS:
        raise ValueError("Invalid credential backup flags.")
    return eligible


def register(account, enrollment, details, credential):
    expected_eligibility = details.get("backup_eligible", False)
    if account.emergency and expected_eligibility:
        return rejected("forbidden", 403)
    response = RegistrationResponse.from_dict(credential)
    check_client_data(response.response.client_data)
    data = server().register_complete(details["state"], response)
    registered_credential = data.credential_data
    if registered_credential.credential_id != response.raw_id:
        raise ValueError("The credential ID does not match.")
    eligible = backup_eligibility(data)
    if eligible != expected_eligibility:
        return rejected("backup_eligibility" if expected_eligibility else "rejected")
    with transaction.atomic():
        key = SecurityKey.objects.create(
            account=account, enrollment=enrollment, credential=bytes(registered_credential),
            credential_hash=digest(registered_credential.credential_id), counter=data.counter,
            label=details["label"], backup_eligible=eligible,
        )
    audit("key_registered_pending", account, account)
    destination = reverse("accounts:setup" if enrollment else "accounts:security")
    return JsonResponse({"redirect": f"{destination}?pruefen={key.pk}"})


def verified_assertion(response, state, account, key):
    if response.response.user_handle != account.handle.bytes:
        raise ValueError("The user handle does not match.")
    check_client_data(response.response.client_data)
    server().authenticate_complete(
        state, [AttestedCredentialData(bytes(key.credential))], response,
    )
    data = response.response.authenticator_data
    eligible = backup_eligibility(data)
    if eligible != key.backup_eligible or (account.emergency and eligible):
        raise ValueError("The credential backup eligibility is invalid.")
    # Copies of a synced credential need not share a signature counter.
    if eligible:
        return
    if (
        (key.counter or data.counter) and data.counter <= key.counter
    ):
        raise ValueError("The key counter is invalid.")
    key.counter = data.counter
    key.save(update_fields=["counter"])


def locked_context(request, details):
    candidate, enrollment = registration_context(request)
    if not candidate or candidate.pk != details["account"]:
        return None, None
    account = lock_account(candidate.pk)
    if account.epoch != details["epoch"]:
        return None, None
    if enrollment:
        if enrollment.pk != details["enrollment"]:
            return None, None
        enrollment = Enrollment.objects.filter(
            pk=enrollment.pk, account=account, recovery_receipt="",
            expires_at__gt=timezone.now(),
        ).first()
        return (account, enrollment) if enrollment else (None, None)
    if details["enrollment"] is not None or not account.user.is_active:
        return None, None
    return account, None


def invalidate_after_key_verification(account):
    """Caller holds the account lock inside the key verification transaction."""
    previous_epoch = account.epoch
    invalidate(account)
    if not account.emergency and apps.is_installed("lunch"):
        # A paired token outlives its original one-time code's expiry.
        account.mobiledevice_set.filter(
            account_epoch=previous_epoch, paired_at__isnull=False,
            token_digest__isnull=False,
        ).update(account_epoch=account.epoch)


def resolve_login(request, details, response):
    key = SecurityKey.objects.filter(
        credential_hash=digest(response.raw_id), enrollment__isnull=True,
        revoked=False, tested_at__isnull=False,
    ).first()
    if not key or (details["account"] is not None and key.account_id != details["account"]):
        return rejected()
    if request.user.is_authenticated and key.account.user_id != request.user.pk:
        return rejected()
    if rate_limited(request, "webauthn_finish", key.account):
        # A credential-specific throttle must not identify an eligible credential.
        return rejected()
    with transaction.atomic():
        account = lock_account(key.account_id)
        key = candidate_keys(account, None).filter(pk=key.pk, tested_at__isnull=False).first()
        if (
            not key
            or not account.user.is_active
            or (details["epoch"] is not None and details["epoch"] != account.epoch)
        ):
            return rejected()
        verified_assertion(response, details["state"], account, key)
        method = "passkey" if key.backup_eligible else "yubikey"
        audit("login_passkey" if key.backup_eligible else "login_yubikey", account, account)
    start_authenticated_session(request, account, method)
    destination = "accounts:emergency" if account.emergency else "accounts:security"
    if details["account"] is None and not account.emergency:
        return JsonResponse({"redirect": reverse(settings.LOGIN_REDIRECT_URL)})
    return JsonResponse({"redirect": reverse(destination)})


@never_cache
@require_POST
@sensitive_variables("body")
def complete(request, purpose):
    if not request.is_secure():
        return rejected("forbidden", 403)
    try:
        body = ceremony_payload(request)
        challenge = consume_challenge(request, purpose, body["challenge_id"])
        if not challenge:
            return rejected("challenge_unavailable")
        details = challenge.details
        if purpose == "login":
            response = AuthenticationResponse.from_dict(body["credential"])
            return resolve_login(request, details, response)
        with transaction.atomic():
            account, enrollment = locked_context(request, details)
            if account is None:
                return rejected("forbidden", 403)
            if purpose == "register":
                return register(account, enrollment, details, body["credential"])
            elif purpose == "test":
                key = candidate_keys(account, enrollment).get(
                    pk=details["key"], tested_at__isnull=True
                )
                response = AuthenticationResponse.from_dict(body["credential"])
                verified_assertion(response, details["state"], account, key)
                key.tested_at = timezone.now()
                key.save(update_fields=["tested_at"])
                audit("key_verified", account, account)
                if enrollment is None:
                    invalidate_after_key_verification(account)
    except (*CEREMONY_ERRORS, Account.DoesNotExist, SecurityKey.DoesNotExist, IntegrityError):
        return rejected()

    if purpose == "test" and enrollment is None:
        return JsonResponse({"redirect": reverse("accounts:login")})
    return JsonResponse({"reload": True})
