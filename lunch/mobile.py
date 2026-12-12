import base64
import json
import re
import secrets
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import F
from django.forms import ValidationError
from django.http import FileResponse, Http404, JsonResponse, UnreadablePostError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST, require_safe

from accounts.models import Account
from accounts.services import rate_limited

from .forms import LunchEntryForm
from .images import PHOTO_MAX_BYTES, normalize_dish_photo
from .models import LunchEntry, MobileDevice, MobileWrite


CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_ALIASES = str.maketrans({"I": "1", "L": "1", "O": "0"})
CODE_LIFETIME = timedelta(minutes=10)
PHOTO_BASE64_LIMIT = 4 * ((PHOTO_MAX_BYTES + 2) // 3)
MAX_JSON_BYTES = PHOTO_BASE64_LIMIT + 60_000
APK_PATH = Path(__file__).with_name("rainer-lunch.apk")


def _digest(purpose, value):
    return salted_hmac(f"lunch.mobile.{purpose}", value, algorithm="sha256").hexdigest()


def _error(name, status):
    return JsonResponse({"error": name}, status=status)


def _json(request, max_bytes=MAX_JSON_BYTES):
    if request.content_type != "application/json":
        raise ValueError
    body = request.read(max_bytes + 1)
    if len(body) > max_bytes:
        raise ValueError
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError
    return data


def lock_active_account(account_id):
    return (
        Account.objects.select_for_update(of=("self",))
        .filter(pk=account_id, emergency=False, user__is_active=True)
        .only("epoch", "user_id").first()
    )


def _devices():
    return MobileDevice.objects.filter(
        account_epoch=F("account__epoch"), account__emergency=False, account__user__is_active=True,
    )


def _device(request):
    header = request.headers.get("Authorization", "")
    match = re.fullmatch(r"Bearer ([a-zA-Z0-9_-]{43})", header, flags=re.IGNORECASE)
    if match is None:
        return None
    return _devices().filter(token_digest=_digest("token", match[1])).select_related("account").first()


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def manage(request):
    if request.method == "POST":
        return _create_code(request)
    return _manage_page(request)


def _manage_page(request, pairing_code=None):
    devices = _devices().filter(account=request.account, paired_at__isnull=False).order_by("-paired_at")
    return render(request, "lunch/mobile.html", {
        "devices": devices, "pairing_code": pairing_code, "apk_available": APK_PATH.is_file(),
    })


@login_required
@never_cache
@require_safe
def download(request):
    try:
        package = APK_PATH.open("rb")
    except FileNotFoundError as error:
        raise Http404 from error
    return FileResponse(package, as_attachment=True, content_type="application/vnd.android.package-archive")


@transaction.atomic
def _create_code(request):
    account = lock_active_account(request.account.pk)
    if account is None or account.epoch != request.account.epoch:
        return _error("unauthorized", 401)
    MobileDevice.objects.filter(account=account, paired_at__isnull=True).delete()
    expires = timezone.now() + CODE_LIFETIME
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(10))
        code_digest = _digest("code", code)
        try:
            with transaction.atomic():
                MobileDevice.objects.create(
                    account=account, account_epoch=account.epoch, code_digest=code_digest, expires_at=expires,
                )
        except IntegrityError:
            if not MobileDevice.objects.filter(code_digest=code_digest).exists():
                raise
        else:
            break
    return _manage_page(request, f"{code[:5]}-{code[5:]}")


@login_required
@never_cache
@require_POST
@transaction.atomic
def revoke(request, pk):
    account = lock_active_account(request.account.pk)
    if account is None or account.epoch != request.account.epoch:
        return _error("unauthorized", 401)
    device = get_object_or_404(MobileDevice, pk=pk, account=account, paired_at__isnull=False)
    device.delete()
    messages.success(request, "Das Gerät wurde getrennt.")
    return redirect("lunch:mobile_manage")


@csrf_exempt
@never_cache
@require_POST
def pair(request):
    try:
        submitted = _json(request, max_bytes=256).get("code")
        if not isinstance(submitted, str) or not re.fullmatch(r"[a-zA-Z0-9]{5}-?[a-zA-Z0-9]{5}", submitted.strip()):
            raise ValueError
    except (ValueError, UnreadablePostError, RecursionError):
        return _error("invalid_request", 400)
    if rate_limited(request, "lunch_mobile_pair"):
        return _error("try_later", 429)
    code = submitted.strip().upper().replace("-", "").translate(CODE_ALIASES)
    digest = _digest("code", code)
    pending = _devices().filter(code_digest=digest, expires_at__gt=timezone.now()).first()
    if pending is None:
        return _error("invalid_code", 401)
    with transaction.atomic():
        account = lock_active_account(pending.account_id)
        if account is None or account.epoch != pending.account_epoch:
            return _error("invalid_code", 401)
        device = MobileDevice.objects.filter(pk=pending.pk, code_digest=digest, expires_at__gt=timezone.now()).first()
        if device is None:
            return _error("invalid_code", 401)
        token = secrets.token_urlsafe(32)
        device.code_digest = None
        device.token_digest = _digest("token", token)
        device.paired_at = timezone.now()
        device.save(update_fields=["code_digest", "token_digest", "paired_at"])
    return JsonResponse({"token": token})


@never_cache
@require_GET
def data(request):
    device = _device(request)
    if device is None:
        return _error("unauthorized", 401)
    today = timezone.localdate()
    entries = LunchEntry.objects.filter(
        owner_id=device.account.user_id, date__range=(today - timedelta(days=13), today),
    )
    return JsonResponse({"entries": [
        {
            "date": entry.date.isoformat(),
            "meal": entry.meal,
            "comment": entry.comment,
            "photo": base64.b64encode(entry.photo).decode("ascii") if entry.photo else "",
            "version": str(entry.version),
        }
        for entry in entries
    ]})


def _uuid(value, *, optional=False):
    if optional and value == "":
        return None
    if len(value) != 36:
        raise ValueError
    return UUID(value)


def _write_data(request, *, delete):
    data = _json(request)
    expected_keys = {"date", "version", "request_id"}
    if not delete:
        expected_keys.update({"meal", "comment", "photo"})
    if data.keys() != expected_keys or not all(isinstance(value, str) for value in data.values()):
        raise ValueError
    day = date.fromisoformat(data["date"])
    if day.isoformat() != data["date"] or day > timezone.localdate():
        raise ValueError
    request_id = _uuid(data["request_id"])
    version = _uuid(data["version"], optional=not delete)
    photo = b""
    if not delete:
        if len(data["meal"]) > 2000 or len(data["comment"]) > 2000:
            raise ValueError
        data["meal"].encode("utf-8")
        data["comment"].encode("utf-8")
        if len(data["photo"]) > PHOTO_BASE64_LIMIT:
            raise ValueError
        photo = base64.b64decode(data["photo"], validate=True)
        if len(photo) > PHOTO_MAX_BYTES:
            raise ValueError
    digest = _digest("delete" if delete else "save", json.dumps(data, sort_keys=True))
    return data, request_id, day, version, photo, digest


def _write_reply(version):
    return JsonResponse({"ok": True, "version": str(version) if version else ""})


def _write(request, *, delete):
    device = _device(request)
    if device is None:
        return _error("unauthorized", 401)
    try:
        data, request_id, day, version, photo, digest = _write_data(request, delete=delete)
    except (ValueError, UnreadablePostError, RecursionError):
        return _error("invalid_request", 400)

    with transaction.atomic():
        account = lock_active_account(device.account_id)
        # Recheck after acquiring the lock shared with revocation and web edits.
        if (
            account is None or account.epoch != device.account_epoch
            or not MobileDevice.objects.filter(pk=device.pk, token_digest=device.token_digest).exists()
        ):
            return _error("unauthorized", 401)
        prior = MobileWrite.objects.filter(device=device, request_id=request_id).first()
        if prior is not None:
            return _write_reply(prior.version) if prior.digest == digest else _error("request_conflict", 409)
        entry = LunchEntry.objects.filter(owner_id=account.user_id, date=day).first()
        if version != (entry.version if entry else None):
            return _error("version_conflict", 409)
        new_version = None
        if delete:
            entry.delete()
        else:
            if entry is None:
                entry = LunchEntry(owner_id=account.user_id)
            form = LunchEntryForm(data, instance=entry)
            if not form.is_valid():
                return _error("invalid_entry", 400)
            if photo != bytes(entry.photo or b""):
                try:
                    entry.photo = normalize_dish_photo(ContentFile(photo)) if photo else None
                except ValidationError:
                    return _error("invalid_photo", 400)
            if not form.save_if_valid():
                return _error("version_conflict", 409)
            new_version = entry.version
        MobileWrite.objects.create(device=device, request_id=request_id, digest=digest, version=new_version)
        return _write_reply(new_version)


@csrf_exempt
@never_cache
@require_POST
def save(request):
    return _write(request, delete=False)


@csrf_exempt
@never_cache
@require_POST
def delete(request):
    return _write(request, delete=True)
