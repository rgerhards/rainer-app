from django.conf import settings
from django.contrib.auth import logout
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.apps import apps
from django.shortcuts import redirect
from django.utils.cache import add_never_cache_headers

from .models import Account
from .services import current_enrollment
from core.modules import enabled_modules, module_active


class AccountAccessMiddleware:
    """Apply the account boundary to every resolved application view."""

    anonymous_views = {
        "login", "claim", "recover", "setup", "webauthn_begin", "webauthn_complete",
    }
    enrollment_views = {"setup", "webauthn_begin", "webauthn_complete", "logout"}
    emergency_views = {
        "login", "security", "emergency", "webauthn_begin", "webauthn_complete", "logout",
    }
    lunch_mobile_views = {
        "mobile_pair", "mobile_modules", "mobile_data", "mobile_diary", "mobile_measurements", "mobile_rests", "mobile_diagnostics",
        "mobile_wifi_places", "mobile_vehicles", "mobile-tracks",
        "mobile_save", "mobile_delete", "mobile_today", "mobile_trips", "mobile_drive",
    }
    receipt_scan_mobile_views = {"purchases:mobile_scans", "purchases:mobile_scan_page"}
    receipt_scan_private_views = receipt_scan_mobile_views | {
        "purchases:scan_inbox", "purchases:scan_detail", "purchases:scan_page", "purchases:scan_discard",
    }
    management_views = {
        "lunch:mobile_manage", "lunch:mobile_download", "lunch:mobile_revoke",
        "investments:account_share_revoke", "vacations:revoke_share",
        "vacations:revoke_comment_share", "vacations:location-revoke",
    }

    @staticmethod
    def device_access(request, match):
        if match.view_name in {"lunch:mobile_pair", "lunch:mobile_modules"} or not apps.is_installed("lunch"):
            return None
        from lunch.mobile import _device

        device = _device(request)
        if device is None:
            return None  # The endpoint handles missing/invalid credentials.
        key = match.app_name
        if key == "lunch":
            key = {
                "mobile_data": "lunch", "mobile_save": "lunch", "mobile_delete": "lunch",
                "mobile_trips": "vacations", "mobile-tracks": "tracks",
            }.get(match.url_name, "timeline")
        if not module_active(device.account.user, key):
            return JsonResponse({"error": "module_disabled"}, status=403)
        device.required_module = key
        request.paired_device = device

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if getattr(request, "account", None) or request.session.get("enrollment"):
            add_never_cache_headers(response)
        if getattr(request, "account", None):
            account = request.account
            match = request.resolver_match
            if not match or match.view_name != "purchases:scan_page":
                response["X-Rainer-Profile"] = f"{account.handle}.{account.module_revision}"
            if match and match.app_name == "vacations":
                response["X-Rainer-Private"] = "1"
        if request.resolver_match and request.resolver_match.view_name in self.receipt_scan_private_views:
            response["X-Rainer-Private"] = "1"
            add_never_cache_headers(response)
        return response

    def process_view(self, request, view, args, kwargs):
        match = request.resolver_match
        # Django's runserver static-file handler sits outside application middleware.
        view_name = match.url_name if match.app_name == "accounts" else None
        request.account = None
        if match.view_name in {"tasks:mobile", "tasks:voice_mobile", "tasks:voice_mobile_save",
                               "health:mobile_weight", "health:mobile_photo",
                               "water:mobile_previous", "water:mobile_photo", "water:mobile_save_photo"}:
            return self.device_access(request, match)
        if match.view_name in self.receipt_scan_mobile_views:
            return self.device_access(request, match)
        if match.app_name == "lunch" and match.url_name in self.lunch_mobile_views:
            return self.device_access(request, match)
        # Agent-API (core.agents.agent_endpoint) prüft Token, Konto-Epoche und Ablauf selbst.
        if getattr(view, "agent_api", False):
            return None
        if getattr(view, "account_optional", False):
            # Manifest, Service Worker und Offline-Seite enthalten keine Kontodaten.
            return None

        if request.user.is_authenticated:
            account = Account.objects.filter(user=request.user).first()
            if (account and request.session.get("account_epoch") == account.epoch
                    and (request.session.get("auth_method") != "password_only" or (
                        account.password_only_allowed and request.session.get("login_revision") == account.login_revision
                    ))):
                request.account = account
                if account.emergency and view_name not in self.emergency_views:
                    if request.method == "GET":
                        return redirect("accounts:emergency")
                    return HttpResponseForbidden()
                if match.view_name not in self.management_views:
                    key = "timeline" if match.view_name in {"lunch:mobile_cards", "lunch:card_confirm"} else match.app_name
                    if key in {module.key for module in enabled_modules()} and not module_active(request.user, key):
                        raise Http404
                    if match.view_name == "tracks:vacation-link" and not module_active(request.user, "vacations"):
                        raise Http404
                return None
            logout(request)

        if request.session.get("enrollment"):
            if not current_enrollment(request):
                request.session.flush()
            elif view_name in self.enrollment_views:
                return None
            else:
                return redirect("accounts:setup")

        if view_name not in self.anonymous_views:
            return redirect(settings.LOGIN_URL)
        return None
