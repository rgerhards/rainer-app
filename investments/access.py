"""Abfragen für eigene Anlagedaten und gesonderte Depotfreigaben."""
from .models import AdditionalPurchase, Asset, Depot, ImportRun, Institution, Transaction, Valuation


def institutions(user):
    return Institution.objects.filter(owner=user)


def depots(user):
    return Depot.objects.filter(owner=user).select_related("institution")


def shared_depots(user):
    return Depot.objects.filter(shares__recipient=user).exclude(owner=user).select_related("institution", "owner")


def assets(user):
    return Asset.objects.filter(owner=user).select_related("account__institution")


def additional_purchases(user):
    return AdditionalPurchase.objects.filter(asset__owner=user).select_related("asset")


def valuations(user):
    return Valuation.objects.filter(asset__owner=user).select_related("asset")


def transactions(user):
    return Transaction.objects.filter(asset__owner=user).select_related("asset")


def import_runs(user):
    return ImportRun.objects.filter(owner=user)
