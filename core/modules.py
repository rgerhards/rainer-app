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
    installed = {"energy", "inflation", *settings.APP_MODULES}
    return tuple(
        config.assistant_module for config in apps.get_app_configs()
        if hasattr(config, "assistant_module") and config.assistant_module.key in installed
    )


def active_modules(user):
    """Personal choices can only narrow the installed catalog."""
    from django.core.exceptions import ObjectDoesNotExist

    if not getattr(user, "is_authenticated", False):
        return ()
    try:
        account = user.account
    except ObjectDoesNotExist:
        return ()
    if account.emergency or not user.is_active:
        return ()
    return tuple(module for module in enabled_modules() if module.key in account.module_keys)


def module_active(user, key):
    return any(module.key == key for module in active_modules(user))


def offline_prefixes():
    """URL-Präfixe, deren Seiten der Service Worker offline vorhalten darf."""
    return tuple(f"/{module.url_prefix}" for module in enabled_modules() if module.offline)


def agent_scopes():
    return tuple(scope for module in enabled_modules() for scope in module.agent_scopes)


@dataclass(frozen=True)
class NavigationLink:
    key: str
    title: str
    url_name: str
    current: bool


NAVIGATION_GROUPS = (
    ("Unterwegs", (("vacations", "Reisen"), ("timeline", ""), ("tracks", "Touren und Tracks"))),
    ("Alltag", (("purchases", ""), ("lunch", ""), ("health", ""))),
    ("Haushalt und Geld", (("investments", ""), ("inflation", ""), ("energy", ""), ("water", ""), ("rain", ""))),
)


def has_directory(keys):
    return bool(keys & {"purchases", "vacations", "water"} or ("timeline" in keys and apps.is_installed("lunch")))


def navigation(request):
    modules = active_modules(request.user)
    remaining = {module.key: module for module in modules}
    directory = has_directory(set(remaining))
    match = request.resolver_match
    view_name = match.view_name if match else ""
    namespace = match.namespace if match else ""
    in_notifications = view_name in {"tasks:inbox", "tasks:notification_archive"}

    def module_link(module, title=""):
        current = namespace == module.key and not in_notifications and view_name != "lunch:mobile_manage"
        return NavigationLink(module.key, title or module.title, module.url_name, current)

    today = NavigationLink("home", "Heute", "home", view_name == "home")
    primary = [today]
    mobile = [today]
    if "tasks" in remaining:
        tasks = module_link(remaining.pop("tasks"))
        primary.extend((tasks, NavigationLink("inbox", "Hinweise", "tasks:inbox", in_notifications)))
        mobile.append(tasks)
    groups = [("", primary)]
    for label, definitions in NAVIGATION_GROUPS:
        links = [module_link(remaining.pop(key), title) for key, title in definitions if key in remaining]
        if links:
            groups.append((label, links))
            mobile.extend(link for link in links if link.key in {"vacations", "timeline"})
    if remaining:
        groups.append(("Weitere Module", [module_link(module) for module in remaining.values()]))
    return {
        "has_directory": directory,
        "app_modules": modules,
        "module_keys": {module.key for module in modules},
        "agent_access_available": any(module.agent_scopes for module in modules),
        "navigation_groups": groups,
        "mobile_navigation": mobile,
    }
