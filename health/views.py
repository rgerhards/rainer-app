import secrets
from datetime import date, datetime, timedelta, timezone as utc_timezone
from hmac import compare_digest

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_GET, require_POST, require_safe

from accounts.models import Account
from accounts.services import digest
from core.branding import APP_NAME

from .archive_api import STREAMS, archive_key
from .archive_charts import CHART_PERIODS, archive_chart, chart_metrics
from .archive_display import display_point
from .archive_sync import BLOCKED_ERRORS, FIRST_SUPPORTED_DAY, archive_start
from .google import Client, HealthError, data_cipher, decrypt
from .models import ArchiveMeasurement, ArchiveStream, CapturedWeight, GoogleHealthAuthorization, GoogleHealthConnection
from .sync import SYNC_LEASE, synchronize
from .weight_capture import weight_observations
from .weight_history import describe_weights, find_outliers

AUTHORIZATION_LIFETIME = timedelta(minutes=10)


@login_required
@require_safe
@sensitive_variables()
def overview(request):
    connection = GoogleHealthConnection.objects.filter(owner=request.user).first()
    history = None
    error = ""
    try:
        observations = weight_observations(request.user)
        if observations:
            history = describe_weights(observations)
    except HealthError as exc:
        error = str(exc)
    running = bool(
        connection and connection.sync_id and connection.last_started_at > timezone.now() - SYNC_LEASE
    )
    return render(request, "health/overview.html", {
        "connection": connection, "history": history, "running": running, "error": error,
    })


@login_required
@require_safe
@sensitive_variables()
def measurements(request):
    page, outliers, error = None, set(), ""
    only_outliers = request.GET.get("auffaellig") == "1"
    try:
        observations = weight_observations(request.user)
        outliers = find_outliers([measurement for measurement, _ in reversed(observations)])
        rows = [
            (measurement, missing, measurement.source_key in outliers)
            for measurement, missing in observations
            if not only_outliers or measurement.source_key in outliers
        ]
        if rows:
            page = Paginator(rows, 50).get_page(request.GET.get("seite"))
    except HealthError as exc:
        error = str(exc)
    template = "health/measurement_results.html" if request.GET.get("fragment") == "1" else "health/measurements.html"
    return render(request, template, {
        "page": page, "has_outliers": bool(outliers), "only_outliers": only_outliers, "error": error,
    })


@login_required
@require_safe
@sensitive_variables()
def archive(request):
    connection = GoogleHealthConnection.objects.filter(owner=request.user, archive_authorized=True).first()
    if connection is None:
        return redirect("health:overview")
    kinds = [spec for spec in STREAMS.values() if spec.key != "weight"]
    spec = next((item for item in kinds if item.key == request.GET.get("typ")), kinds[0])
    try:
        day = date.fromisoformat(request.GET.get("tag", ""))
    except ValueError:
        day = timezone.localdate()
    streams = {stream.kind: stream for stream in ArchiveStream.objects.filter(connection=connection)}
    status = [(item, streams.get(item.key)) for item in STREAMS.values()]
    blocked = any(stream.last_error in BLOCKED_ERRORS for stream in streams.values())
    page, rows, error = None, [], ""
    first_day = None
    try:
        first_day = archive_start()
        stream = streams.get(spec.key)
        if stream is not None:
            cipher = data_cipher()
            if not connection.encrypted_archive_key:
                raise HealthError(GoogleHealthConnection.Error.CONFIG)
            index_secret = decrypt(cipher, connection.encrypted_archive_key)
            day_key = archive_key(index_secret, "day", day.isoformat())
            records = ArchiveMeasurement.objects.filter(stream=stream, day_key=day_key).order_by("pk")
            page = Paginator(records, 100).get_page(request.GET.get("seite"))
            if page:
                rows = [display_point(spec, record, cipher) for record in page]
    except HealthError as failure:
        error = str(failure)
    return render(request, "health/archive.html", {
        "connection": connection, "kinds": kinds, "spec": spec, "day": day, "status": status,
        "rows": rows, "page": page, "error": error, "archive_start": first_day, "blocked": blocked,
    })


@login_required
@require_safe
@sensitive_variables()
def archive_charts(request):
    connection = GoogleHealthConnection.objects.filter(owner=request.user, archive_authorized=True).first()
    if connection is None:
        return redirect("health:overview")

    kinds = {key: spec for key, spec in STREAMS.items() if key != "weight"}
    spec = kinds.get(request.GET.get("typ"), kinds["steps-day"])
    metrics_by_kind = {key: chart_metrics(kind) for key, kind in kinds.items()}
    metrics = metrics_by_kind[spec.key]
    metric_key = request.GET.get("metrik")
    if not any(key == metric_key for key, _ in metrics):
        metric_key = metrics[0][0]
    periods = {str(days): days for days in CHART_PERIODS}
    period = periods.get(request.GET.get("zeitraum"), 7 if spec.mode == "hourly" or spec.key == "heart-rate" else 30)
    utc = spec.mode in {"sample", "hourly"}
    today = timezone.now().astimezone(utc_timezone.utc).date() if utc else timezone.localdate()
    try:
        end_day = date.fromisoformat(request.GET.get("bis", ""))
    except ValueError:
        end_day = today
    end_day = min(max(end_day, FIRST_SUPPORTED_DAY), today)

    error, selected, plot, rows = "", None, None, []
    limited = sampled = False
    try:
        chart = archive_chart(connection, spec, end_day, period)
        limited, sampled = chart["limited"], chart["sampled"]
        selected = next(series for series in chart["series"] if series["key"] == metric_key)
        hourly = chart["interval"] == "hour"
        for label, value, average in zip(chart["labels"], selected["values"], selected["average"]):
            if value is not None:
                stamp_format = "%d.%m.%Y %H:%M UTC" if hourly else "%d.%m.%Y"
                rows.append((datetime.fromisoformat(label).strftime(stamp_format), value, average))
        if rows:
            plot = {
                "labels": chart["labels"], "hourly": hourly,
                "values": selected["values"], "average": selected["average"],
            }
    except HealthError as failure:
        error = str(failure)

    return render(request, "health/archive_charts.html", {
        "kinds": kinds.values(), "spec": spec, "utc": utc, "metrics": metrics,
        "metric_key": metric_key, "metrics_by_kind": metrics_by_kind,
        "periods": CHART_PERIODS, "period": period, "earliest_end": FIRST_SUPPORTED_DAY,
        "end_day": end_day, "start_day": end_day - timedelta(days=period - 1), "today": today,
        "error": error, "selected": selected, "plot": plot, "rows": rows,
        "has_average": plot and any(value is not None for value in plot["average"]),
        "limited": limited, "sampled": sampled,
    })


@login_required
@require_safe
def disclosure(request):
    connection = GoogleHealthConnection.objects.filter(owner=request.user).first()
    return render(request, "health/connect.html", {
        "routes_authorized": bool(connection and connection.routes_authorized),
        "weight_write_authorized": bool(connection and connection.weight_write_authorized),
    })


@login_required
@require_POST
@sensitive_variables()
def connect(request):
    if request.POST.get("archive_consent") != "1":
        messages.error(request, f"Bitte bestätige zuerst, dass {APP_NAME} die beschriebenen Gesundheitsdaten archivieren darf.")
        return redirect("health:disclosure")
    try:
        client = Client.from_env()
    except HealthError as error:
        messages.error(request, str(error))
        return redirect("health:overview")

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    routes_consent = request.POST.get("routes_consent") == "1"
    weight_write_consent = request.POST.get("weight_write_consent") == "1"
    auth_url = client.authorization_url(
        verifier, state, routes_consent=routes_consent, weight_write_consent=weight_write_consent,
    )
    GoogleHealthAuthorization.objects.update_or_create(owner=request.user, defaults={
        "state_hash": digest(state),
        "session_hash": digest(request.session.session_key),
        "encrypted_verifier": client.cipher.encrypt(verifier.encode()),
        "expires_at": timezone.now() + AUTHORIZATION_LIFETIME,
        "consumed": False,
        "archive_consent": True,
        "routes_consent": routes_consent,
        "weight_write_consent": weight_write_consent,
    })
    response = render(request, "health/connect.html", {
        "auth_url": auth_url, "weight_write_consent": weight_write_consent,
    })
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@sensitive_variables()
@transaction.atomic
def consume_authorization(request, state):
    authorization = GoogleHealthAuthorization.objects.select_for_update().filter(
        owner=request.user, expires_at__gt=timezone.now(), consumed=False, archive_consent=True,
    ).first()
    if (
        authorization is None
        or not compare_digest(authorization.state_hash, digest(state))
        or not compare_digest(authorization.session_hash, digest(request.session.session_key))
    ):
        return None
    authorization.consumed = True
    authorization.save(update_fields=["consumed"])
    return authorization


@sensitive_variables()
@transaction.atomic
def save_connection(request, authorization, client, google_user_id, encrypted_token):
    pending = GoogleHealthAuthorization.objects.select_for_update().filter(
        owner=request.user, pk=authorization.pk, state_hash=authorization.state_hash, consumed=True, archive_consent=True,
        expires_at__gt=timezone.now(),
    ).first()
    if pending is None:
        return "Der Verbindungsversuch ist abgelaufen oder wurde ersetzt."
    pending.delete()
    if not Account.objects.filter(
        user=request.user, user__is_active=True, emergency=False, epoch=request.session.get("account_epoch"),
    ).exists():
        return f"Dein Anmeldestatus bei {APP_NAME} hat sich geändert. Bitte erneut anmelden."
    connection = GoogleHealthConnection.objects.select_for_update().filter(owner=request.user).first()
    if connection and decrypt(client.cipher, connection.encrypted_google_user_id) != google_user_id:
        return f"Dieses {APP_NAME}-Konto ist bereits mit einem anderen Google-Health-Konto verbunden."
    if connection is None:
        connection = GoogleHealthConnection(owner=request.user)
    if connection.weight_write_authorized and not pending.weight_write_consent:
        CapturedWeight.objects.filter(export_connection=connection).exclude(
            export_state=CapturedWeight.ExportState.EXPORTED,
        ).update(export_connection=None, retry_at=None)
    grant_routes = pending.routes_consent and not connection.routes_authorized
    connection.encrypted_google_user_id = client.cipher.encrypt(google_user_id.encode())
    connection.encrypted_refresh_token = encrypted_token
    connection.archive_authorized = True
    connection.routes_authorized = pending.routes_consent
    connection.weight_write_authorized = pending.weight_write_consent
    if not connection.encrypted_archive_key:
        connection.encrypted_archive_key = client.cipher.encrypt(secrets.token_hex(32).encode())
    connection.sync_id = None
    connection.last_error = ""
    connection.retry_at = None
    connection.save()
    if grant_routes:
        from .exercise_routes import restart_exercise_history

        restart_exercise_history(connection)
    return ""


@login_required
@require_GET
@sensitive_variables()
def oauth_callback(request):
    response = redirect("health:overview")
    response.headers["Referrer-Policy"] = "no-referrer"
    states = request.GET.getlist("state")
    codes = request.GET.getlist("code")
    if len(states) != 1 or len(states[0]) != 43:
        messages.error(request, "Ungültiger Verbindungsversuch. Bitte erneut beginnen.")
        return response
    state = states[0]
    authorization = consume_authorization(request, state)
    if authorization is None:
        messages.error(request, "Der Verbindungsversuch ist abgelaufen oder ungültig.")
        return response
    if "error" in request.GET or len(codes) != 1 or not codes[0]:
        clear_attempt(authorization)
        messages.error(request, "Die Google-Freigabe wurde abgebrochen oder abgelehnt.")
        return response

    try:
        client = Client.from_env()
        verifier = decrypt(client.cipher, authorization.encrypted_verifier)
        google_user_id, encrypted_token = client.authorize(
            verifier, state, codes[0], routes_consent=authorization.routes_consent,
            weight_write_consent=authorization.weight_write_consent,
        )
        error = save_connection(request, authorization, client, google_user_id, encrypted_token)
    except HealthError as exc:
        clear_attempt(authorization)
        error = str(exc)
    if error:
        messages.error(request, error)
    else:
        messages.success(request, "Google Health ist für das Archiv freigegeben. Du kannst den Abruf jetzt starten.")
    return response


def clear_attempt(authorization):
    GoogleHealthAuthorization.objects.filter(
        pk=authorization.pk, state_hash=authorization.state_hash, consumed=True,
    ).delete()


@login_required
@require_POST
def sync(request):
    success, message = synchronize(request.user, retry_blocked=True)
    if success:
        messages.success(request, message)
    else:
        messages.error(request, message)
    return redirect("health:overview")


@login_required
@require_safe
def removal(request):
    return render(request, "health/remove.html")


@login_required
@require_POST
@transaction.atomic
def remove(request):
    GoogleHealthAuthorization.objects.filter(owner=request.user).delete()
    connection = GoogleHealthConnection.objects.select_for_update().filter(owner=request.user).first()
    if connection is not None:
        connection.delete()
    messages.success(request, "Die Google-Health-Verbindung und das importierte Archiv wurden entfernt.")
    return redirect("health:overview")
