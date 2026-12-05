from dataclasses import dataclass

from django.apps import apps


@dataclass(frozen=True)
class Module:
    key: str
    title: str
    url_name: str
    url_prefix: str
    urls: str
    dashboard_provider: str = ""


def enabled_modules():
    """Only deployment-installed apps can contribute a module."""
    return tuple(
        config.assistant_module for config in apps.get_app_configs()
        if hasattr(config, "assistant_module")
    )


def navigation(request):
    return {"app_modules": enabled_modules()}

