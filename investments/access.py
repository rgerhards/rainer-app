"""Einziger Zugriffspunkt auf Anlagedaten eines Kontos.

Heute sieht jede Person nur ihre eigenen Daten. Kommen später Familienfreigaben
hinzu, werden die Lesefunktionen hier um freigegebene Eigentümer erweitert;
Schreibzugriffe bleiben beim Eigentümer.
"""
from .models import Depot, Asset, ImportRun, Institution, Transaction, Valuation


def institutions(user):
    return Institution.objects.filter(owner=user)


def depots(user):
    return Depot.objects.filter(owner=user).select_related("institution")


def assets(user):
    return Asset.objects.filter(owner=user).select_related("account__institution")


def valuations(user):
    return Valuation.objects.filter(asset__owner=user).select_related("asset")


def transactions(user):
    return Transaction.objects.filter(asset__owner=user).select_related("asset")


def import_runs(user):
    return ImportRun.objects.filter(owner=user)
