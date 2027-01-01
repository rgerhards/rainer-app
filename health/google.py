import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from functools import partial
from urllib.parse import urlsplit
from uuid import UUID

import requests
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.urls import reverse
from django.utils.crypto import salted_hmac
from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_aware
from django.views.decorators.debug import sensitive_variables
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from oauthlib.oauth2 import OAuth2Error

from accounts.services import digest

from .models import GoogleHealthConnection

SCOPE = "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly"
SCOPES = (
    SCOPE,
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
)
LOCATION_SCOPE = "https://www.googleapis.com/auth/googlehealth.location.readonly"
WEIGHT_WRITE_SCOPE = "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.writeonly"
CAPTURE_NOTE_PREFIX = "Rainer-App: "
AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
API = "https://health.googleapis.com/v4"
TIMEOUT = 6
SYNC_SECONDS = 35
PAGE_LIMIT = 40
GOOGLE_USER_ID = re.compile(r"[A-Za-z0-9-]{1,63}")
Error = GoogleHealthConnection.Error


class HealthError(Exception):
    def __init__(self, kind, retry_after=0):
        super().__init__(kind.label)
        self.kind = kind
        self.retry_after = retry_after


@sensitive_variables()
def data_cipher():
    keys = os.environ.get("GOOGLE_HEALTH_FERNET_KEYS", "").split()
    try:
        return MultiFernet([Fernet(key) for key in keys])
    except ValueError:
        raise HealthError(Error.CONFIG) from None


@sensitive_variables()
def decrypt(cipher, encrypted):
    try:
        return cipher.decrypt(bytes(encrypted)).decode()
    except (InvalidToken, UnicodeDecodeError):
        raise HealthError(Error.CONFIG) from None


def authorization_scopes(routes_consent, weight_write_consent=False):
    scopes = (*SCOPES, LOCATION_SCOPE) if routes_consent else SCOPES
    return (*scopes, WEIGHT_WRITE_SCOPE) if weight_write_consent else scopes


@dataclass(frozen=True)
class Client:
    client_id: str
    client_secret: str
    cipher: MultiFernet

    @classmethod
    @sensitive_variables()
    def from_env(cls, *, legacy=False):
        client_id = os.environ.get("GOOGLE_HEALTH_CLIENT_ID")
        secret = os.environ.get("GOOGLE_HEALTH_CLIENT_SECRET")
        if legacy:
            previous_id = os.environ.get("GOOGLE_HEALTH_LEGACY_CLIENT_ID")
            previous_secret = os.environ.get("GOOGLE_HEALTH_LEGACY_CLIENT_SECRET")
            if previous_id or previous_secret:
                client_id, secret = previous_id, previous_secret
        if not (client_id and secret and urlsplit(settings.WEBAUTHN_ORIGIN).scheme == "https"):
            raise HealthError(Error.CONFIG)
        return cls(client_id, secret, data_cipher())

    @sensitive_variables()
    def flow(self, verifier, state, *, routes_consent=False, weight_write_consent=False):
        return Flow.from_client_config(
            {"web": {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "auth_uri": AUTH_URI,
                "token_uri": TOKEN_URI,
            }},
            scopes=authorization_scopes(routes_consent, weight_write_consent),
            redirect_uri=settings.WEBAUTHN_ORIGIN + reverse("health:oauth_callback"),
            state=state,
            code_verifier=verifier,
            autogenerate_code_verifier=False,
        )

    @sensitive_variables()
    def authorization_url(self, verifier, state, *, routes_consent=False, weight_write_consent=False):
        flow = self.flow(verifier, state, routes_consent=routes_consent, weight_write_consent=weight_write_consent)
        with flow.oauth2session:
            url, _ = flow.authorization_url(access_type="offline", prompt="consent select_account")
        return url

    @sensitive_variables()
    def authorize(self, verifier, state, code, *, routes_consent=False, weight_write_consent=False):
        flow = self.flow(verifier, state, routes_consent=routes_consent, weight_write_consent=weight_write_consent)
        try:
            with flow.oauth2session:
                token = flow.fetch_token(code=code, timeout=TIMEOUT)
        except requests.RequestException:
            raise HealthError(Error.NETWORK) from None
        except (OAuth2Error, ValueError, Warning):
            raise HealthError(Error.ACCESS) from None
        try:
            access_token, refresh_token = token["access_token"], token["refresh_token"]
            if not all(isinstance(item, str) and item for item in (access_token, refresh_token)):
                raise ValueError
            granted = token.get("scope")
            if isinstance(granted, str):
                granted = granted.split()
            required = set(authorization_scopes(routes_consent, weight_write_consent))
            if not isinstance(granted, (list, tuple)) or not required.issubset(granted):
                raise HealthError(Error.ACCESS)
            with requests.Session() as session:
                google_user_id = get_json(session, access_token, "users/me/identity")["healthUserId"]
            if not GOOGLE_USER_ID.fullmatch(google_user_id):
                raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError):
            raise HealthError(Error.RESPONSE) from None
        return google_user_id, self.cipher.encrypt(refresh_token.encode())

    @sensitive_variables()
    def refresh_access(self, session, encrypted):
        credentials = Credentials(
            token=None, refresh_token=decrypt(self.cipher, encrypted), token_uri=TOKEN_URI,
            client_id=self.client_id, client_secret=self.client_secret,
        )
        try:
            credentials.refresh(partial(Request(session=session), timeout=TIMEOUT))
        except TransportError:
            raise HealthError(Error.NETWORK) from None
        except RefreshError as exc:
            details = exc.args[-1] if exc.args else None
            if isinstance(details, dict) and details.get("error") in {"invalid_grant", "invalid_token"}:
                raise HealthError(Error.TOKEN) from None
            raise HealthError(Error.NETWORK if exc.retryable else Error.ACCESS) from None
        return credentials.token, self.cipher.encrypt(credentials.refresh_token.encode())


@sensitive_variables()
def get_json(session, token, resource, *, params=None, body=None, timeout=TIMEOUT):
    try:
        options = {
            "headers": {"Authorization": f"Bearer {token}", "Accept-Language": "de"},
            "timeout": timeout, "allow_redirects": False,
        }
        if body is None:
            response = session.get(f"{API}/{resource}", params=params, **options)
        else:
            response = session.post(f"{API}/{resource}", json=body, **options)
    except requests.RequestException:
        raise HealthError(Error.NETWORK) from None
    if response.status_code == 400 and account_not_linked(response):
        raise HealthError(Error.NOT_LINKED)
    if response.status_code == 400 and has_reason(response, "INVALID_PAGE_TOKEN"):
        raise HealthError(Error.PAGE_TOKEN)
    if response.status_code == 401:
        raise HealthError(Error.TOKEN)
    if response.status_code == 403:
        raise HealthError(Error.ACCESS)
    if response.status_code == 429 or response.status_code >= 500:
        delay = retry_after_seconds(response.headers.get("Retry-After", ""))
        kind = Error.RATE_LIMIT if response.status_code == 429 else Error.NETWORK
        raise HealthError(kind, delay)
    if response.status_code != 200:
        raise HealthError(Error.RESPONSE)
    try:
        result = response.json(parse_float=Decimal, parse_int=Decimal)
        if not isinstance(result, dict):
            raise TypeError
        return result
    except (TypeError, ValueError):
        raise HealthError(Error.RESPONSE) from None


def retry_after_seconds(header):
    if header.isascii() and header.isdigit() and len(header) <= 8:
        return int(header)
    try:
        retry_at = parsedate_to_datetime(header)
        return max(0, int((retry_at - datetime.now(timezone.utc)).total_seconds()) + 1)
    except (TypeError, ValueError, OverflowError):
        return 0


@sensitive_variables()
def account_not_linked(response):
    try:
        error = response.json()["error"]
        details = error["details"]
        return error["status"] == "FAILED_PRECONDITION" and any(
            detail.get("reason") == "ACCOUNT_NOT_LINKED" and detail.get("domain") == "health.googleapis.com"
            for detail in details if isinstance(detail, dict)
        )
    except (KeyError, TypeError, ValueError):
        return False


@sensitive_variables()
def has_reason(response, reason):
    try:
        return any(
            detail.get("reason") == reason and detail.get("domain") == "health.googleapis.com"
            for detail in response.json()["error"]["details"] if isinstance(detail, dict)
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


@sensitive_variables()
def google_weight_source_key(google_user_id, name):
    prefix, _, point_id = name.rpartition("/")
    if prefix not in {
        "users/me/dataTypes/weight/dataPoints",
        f"users/{google_user_id}/dataTypes/weight/dataPoints",
    } or not point_id:
        raise HealthError(Error.RESPONSE)
    return digest(f"id:{point_id}")


@sensitive_variables()
def parse_weight(google_user_id, point):
    try:
        name = point.get("name", "")
        if not isinstance(name, str):
            raise ValueError
        if name:
            source_key = google_weight_source_key(google_user_id, name)
        weight = point["weight"]
        physical_time = weight["sampleTime"]["physicalTime"]
        measured_at = parse_datetime(physical_time)
        grams = weight["weightGrams"]
        if measured_at is None or not is_aware(measured_at) or not isinstance(grams, Decimal):
            raise ValueError
        if not grams.is_finite() or not 0 <= grams <= 1000000:
            raise ValueError
        kilograms = (grams / 1000).quantize(Decimal("0.000001"))
        if not name:
            # Some Google data types or sources omit resource IDs.
            identity = [physical_time, str(grams.normalize()), point.get("dataSource", {})]
            source_key = salted_hmac(
                "health.google.weight", json.dumps(identity, default=str, sort_keys=True), algorithm="sha256",
            ).hexdigest()
    except (AttributeError, InvalidOperation, KeyError, TypeError, ValueError, OverflowError):
        raise HealthError(Error.RESPONSE) from None
    return WeightPoint(source_key, measured_at, kilograms, capture_id_from_note(weight.get("notes")))


def capture_id_from_note(note):
    if isinstance(note, str) and note.startswith(CAPTURE_NOTE_PREFIX):
        try:
            return UUID(note.removeprefix(CAPTURE_NOTE_PREFIX))
        except ValueError:
            pass
    return None


@dataclass(frozen=True)
class WeightPoint:
    source_key: str
    measured_at: datetime
    kilograms: Decimal
    capture_id: UUID | None = None
    export_label: str = ""

    @sensitive_variables()
    def encrypt(self, cipher):
        payload = json.dumps([self.measured_at.isoformat(), str(self.kilograms)])
        return cipher.encrypt(payload.encode())

    @classmethod
    @sensitive_variables()
    def from_record(cls, record, cipher):
        measured_at, kilograms = json.loads(decrypt(cipher, record.encrypted_payload))
        return cls(record.source_key, parse_datetime(measured_at), Decimal(kilograms))


@sensitive_variables()
def fetch_weights(connection, client):
    google_user_id = decrypt(client.cipher, connection.encrypted_google_user_id)
    if not GOOGLE_USER_ID.fullmatch(google_user_id):
        raise HealthError(Error.CONFIG)
    deadline = time.monotonic() + SYNC_SECONDS
    weights = {}
    seen_tokens = set()
    with requests.Session() as session:
        access_token, encrypted_refresh_token = client.refresh_access(session, connection.encrypted_refresh_token)
        params = {"pageSize": 1000}
        resource = f"users/{google_user_id}/dataTypes/weight/dataPoints"
        for _ in range(PAGE_LIMIT):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            page = get_json(session, access_token, resource, params=params, timeout=min(TIMEOUT, remaining))
            points = page.get("dataPoints", [])
            next_page_token = page.get("nextPageToken", "")
            if (
                not isinstance(points, list)
                or not isinstance(next_page_token, str)
                or (page and "dataPoints" not in page and "nextPageToken" not in page)
            ):
                raise HealthError(Error.RESPONSE)
            for point in points:
                measurement = parse_weight(google_user_id, point)
                if weights.get(measurement.source_key, measurement) != measurement:
                    raise HealthError(Error.RESPONSE)
                weights[measurement.source_key] = measurement
            if not next_page_token:
                return list(weights.values()), encrypted_refresh_token
            if next_page_token in seen_tokens:
                raise HealthError(Error.RESPONSE)
            seen_tokens.add(next_page_token)
            params["pageToken"] = next_page_token
    raise HealthError(Error.LIMIT)
