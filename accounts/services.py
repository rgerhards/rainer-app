import hashlib
import hmac
import re
import secrets
import struct
import time
from base64 import b32decode, b32encode
from datetime import timedelta

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .models import Account, AttemptLimit, Enrollment, RecoveryCode, SecurityEvent

ENROLLMENT_LIFETIME = timedelta(minutes=20)
FRESH_SECONDS = 300
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,149}", re.ASCII)


def digest(value):
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def normalize_username(value):
    normalized = value.strip().lower()
    return normalized if USERNAME.fullmatch(normalized) else ""


def encryption():
    return MultiFernet([Fernet(key) for key in settings.AUTH_FERNET_KEYS])


def new_totp():
    seed = b32encode(secrets.token_bytes(20))
    return encryption().encrypt(seed)


def totp_seed(encrypted):
    return encryption().decrypt(bytes(encrypted)).decode("ascii")


def check_totp(record, code, *, field="totp"):
    encrypted = getattr(record, field)
    if not encrypted or not re.fullmatch(r"[0-9]{6}", code):
        return False

    key = b32decode(totp_seed(encrypted))
    current = int(time.time()) // 30
    for step in (current, current - 1, current + 1):
        if step <= record.last_totp:
            continue
        mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
        offset = mac[-1] & 15
        value = (struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF) % 1000000
        if hmac.compare_digest(code, f"{value:06d}"):
            record.last_totp = step
            record.save(update_fields=["last_totp"])
            return True
    return False


def audit(action, subject=None, actor=None):
    SecurityEvent.objects.create(subject=subject, actor=actor, action=action)


def rate_limited(request, scope, account=None):
    now = timezone.now()
    quotas = [(f"{scope}:ip:{request.META.get('REMOTE_ADDR', '')}", 30)]
    if account:
        quotas.append((f"{scope}:account:{account.pk}", 8))
    limited = False
    # Charge the IP first, then the account, with a consistent lock order.
    with transaction.atomic():
        for limit_key, maximum in quotas:
            bucket, _ = AttemptLimit.objects.select_for_update().get_or_create(
                key=digest(limit_key), defaults={"available_at": now + timedelta(minutes=5)}
            )
            if bucket.available_at <= now:
                bucket.count = 0
                bucket.available_at = now + timedelta(minutes=5)
            if bucket.count >= maximum:
                limited = True
                break
            bucket.count += 1
            bucket.save(update_fields=["count", "available_at"])
    return limited


def find_account(username):
    return Account.objects.select_related("user").filter(user__username=username).first()


def lock_account(account_id):
    return Account.objects.select_for_update().select_related("user").get(pk=account_id)


def password_matches(account, password):
    if account is None or not account.user.is_active:
        make_password(password)
        return False
    return check_password(password, account.user.password)


def start_authenticated_session(request, account, method):
    login(request, account.user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.cycle_key()
    request.session["account_epoch"] = account.epoch
    request.session["auth_method"] = method
    request.session["login_revision"] = account.login_revision
    request.session["auth_time"] = int(time.time())


def fresh(request, method=None):
    elapsed = int(time.time()) - request.session.get("auth_time", 0)
    return 0 <= elapsed <= FRESH_SECONDS and (
        method is None or request.session.get("auth_method") == method
    )


def set_password_only(actor, target, enabled):
    """Caller holds both account locks. Never grant access to personal content."""
    if not actor.manages_installation or actor.emergency or not actor.user.is_active or target.emergency:
        raise PermissionError
    if target.allow_password_only == enabled:
        return
    if not enabled and target.user.is_active and not target.totp:
        raise ValueError("Bitte zuerst im betroffenen Konto unter Kontosicherheit die Authenticator-App koppeln.")
    target.allow_password_only = enabled
    target.login_revision += 1
    target.save(update_fields=["allow_password_only", "login_revision"])
    if not enabled:
        # A pending enrollment must be able to pair its now-required second factor.
        Enrollment.objects.filter(account=target, last_totp__lt=0).update(recovery_receipt="", recovery_hashes=[])
    audit("password_only_enabled" if enabled else "password_only_disabled", target, actor)


def current_enrollment(request):
    return Enrollment.objects.select_related("account__user").filter(
        pk=request.session.get("enrollment"), claimed_at__isnull=False,
        expires_at__gt=timezone.now(),
    ).first()


def invalidate(account):
    account.epoch += 1
    account.save(update_fields=["epoch"])


def suspend(account):
    account.user.is_active = False
    account.user.save(update_fields=["is_active"])
    invalidate(account)


def create_enrollment(account, *, actor=None, claimed=False):
    """The caller must hold the account lock."""
    suspend(account)
    Enrollment.objects.filter(account=account).delete()
    secret = secrets.token_urlsafe(32)
    expires = timezone.now() + ENROLLMENT_LIFETIME
    enrollment = Enrollment.objects.create(
        account=account, secret_hash=digest(secret), expires_at=expires,
        claimed_at=timezone.now() if claimed else None,
    )
    audit("recovery_started" if claimed else "bootstrap_issued", account, actor)
    return enrollment, secret


@sensitive_variables("secret")
def claim_enrollment(account, secret):
    """The caller must hold the account lock."""
    enrollment = Enrollment.objects.filter(
        account=account, claimed_at__isnull=True, expires_at__gt=timezone.now()
    ).first()
    if not enrollment or not hmac.compare_digest(enrollment.secret_hash, digest(secret)):
        return None
    enrollment.claimed_at = timezone.now()
    enrollment.save(update_fields=["claimed_at"])
    audit("bootstrap_claimed", account, account)
    return enrollment


@transaction.atomic
def console_bootstrap(username):
    user_model = get_user_model()
    user, created = user_model.objects.get_or_create(
        username=username, defaults={"is_active": False}
    )
    if user.is_staff or user.is_superuser:
        raise ValueError("Für dieses Konto ist kein Bootstrap zulässig.")
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    defaults = {"emergency": username == "not-admin"}
    if username == "ulrike":
        defaults["module_keys"] = ["tasks", "vacations"]
    account, _ = Account.objects.get_or_create(user=user, defaults=defaults)
    return create_enrollment(lock_account(account.pk))[1]


@sensitive_variables("codes", "confirmation")
def issue_recovery_codes(enrollment):
    codes = [secrets.token_urlsafe(24) for _ in range(10)]
    confirmation = secrets.token_urlsafe(24)
    enrollment.recovery_hashes = [digest(code) for code in codes]
    enrollment.recovery_receipt = digest(confirmation)
    enrollment.save(update_fields=["recovery_hashes", "recovery_receipt"])
    audit("recovery_codes_issued", enrollment.account, enrollment.account)
    return codes, confirmation


def finish_enrollment(account, enrollment):
    account.securitykey_set.filter(enrollment__isnull=True).update(revoked=True)
    account.securitykey_set.filter(enrollment=enrollment).update(enrollment=None)
    RecoveryCode.objects.filter(account=account).delete()
    RecoveryCode.objects.bulk_create(
        RecoveryCode(account=account, code_hash=code_hash)
        for code_hash in enrollment.recovery_hashes
    )
    account.user.password = enrollment.password
    account.user.is_active = True
    account.user.save(update_fields=["password", "is_active"])
    account.totp = enrollment.totp
    account.last_totp = enrollment.last_totp
    account.epoch += 1
    account.save(update_fields=["totp", "last_totp", "epoch"])
    enrollment.delete()
    audit("enrollment_finished", account, account)
