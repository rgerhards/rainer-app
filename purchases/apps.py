from django.apps import AppConfig

from core.modules import Module


class PurchasesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "purchases"
    assistant_module = Module("purchases", "Einkäufe", "purchases:overview", "einkaeufe/", "purchases.urls", dashboard_provider="purchases.views.dashboard_cards")

