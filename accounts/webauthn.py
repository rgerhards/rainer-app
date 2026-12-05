import json
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from cryptography import x509
from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST
from fido2.attestation import AttestationType, PackedAttestation
from fido2.attestation.base import InvalidAttestation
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
from OpenSSL import crypto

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
BACKUP_FLAGS = AuthenticatorData.FLAG.BE | AuthenticatorData.FLAG.BS
CEREMONY_ERRORS = (
    AssertionError, InvalidAttestation, KeyError, TypeError, ValueError, IndexError,
    OSError, AttributeError, RecursionError, RequestDataTooBig,
    crypto.Error, crypto.X509StoreContextError,
)


def verify_attestation(attestation, client_data_hash):
    allowlist = getattr(settings, "WEBAUTHN_YUBIKEY_AAGUIDS", ())
    root_paths = getattr(settings, "WEBAUTHN_YUBIKEY_ROOTS", ())
    if not allowlist or not root_paths or attestation.fmt != "packed":
        raise ValueError("Trusted YubiKey attestation required.")
    data = attestation.auth_data.credential_data
    if data is None or not data.aaguid or UUID(bytes=data.aaguid) not in {
        UUID(value) for value in allowlist
    }:
        raise ValueError("Authenticator model is not approved.")

    result = PackedAttestation().verify(
        attestation.att_stmt, attestation.auth_data, client_data_hash
    )
    if result.attestation_type != AttestationType.BASIC or not result.trust_path:
        raise ValueError("Manufacturer attestation required.")

    store = crypto.X509Store()
    for path in root_paths:
        for root in x509.load_pem_x509_certificates(Path(path).read_bytes()):
            store.add_cert(crypto.X509.from_cryptography(root))
    chain = [crypto.load_certificate(crypto.FILETYPE_ASN1, cert) for cert in result.trust_path]
    crypto.X509StoreContext(store, chain[0], chain[1:]).verify_certificate()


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
        PublicKeyCredentialRpEntity(id=rp_id, name="Persönliche Assistenz"),
        attestation=AttestationConveyancePreference.DIRECT,
        verify_origin=lambda supplied: supplied == origin,
        verify_attestation=verify_attestation,
    )
    service.timeout = 90_000
    return service


def rejected(message="YubiKey-Vorgang fehlgeschlagen.", status=400):
    return JsonResponse({"error": message}, status=status)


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
        return rejected(status=403)
    account = getattr(request, "account", None)
    enrollment = None
    if purpose in ("register", "test"):
        account, enrollment = registration_context(request)
        if account is None:
            return rejected(status=403)
    elif purpose != "login" or (request.session.get("enrollment") and account is None):
        return rejected(status=403)

    if rate_limited(request, "webauthn_begin", account):
        return rejected("Zu viele Anfragen. Bitte später erneut versuchen.", 429)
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
                return rejected("Gib dem YubiKey einen Namen.")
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
                authenticator_attachment=AuthenticatorAttachment.CROSS_PLATFORM,
            )
            details["label"] = label
        elif purpose == "test":
            key = candidate_keys(account, enrollment).filter(
                pk=int(body["key"]), tested_at__isnull=True
            ).first()
            if not key:
                return rejected()
            details["key"] = key.pk
            options, state = service.authenticate_begin(
                [AttestedCredentialData(bytes(key.credential))], UV_REQUIRED
            )
        else:
            options, state = service.authenticate_begin(user_verification=UV_REQUIRED)
    except CEREMONY_ERRORS:
        return rejected()

    scope = session_scope(request)
    now = timezone.now()
    Challenge.objects.filter(expires_at__lte=now).delete()
    challenge = Challenge.objects.create(
        purpose=purpose, session_hash=scope, details={**details, "state": state},
        expires_at=now + timedelta(seconds=90),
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


def register(account, enrollment, details, credential):
    response = RegistrationResponse.from_dict(credential)
    check_client_data(response.response.client_data)
    data = server().register_complete(details["state"], response)
    hardware_key = data.credential_data
    if data.flags & BACKUP_FLAGS or hardware_key.credential_id != response.raw_id:
        raise ValueError("Invalid hardware credential.")
    with transaction.atomic():
        SecurityKey.objects.create(
            account=account, enrollment=enrollment, credential=bytes(hardware_key),
            credential_hash=digest(hardware_key.credential_id), counter=data.counter,
            label=details["label"],
        )
    audit("key_registered_pending", account, account)


def verified_assertion(response, state, account, key):
    if response.response.user_handle not in (None, account.handle.bytes):
        raise ValueError("The user handle does not match.")
    check_client_data(response.response.client_data)
    server().authenticate_complete(
        state, [AttestedCredentialData(bytes(key.credential))], response,
    )
    data = response.response.authenticator_data
    if data.flags & BACKUP_FLAGS or (
        (key.counter or data.counter) and data.counter <= key.counter
    ):
        raise ValueError("The key counter or backup flags are invalid.")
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
        return rejected("Zu viele Anfragen. Bitte später erneut versuchen.", 429)
    with transaction.atomic():
        account = lock_account(key.account_id)
        key = candidate_keys(account, None).filter(pk=key.pk, tested_at__isnull=False).first()
        if (
            not key
            or response.response.user_handle != account.handle.bytes
            or not account.user.is_active
            or (details["epoch"] is not None and details["epoch"] != account.epoch)
        ):
            return rejected()
        verified_assertion(response, details["state"], account, key)
        audit("login_yubikey", account, account)
    start_authenticated_session(request, account, "yubikey")
    destination = "accounts:emergency" if account.emergency else "accounts:security"
    if details["account"] is None and not account.emergency:
        return JsonResponse({"redirect": reverse(settings.LOGIN_REDIRECT_URL)})
    return JsonResponse({"redirect": reverse(destination)})


@never_cache
@require_POST
@sensitive_variables("body")
def complete(request, purpose):
    if not request.is_secure():
        return rejected(status=403)
    try:
        body = ceremony_payload(request)
        challenge = consume_challenge(request, purpose, body["challenge_id"])
        if not challenge:
            return rejected()
        details = challenge.details
        if purpose == "login":
            response = AuthenticationResponse.from_dict(body["credential"])
            return resolve_login(request, details, response)
        with transaction.atomic():
            account, enrollment = locked_context(request, details)
            if account is None:
                return rejected(status=403)
            if purpose == "register":
                register(account, enrollment, details, body["credential"])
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
                    invalidate(account)
    except (*CEREMONY_ERRORS, Account.DoesNotExist, SecurityKey.DoesNotExist, IntegrityError):
        return rejected()

    if purpose == "test" and enrollment is None:
        return JsonResponse({"redirect": reverse("accounts:login")})
    return JsonResponse({"reload": True})
