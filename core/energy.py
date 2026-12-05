"""Stored results shared by the separate energy updater and web workers."""
import logging

from django.db import DatabaseError

from .models import EnergySnapshot

logger = logging.getLogger(__name__)


def snapshots(sources, *, since):
    try:
        return dict(
            EnergySnapshot.objects.filter(source__in=sources, updated_at__gte=since)
            .values_list("source", "data")
        )
    except DatabaseError:
        logger.warning("Energy snapshots could not be read.")
        return {}
