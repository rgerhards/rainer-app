"""Installierbare Web-App: Manifest, Service Worker und Offline-Seite.

Das öffentliche Manifest bietet nur kontounabhängige Ziele an. Der Worker
verwirft den persönlichen Vorrat bei einem Wechsel von Konto oder Modulen.
"""
import hashlib
import json
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.http import require_safe

from .branding import APP_NAME
from .modules import enabled_modules, offline_prefixes

# Seiten und Bilder höchstens so lange offline vorhalten wie die Android-App.
OFFLINE_DAYS = 14
OFFLINE_PAGE_LIMIT = 200
OFFLINE_IMAGE_LIMIT = 300

SHELL_ASSETS = (
    "css/app.css", "css/home.css", "css/home-week.css", "css/home-energy.css", "css/home-nav.css",
    "js/navigation.js", "js/home.js", "js/pwa.js", "js/pwa-offline.js", "js/due-notices.js",
    "pwa/icon-192.png", "pwa/icon-512.png", "pwa/apple-touch-icon.png",
    "landscape.svg", "landscape-dusk.svg",
)


def public(view):
    """Kennzeichnet eine Ansicht ohne Kontodaten, die auch ohne Anmeldung erreichbar ist."""
    view.account_optional = True
    return view


def _module_titles():
    return {f"/{module.url_prefix}": module.title for module in enabled_modules()}


@public
@require_safe
def manifest(request):
    icons = [
        {"src": static("pwa/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": static("pwa/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": static("pwa/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ]
    data = {
        "id": "/",
        "name": APP_NAME,
        "short_name": APP_NAME,
        "description": "Deine persönliche Assistenz.",
        "lang": "de",
        "dir": "ltr",
        "start_url": reverse("home"),
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#f5f5f7",
        "theme_color": "#ededf0",
        "icons": icons,
        "shortcuts": [{"name": "Einstellungen", "url": reverse("app_settings"), "icons": icons[:1]}],
    }
    response = JsonResponse(data, json_dumps_params={"ensure_ascii": False})
    response["Content-Type"] = "application/manifest+json"
    response["Cache-Control"] = "no-cache"
    return response


def _worker_config():
    shell = [reverse("pwa_offline"), *(static(path) for path in SHELL_ASSETS)]
    private_prefixes = []
    if any(module.key == "purchases" for module in enabled_modules()):
        private_prefixes.append(reverse("purchases:scan_inbox"))
    return {
        "shell": shell,
        "offlinePage": reverse("pwa_offline"),
        "home": reverse("home"),
        "loginPath": reverse(settings.LOGIN_URL),
        "prefixes": list(offline_prefixes()),
        "privatePrefixes": private_prefixes,
        "staticPrefix": settings.STATIC_URL,
        "maxAgeDays": OFFLINE_DAYS,
        "pageLimit": OFFLINE_PAGE_LIMIT,
        "imageLimit": OFFLINE_IMAGE_LIMIT,
    }


@public
@require_safe
def service_worker(request):
    config = _worker_config()
    script = render_to_string("pwa/sw.js", {"config": json.dumps(config, ensure_ascii=False)})
    # Jede Änderung an Skript, Modulliste oder Inhalt der App-Hülle ergibt eine
    # neue Version; der Browser installiert den Worker dann neu.
    version = hashlib.sha256(script.encode())
    version.update(APP_NAME.encode())
    for path in SHELL_ASSETS:
        found = finders.find(path)
        if found:
            version.update(Path(found).read_bytes())
    version = version.hexdigest()[:12]
    script = script.replace("__VERSION__", version)
    response = HttpResponse(script, content_type="text/javascript; charset=utf-8")
    response["Cache-Control"] = "no-cache"
    response["Service-Worker-Allowed"] = "/"
    return response


@public
@require_safe
def offline(request):
    response = render(request, "pwa/offline.html", {"module_titles": _module_titles()})
    response["Cache-Control"] = "no-cache"
    return response
