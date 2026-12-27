import hmac
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST

from .forms import (
    ClaimForm, EmergencyForm, LoginForm, PasswordForm, RecoveryForm, TotpForm,
)
from .models import Account, Enrollment, RecoveryCode, SecurityKey
from .services import (
    audit, check_totp, claim_enrollment, create_enrollment, current_enrollment, digest,
    find_account, finish_enrollment, fresh, invalidate, issue_recovery_codes, lock_account, new_totp,
    password_matches, rate_limited, set_password_only, start_authenticated_session, suspend, totp_seed,
)

LOGIN_DENIED = "Die Anmeldedaten konnten nicht bestätigt werden."
RATE_LIMITED = "Zu viele Versuche. Bitte warte einige Minuten."


def auth_destination(account):
    return "accounts:emergency" if account.emergency else settings.LOGIN_REDIRECT_URL


def form_page(request, template, form, *, status_code=200, **context):
    return render(request, f"accounts/{template}.html", {"form": form, **context}, status=status_code)


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables("data")
def login_view(request):
    if request.account and request.method == "GET":
        initial = {"username": request.user.username}
    else:
        initial = None
    reauth = request.account is not None
    form = LoginForm(
        request.POST if request.method == "POST" else None, initial=initial,
        reauth=reauth and not request.account.password_only_allowed,
    )
    if request.method == "POST" and form.is_valid():
        if not request.is_secure():
            return HttpResponseForbidden()
        data = form.cleaned_data
        account = find_account(data["username"])
        if rate_limited(request, "password_login", account):
            form.add_error(None, RATE_LIMITED)
            return form_page(request, "login", form, reauth=request.account, status_code=429)
        with transaction.atomic():
            account = lock_account(account.pk) if account else None
            enrollment = None
            method = None
            if password_matches(account, data["password"]) and (not reauth or request.account.pk == account.pk):
                if data["totp"]:
                    if check_totp(account, data["totp"]):
                        method = "password_totp"
                elif account.password_only_allowed:
                    method = "password_only"
                if method:
                    audit("login_" + method, account, account)
            elif (
                account and not account.user.is_active and not account.user.has_usable_password()
                and not reauth and not data["totp"]
            ):
                enrollment = claim_enrollment(account, data["password"])
        if enrollment:
            set_enrollment_session(request, enrollment)
            return redirect("accounts:setup")
        if method:
            start_authenticated_session(request, account, method)
            if reauth and not account.emergency:
                return redirect("accounts:security")
            return redirect(auth_destination(account))
        form.add_error(None, LOGIN_DENIED)
    return form_page(request, "login", form, reauth=request.account)


@never_cache
@require_POST
def logout_view(request):
    if request.account:
        audit("logout", request.account, request.account)
    logout(request)
    response = redirect("accounts:login")
    # Entfernt offline gespeicherte Seiten und den Service Worker der Web-App.
    response["Clear-Site-Data"] = '"cache", "storage"'
    return response


def set_enrollment_session(request, enrollment):
    request.session.flush()
    request.session["enrollment"] = enrollment.pk
    request.session.set_expiry(enrollment.expires_at)


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
def claim(request):
    if request.account:
        return redirect(auth_destination(request.account))
    form = ClaimForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        if not request.is_secure():
            return HttpResponseForbidden()
        account = find_account(form.cleaned_data["username"])
        if rate_limited(request, "claim", account):
            form.add_error(None, RATE_LIMITED)
            return form_page(request, "claim", form)
        if account:
            with transaction.atomic():
                account = lock_account(account.pk)
                enrollment = claim_enrollment(account, form.cleaned_data["secret"])
            if enrollment:
                set_enrollment_session(request, enrollment)
                return redirect("accounts:setup")
        form.add_error(None, "Der Einmalcode ist ungültig oder abgelaufen.")
    return form_page(request, "claim", form)


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
def recover(request):
    if request.account:
        return redirect(auth_destination(request.account))
    form = RecoveryForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        if not request.is_secure():
            return HttpResponseForbidden()
        data = form.cleaned_data
        account = find_account(data["username"])
        if rate_limited(request, "recover", account):
            form.add_error(None, RATE_LIMITED)
            return form_page(request, "recover", form)
        with transaction.atomic():
            account = lock_account(account.pk) if account else None
            code = RecoveryCode.objects.filter(
                account=account, code_hash=digest(data["secret"]), used_at__isnull=True
            ).first()
            enrollment = None
            if account and account.user.is_active and code:
                valid = (
                    password_matches(account, data["password"]) if data.get("password")
                    else check_totp(account, data["totp"])
                )
                if valid:
                    code.used_at = timezone.now()
                    code.save(update_fields=["used_at"])
                    enrollment, _ = create_enrollment(account, actor=account, claimed=True)
        if enrollment:
            set_enrollment_session(request, enrollment)
            return redirect("accounts:setup")
        form.add_error(None, "Der Wiederherstellungsnachweis konnte nicht bestätigt werden.")
    return form_page(request, "recover", form)


def enrollment_ready(enrollment):
    if not enrollment.password:
        return False
    if enrollment.last_totp < 0:
        return enrollment.account.optional_totp_setup and not enrollment.totp
    if not enrollment.account.emergency:
        return True
    count = SecurityKey.objects.filter(
        enrollment=enrollment, tested_at__isnull=False, revoked=False, backup_eligible=False,
    ).count()
    return count >= enrollment.account.required_keys


@sensitive_variables("password")
def setup_factors(request, enrollment, password_form, totp_form):
    action = request.POST.get("action")
    if action == "password" and password_form.is_valid():
        password = password_form.cleaned_data["password"]
        if hmac.compare_digest(enrollment.secret_hash, digest(password)):
            password_form.add_error("password", "Wähle ein neues, persönliches Passwort.")
            return
        enrollment.password = make_password(password)
        enrollment.save(update_fields=["password"])
    elif action == "totp_start":
        enrollment.totp = new_totp()
        enrollment.last_totp = -1
        enrollment.save(update_fields=["totp", "last_totp"])
    elif action == "totp_cancel" and enrollment.account.optional_totp_setup and enrollment.last_totp < 0:
        enrollment.totp = b""
        enrollment.save(update_fields=["totp"])
    elif action == "totp_verify":
        if rate_limited(request, "setup_totp", enrollment.account):
            totp_form.add_error(None, RATE_LIMITED)
        elif totp_form.is_valid() and not check_totp(enrollment, totp_form.cleaned_data["totp"]):
            totp_form.add_error("totp", "Der App-Code konnte nicht bestätigt werden.")


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables("codes", "confirmation")
def setup(request):
    if not request.is_secure():
        return HttpResponseForbidden()
    enrollment = current_enrollment(request)
    if not enrollment:
        return redirect("accounts:claim")
    action = request.POST.get("action")
    password_form = PasswordForm(
        request.POST if action == "password" else None, user=enrollment.account.user
    )
    totp_form = TotpForm(request.POST if action == "totp_verify" else None)
    if request.method == "POST":
        codes = confirmation = None
        activated = False
        with transaction.atomic():
            account = lock_account(enrollment.account_id)
            enrollment = Enrollment.objects.filter(
                pk=enrollment.pk, account=account, expires_at__gt=timezone.now()
            ).first()
            if not enrollment:
                return redirect("accounts:claim")
            if action == "issue_codes" and enrollment_ready(enrollment):
                codes, confirmation = issue_recovery_codes(enrollment)
            elif action == "activate" and enrollment.recovery_receipt and hmac.compare_digest(
                enrollment.recovery_receipt, digest(request.POST.get("confirmation", ""))
            ) and enrollment_ready(enrollment):
                finish_enrollment(account, enrollment)
                activated = True
            elif not enrollment.recovery_receipt:
                setup_factors(request, enrollment, password_form, totp_form)
        if activated:
            request.session.flush()
            return redirect("accounts:login")
        if codes:
            return render(request, "accounts/codes.html", {
                "codes": codes, "confirmation": confirmation,
                "pending_keys": SecurityKey.objects.filter(
                    enrollment=enrollment, tested_at__isnull=True, revoked=False,
                ).exists(),
            })
        if action in ("password", "totp_start", "totp_verify", "totp_cancel") and (
            not password_form.errors and not totp_form.errors
        ):
            return redirect("accounts:setup")
    keys = SecurityKey.objects.filter(enrollment=enrollment, revoked=False).order_by("pk")
    return render(request, "accounts/setup.html", {
        "enrollment": enrollment, "password_form": password_form, "totp_form": totp_form,
        "seed": totp_seed(enrollment.totp) if enrollment.totp and enrollment.last_totp < 0 else None,
        "keys": keys,
        "ready": enrollment_ready(enrollment),
    })


def fresh_webauthn(request, account):
    return fresh(request, "yubikey") or (not account.emergency and fresh(request, "passkey"))


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def login_policies(request):
    actor = request.account
    if not request.is_secure() or not actor or actor.emergency or not actor.manages_installation:
        return HttpResponseForbidden()
    confirmed = fresh_webauthn(request, actor) or fresh(request, "password_totp")
    if request.method == "POST":
        if not confirmed:
            return HttpResponseForbidden()
        action = request.POST.get("action")
        if action not in ("allow", "require"):
            return HttpResponseBadRequest()
        try:
            handle = UUID(request.POST.get("account", ""))
        except ValueError:
            return HttpResponseBadRequest()
        with transaction.atomic():
            accounts = Account.objects.select_for_update().select_related("user").filter(emergency=False)
            actor = get_object_or_404(accounts, pk=actor.pk)
            if (not actor.manages_installation or not actor.user.is_active
                    or actor.epoch != request.session.get("account_epoch")):
                return HttpResponseForbidden()
            target = get_object_or_404(accounts, handle=handle)
            if str(target.login_revision) != request.POST.get("revision"):
                messages.error(request, "Diese Einstellung wurde inzwischen geändert. Prüfe den aktuellen Stand.")
            else:
                try:
                    set_password_only(actor, target, action == "allow")
                except ValueError as exc:
                    messages.error(request, str(exc))
                else:
                    messages.success(request, f"Anmeldung für {target.user.username} gespeichert.")
        return redirect("accounts:login_policies")
    people = Account.objects.filter(emergency=False).select_related("user").order_by("user__username")
    return render(request, "accounts/login_policies.html", {"people": people, "confirmed": confirmed})


def can_pair_totp(request, account):
    return fresh_webauthn(request, account) or (
        account.password_only_allowed and not account.totp and fresh(request, "password_only")
    )


def security_post(request, action, account, password_form, totp_form):
    if action == "password" and not fresh_webauthn(request, account):
        return HttpResponseForbidden()
    if action in {"totp_start", "totp_verify"} and not can_pair_totp(request, account):
        return HttpResponseForbidden()
    if action == "password" and password_form.is_valid():
        account.user.set_password(password_form.cleaned_data["password"])
        account.user.save(update_fields=["password"])
        invalidate(account)
        audit("password_changed", account, account)
        return redirect("accounts:login")
    if action == "totp_start":
        request.session["pending_totp"] = new_totp().decode("ascii")
        return redirect("accounts:security")
    if action == "totp_verify" and totp_form.is_valid():
        staged = request.session.get("pending_totp")
        if not staged:
            return redirect("accounts:security")
        if rate_limited(request, "replace_totp", account):
            totp_form.add_error(None, RATE_LIMITED)
            return None
        account.totp = staged.encode("ascii")
        account.last_totp = -1
        if check_totp(account, totp_form.cleaned_data["totp"]):
            account.save(update_fields=["totp"])
            invalidate(account)
            audit("totp_changed", account, account)
            return redirect("accounts:login")
        totp_form.add_error("totp", "Der App-Code konnte nicht bestätigt werden.")
    if action == "revoke_key":
        key_id = request.POST.get("key", "")
        if not key_id.isascii() or not key_id.isdecimal() or len(key_id) > 18:
            return HttpResponseForbidden()
        keys = account.securitykey_set.filter(enrollment__isnull=True, revoked=False)
        key = keys.filter(pk=int(key_id)).first()
        tested_keys = keys.filter(tested_at__isnull=False)
        if account.emergency:
            tested_keys = tested_keys.filter(backup_eligible=False)
        if key and (not key.tested_at or fresh(request, "password_totp") or
                    (account.emergency and key.backup_eligible) or
                    tested_keys.count() > account.required_keys):
            key.revoked = True
            key.save(update_fields=["revoked"])
            audit("key_revoked", account, account)
            invalidate(account)
            return redirect("accounts:login")
        return HttpResponseForbidden("Registriere zuerst einen Ersatzschlüssel.")
    return None


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
def security(request):
    if not request.is_secure() or not request.account:
        return HttpResponseForbidden()
    action = request.POST.get("action")
    password_form = PasswordForm(
        request.POST if action == "password" else None, user=request.user
    )
    totp_form = TotpForm(request.POST if action == "totp_verify" else None)
    if request.method == "POST":
        if not fresh(request):
            return HttpResponseForbidden()
        with transaction.atomic():
            account = lock_account(request.account.pk)
            if account.epoch != request.session.get("account_epoch") or not account.user.is_active:
                return HttpResponseForbidden()
            result = security_post(request, action, account, password_form, totp_form)
        if result is not None:
            return result
    pending = request.session.get("pending_totp")
    webauthn_verified = fresh_webauthn(request, request.account)
    can_pair = can_pair_totp(request, request.account)
    return render(request, "accounts/security.html", {
        "password_form": password_form, "totp_form": totp_form,
        "seed": totp_seed(pending.encode("ascii")) if pending and can_pair else None,
        "can_pair_totp": can_pair,
        "keys": request.account.securitykey_set.filter(
            enrollment__isnull=True, revoked=False
        ).order_by("pk"),
        "fresh": fresh(request), "webauthn_verified": webauthn_verified,
    })


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables("secret")
def emergency(request):
    if not request.is_secure() or not request.account or not request.account.emergency:
        return HttpResponseForbidden()
    form = EmergencyForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not fresh(request):
            return HttpResponseForbidden()
        if form.is_valid():
            target = find_account(form.cleaned_data["username"])
            if not target or target.emergency:
                form.add_error("username", "Dieses Konto kann hier nicht bearbeitet werden.")
            else:
                action = request.POST.get("action")
                with transaction.atomic():
                    actor = lock_account(request.account.pk)
                    if actor.epoch != request.session.get("account_epoch") or not actor.user.is_active:
                        return HttpResponseForbidden()
                    target = lock_account(target.pk)
                    if action == "reset":
                        _, secret = create_enrollment(target, actor=actor)
                        return render(request, "accounts/emergency_code.html", {
                            "secret": secret, "target": target.user.username,
                        })
                    if action == "lock":
                        suspend(target)
                        Enrollment.objects.filter(account=target).delete()
                        audit("account_locked", target, actor)
                        return form_page(request, "emergency", EmergencyForm(), locked=True, fresh=True)
                    if action == "sessions":
                        invalidate(target)
                        audit("sessions_revoked", target, actor)
                        return form_page(
                            request, "emergency", EmergencyForm(), revoked=True, fresh=True
                        )
    return form_page(request, "emergency", form, fresh=fresh(request))
