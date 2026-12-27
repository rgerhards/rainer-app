"""Gemeinsame Agent-Schnittstelle: Bearer-Tokens mit Rechten je Modul.

Ein Modul meldet seine Rechte über ``Module.agent_scopes`` an und schützt seine
API-Ansichten mit ``@agent_endpoint("<modul>.<recht>")``. Die Ansicht erhält
``request.agent_token`` und ``request.agent_user``; alle Daten werden wie bei
einer Browsersitzung über den Eigentümer gefiltert.
"""
import re
import secrets
from functools import wraps

from django.db.models import F
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from .models import AgentToken
from .modules import module_active

PREFIX = "rat_"
TOKEN_PATTERN = re.compile(rf"Bearer ({PREFIX}[a-zA-Z0-9_-]{{43}})", flags=re.IGNORECASE)


def digest(token):
    return salted_hmac("core.agent.token", token, algorithm="sha256").hexdigest()


def new_token():
    return PREFIX + secrets.token_urlsafe(32)


def json_error(name, status, detail=""):
    body = {"error": name}
    if detail:
        body["detail"] = detail
    return JsonResponse(body, status=status)


def valid_tokens():
    return AgentToken.objects.filter(
        expires_at__gt=timezone.now(), account_epoch=F("account__epoch"),
        account__emergency=False, account__user__is_active=True,
    )


def token_from_request(request):
    match = TOKEN_PATTERN.fullmatch(request.headers.get("Authorization", ""))
    if match is None:
        return None
    return valid_tokens().filter(token_digest=digest(match[1])).select_related("account__user").first()


def agent_endpoint(scope):
    """Schützt eine API-Ansicht. Die Kontomiddleware lässt nur so markierte Ansichten ohne Sitzung zu."""

    def decorate(view):
        @csrf_exempt
        @never_cache
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            from accounts.services import rate_limited

            token = token_from_request(request)
            if token is None:
                # Nur Fehlversuche zählen, damit Unsinnsanfragen gültige Agenten nicht aussperren.
                if rate_limited(request, "agent_api_invalid"):
                    return json_error("try_later", 429)
                return json_error("unauthorized", 401)
            if not token.has_scope(scope) or not module_active(token.account.user, scope.partition(".")[0]):
                return json_error("forbidden", 403, f"Recht „{scope}“ fehlt.")
            AgentToken.objects.filter(pk=token.pk).update(last_used_at=timezone.now())
            request.agent_token, request.agent_user = token, token.account.user
            return view(request, *args, **kwargs)

        wrapped.agent_api = True
        return wrapped

    return decorate
