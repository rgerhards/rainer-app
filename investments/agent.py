"""Agent-API der Geldanlagen (Rechte siehe ``apps.py``, Tokens in ``core.agents``).

Ein Agent, etwa ein Browser-Agent, der Bankseiten oder PDF-Depotauszüge liest,
sendet strukturierte Einträge im Importformat; Bankzugangsdaten erhält die App nie.
"""
import json

from django.db.models import Max
from django.http import JsonResponse, UnreadablePostError
from django.views.decorators.http import require_GET, require_POST

from core.agents import agent_endpoint, json_error

from . import access, importer
from .models import ImportRun


@require_GET
@agent_endpoint("investments.read")
def api_positions(request):
    assets = access.assets(request.agent_user).annotate(last_date=Max("valuations__date"))
    return JsonResponse({"format": importer.FORMAT, "anlagen": [
        {
            "bank": asset.account.institution.name, "depot": asset.account.name,
            "depot_art": asset.account.kind, "anlage": asset.name, "isin": asset.isin,
            "anlageklasse": asset.asset_class, "aufgeloest": asset.closed_on is not None,
            "letzter_stichtag": asset.last_date.isoformat() if asset.last_date else None,
        }
        for asset in assets
    ]})


@require_POST
@agent_endpoint("investments.import")
def api_import(request):
    if request.content_type != "application/json":
        return json_error("invalid_request", 415, "Content-Type application/json erwartet.")
    try:
        body = request.read(importer.MAX_BYTES + 1)
        if len(body) > importer.MAX_BYTES:
            return json_error("too_large", 413)
        data = json.loads(body.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError
        source, rows = importer.parse_json(data)
    except importer.ImportFormatError as problem:
        return json_error("invalid_request", 400, str(problem))
    except (ValueError, UnicodeDecodeError, UnreadablePostError, RecursionError):
        return json_error("invalid_request", 400, "JSON-Objekt erwartet.")
    token = request.agent_token
    report = importer.run_import(
        request.agent_user, rows, channel=ImportRun.Channel.AGENT, source=source or token.name, token=token,
        may_create=token.has_scope("investments.create"),
        overwrite=data.get("ueberschreiben", False) is True, dry_run=data.get("nur_pruefen", False) is True,
    )
    return JsonResponse(report.as_dict(), status=200 if report.ok else 422)
