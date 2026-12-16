from django.apps import AppConfig

from core.modules import Module


class InvestmentsConfig(AppConfig):
    name = "investments"
    assistant_module = Module(
        "investments", "Geldanlagen", "investments:overview", "geldanlagen/", "investments.urls",
        dashboard_provider="investments.views.dashboard_cards",
        offline=False,  # Finanzdaten bleiben nicht im Offline-Vorrat des Telefons.
        agent_scopes=(
            ("investments.read", "Anlagen und letzte Stichtage lesen"),
            ("investments.import", "Stichtagswerte und Buchungen importieren"),
            ("investments.create", "Beim Import neue Banken, Depots und Anlagen anlegen"),
        ),
    )
