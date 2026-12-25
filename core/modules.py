from dataclasses import dataclass

from django.apps import apps
from django.conf import settings


@dataclass(frozen=True)
class Module:
    key: str
    title: str
    url_name: str
    url_prefix: str
    urls: str
    dashboard_provider: str = ""
    # Die PWA hält zuletzt besuchte Seiten des Moduls offline bereit. Module mit
    # Daten, die nicht auf dem Telefon liegen sollen, setzen offline=False.
    offline: bool = True
    # Rechte, die ein Agent-Zugang für dieses Modul erhalten kann: ((Schlüssel, Beschreibung), ...).
    # Schlüssel beginnen mit der Modulkennung, etwa "investments.import".
    agent_scopes: tuple = ()


def enabled_modules():
    """Only deployment-installed apps can contribute a module."""
    return tuple(
        config.assistant_module for config in apps.get_app_configs()
        if hasattr(config, "assistant_module") and config.name in settings.APP_MODULES
    )


def offline_prefixes():
    """URL-Präfixe, deren Seiten der Service Worker offline vorhalten darf."""
    return tuple(f"/{module.url_prefix}" for module in enabled_modules() if module.offline)


def agent_scopes():
    return tuple(scope for module in enabled_modules() for scope in module.agent_scopes)


def navigation(request):
    return {"app_modules": enabled_modules(), "agent_access_available": bool(agent_scopes())}

