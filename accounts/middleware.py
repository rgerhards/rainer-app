from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils.cache import add_never_cache_headers

from .models import Account
from .services import current_enrollment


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
        "mobile_pair", "mobile_data", "mobile_diary", "mobile_measurements", "mobile_rests", "mobile_diagnostics",
        "mobile_wifi_places", "mobile_vehicles", "mobile-tracks",
        "mobile_save", "mobile_delete", "mobile_today", "mobile_trips", "mobile_drive",
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if getattr(request, "account", None) or request.session.get("enrollment"):
            add_never_cache_headers(response)
        return response

    def process_view(self, request, view, args, kwargs):
        match = request.resolver_match
        # Django's runserver static-file handler sits outside application middleware.
        view_name = match.url_name if match.app_name == "accounts" else None
        request.account = None
        if match.view_name in {"tasks:mobile", "water:mobile_previous", "water:mobile_photo", "water:mobile_save_photo"}:
            return None
        if match.app_name == "lunch" and match.url_name in self.lunch_mobile_views:
            return None
        # Agent-API (core.agents.agent_endpoint) prüft Token, Konto-Epoche und Ablauf selbst.
        if getattr(view, "agent_api", False):
            return None
        if getattr(view, "account_optional", False):
            # Manifest, Service Worker und Offline-Seite enthalten keine Kontodaten.
            return None

        if request.user.is_authenticated:
            account = Account.objects.filter(user=request.user).first()
            if account and request.session.get("account_epoch") == account.epoch:
                request.account = account
                if account.emergency and view_name not in self.emergency_views:
                    if request.method == "GET":
                        return redirect("accounts:emergency")
                    return HttpResponseForbidden()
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
