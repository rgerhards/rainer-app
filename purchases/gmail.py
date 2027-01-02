import base64
import binascii
import json
import os
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone as dt_timezone
from email.policy import default
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from django.db import transaction
from django.utils import timezone
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from oauthlib.oauth2 import OAuth2Error
from requests import RequestException

from .models import GmailAttachment, GmailConnection, GmailProcessedMessage, Receipt
from .payback import parse_balance
from .parser import MAX_PDF_BYTES
from .services import (
    DIFFERENT_ORIGINAL,
    ReceiptInputError,
    _lock_owner,
    gmail_source_id,
    import_receipt,
    register_ambiguous_gmail_sources,
)

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SENDER = "info@kundenkonto.netto-online.de"
ATTACHMENT_PATTERN = re.compile(r"Netto_Kassenbon_[a-z0-9_-]+\.pdf", re.I | re.ASCII)
PAYBACK_SENDER = "service@payback.de"
QUERY = f"from:{SENDER} has:attachment filename:pdf"
BASE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/"
MAX_RESPONSE_BYTES = 15 * 1024 * 1024
MAX_SYNC_SECONDS = 15 * 60
TOKEN_URI = "https://oauth2.googleapis.com/token"
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"


class GmailImportError(Exception):
    pass


def _cipher():
    try:
        return Fernet(os.environ["RAINER_GMAIL_ENCRYPTION_KEY"].encode("ascii"))
    except (KeyError, ValueError, UnicodeError) as exc:
        raise GmailImportError("RAINER_GMAIL_ENCRYPTION_KEY fehlt oder ist ungültig.") from exc


def _api_get(session, path, deadline, params=None):
    if time.monotonic() > deadline:
        raise GmailImportError("Das Zeitlimit des Gmail-Abrufs ist erreicht.")
    try:
        with session.get(
            BASE_URL + path, params=params, timeout=(5, 15), stream=True, allow_redirects=False,
        ) as response:
            if response.status_code != 200:
                raise GmailImportError(f"Gmail antwortet mit HTTP {response.status_code}.")
            raw = bytearray()
            for chunk in response.iter_content(chunk_size=65536):
                raw.extend(chunk)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise GmailImportError("Gmail lieferte eine zu große Antwort.")
                if time.monotonic() > deadline:
                    raise GmailImportError("Das Zeitlimit des Gmail-Abrufs ist erreicht.")
        return json.loads(raw)
    except (RequestException, GoogleAuthError, ValueError) as exc:
        raise GmailImportError(f"Gmail-Abruf fehlgeschlagen ({type(exc).__name__}).") from exc


def connect_mailbox(owner, secrets_path):
    cipher = _cipher()
    try:
        with open(secrets_path, encoding="utf-8") as config_file:
            config = json.load(config_file)
        if (
            set(config) != {"installed"}
            or config["installed"]["auth_uri"] != AUTH_URI
            or config["installed"]["token_uri"] != TOKEN_URI
        ):
            raise GmailImportError("Erwartet wird eine OAuth-Desktop-Konfiguration von Google.")
        flow = InstalledAppFlow.from_client_config(
            config, scopes=[SCOPE], autogenerate_code_verifier=True
        )
        credentials = flow.run_local_server(
            host="127.0.0.1",
            port=8765,
            open_browser=False,
            timeout_seconds=300,
            authorization_prompt_message=(
                "Diese einmalige URL im Browser öffnen und das Gmail-Konto bestätigen.\n{url}"
            ),
            success_message="Autorisierung empfangen. Das Fenster kann geschlossen werden.",
            prompt="consent",
        )
    except (KeyError, OSError, TypeError, ValueError, OAuth2Error, RequestException) as exc:
        raise GmailImportError(f"Gmail-Autorisierung fehlgeschlagen ({type(exc).__name__}).") from exc
    if not credentials.refresh_token:
        raise GmailImportError("Google hat kein Token für den regelmäßigen Abruf geliefert.")
    granted = credentials.granted_scopes
    if granted is not None and set(granted) != {SCOPE}:
        raise GmailImportError("Google hat einen unerwarteten Satz von Berechtigungen geliefert.")
    with AuthorizedSession(credentials) as session:
        mailbox = _api_get(session, "profile", time.monotonic() + 30).get("emailAddress")
    if not mailbox:
        raise GmailImportError("Das autorisierte Gmail-Konto konnte nicht bestimmt werden.")
    serialized = credentials.to_json(strip=["token", "expiry"]).encode("utf-8")
    with transaction.atomic():
        _lock_owner(owner.pk)
        existing = GmailConnection.objects.filter(owner=owner).first()
        if existing and existing.mailbox.casefold() != mailbox.casefold():
            raise GmailImportError("Vor einem Postfachwechsel muss die alte Verbindung getrennt werden.")
        GmailConnection.objects.update_or_create(
            owner=owner, defaults={"mailbox": mailbox, "encrypted_credentials": cipher.encrypt(serialized)}
        )


def _credentials(connection):
    try:
        raw = _cipher().decrypt(bytes(connection.encrypted_credentials))
        return Credentials.from_authorized_user_info(json.loads(raw), scopes=[SCOPE])
    except (InvalidToken, ValueError) as exc:
        raise GmailImportError("Die gespeicherte Gmail-Autorisierung kann nicht gelesen werden.") from exc


def _message_ids(session, query, deadline):
    page_token = None
    requested_tokens = set()
    while True:
        params = {"q": query, "maxResults": 100}
        if page_token:
            params["pageToken"] = page_token
        page = _api_get(session, "messages", deadline, params)
        yield from (message["id"] for message in page.get("messages", []))
        page_token = page.get("nextPageToken")
        if not page_token:
            return
        if page_token in requested_tokens:
            raise GmailImportError("Gmail wiederholt eine Ergebnisseite.")
        requested_tokens.add(page_token)


def _pdf_parts(root):
    parts = [root]
    while parts:
        part = parts.pop()
        parts.extend(reversed(part.get("parts", [])))
        if (
            part.get("mimeType", "").casefold() == "application/pdf"
            and ATTACHMENT_PATTERN.fullmatch(part.get("filename", ""))
        ):
            yield part


def _read_attachment(session, url, body, deadline):
    if body.get("size", 0) > MAX_PDF_BYTES:
        raise ReceiptInputError("Anhang überschreitet das PDF-Größenlimit.")
    attachment_id = body.get("attachmentId")
    if attachment_id:
        body = _api_get(session, url + "/attachments/" + quote(attachment_id, safe=""), deadline)
    encoded = body.get("data", "")
    if len(encoded) > ((MAX_PDF_BYTES + 2) // 3) * 4:
        raise ReceiptInputError("Anhang überschreitet das PDF-Größenlimit.")
    try:
        return base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ReceiptInputError("Gmail-Anhang ist nicht gültig kodiert.") from exc


def _matches_sender(headers, sender=SENDER):
    from_values = [header["value"] for header in headers if header["name"].casefold() == "from"]
    if len(from_values) != 1:
        return False
    try:
        header = default.header_factory("From", from_values[0])
    except (IndexError, ValueError):
        return False
    return (
        not header.defects
        and len(header.groups) == 1
        and header.groups[0].display_name is None
        and len(header.addresses) == 1
        and header.addresses[0].addr_spec.casefold() == sender
    )


def _record_sender(connection, receipt_id):
    if receipt_id is not None:
        Receipt.objects.filter(pk=receipt_id, owner=connection.owner).exclude(gmail_sender=SENDER).update(
            gmail_sender=SENDER,
        )


def _html_parts(part):
    if part.get("filename"):
        return
    if part.get("mimeType") == "text/html":
        data = part.get("body", {}).get("data", "")
        try:
            yield base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8")
        except (ValueError, binascii.Error):
            return
    elif part.get("mimeType", "").startswith("multipart/"):
        for child in part.get("parts", []):
            yield from _html_parts(child)


def _record_payback(connection, message):
    balances = {parse_balance(html) for html in _html_parts(message["payload"])}
    balances.discard(None)
    if len(balances) != 1 or max(balances) > 2_147_483_647:
        return
    received = datetime.fromtimestamp(int(message["internalDate"]) / 1000, dt_timezone.utc)
    with transaction.atomic():
        current = GmailConnection.objects.select_for_update().get(pk=connection.pk)
        if current.payback_received is None or received > current.payback_received:
            current.payback_points = balances.pop()
            current.payback_received = received
            current.save(update_fields=["payback_points", "payback_received"])


def _check_message(session, connection, message_id, deadline):
    url = "messages/" + quote(message_id, safe="")
    message = _api_get(session, url, deadline, {"format": "full"})
    payload = message.get("payload", {})
    if _matches_sender(payload.get("headers", []), PAYBACK_SENDER):
        _record_payback(connection, message)
        return 0, 0
    if not _matches_sender(payload.get("headers", [])):
        return 0, 0
    parts = list(_pdf_parts(payload))
    filenames = Counter(part["filename"] for part in parts)
    duplicates = {filename for filename, count in filenames.items() if count > 1}
    part_ids = [part.get("partId", "") for part in parts]
    if len(set(part_ids)) != len(part_ids) or any(
        not part.get("partId") for part in parts if part["filename"] in duplicates
    ):
        raise GmailImportError("Gmail lieferte mehrdeutige MIME-Teilkennungen.")
    register_ambiguous_gmail_sources(
        connection.owner, [gmail_source_id(message_id, filename) for filename in duplicates]
    )
    imported = rejected = 0
    for part in parts:
        body = part.get("body", {})
        filename = part["filename"]
        part_id = part.get("partId", "")
        source = {
            "connection": connection,
            "message_id": message_id,
            "part_id": part_id,
        }
        existing = GmailAttachment.objects.filter(**source).first()
        repeated = filename in duplicates
        retry = existing and repeated and existing.rejection == DIFFERENT_ORIGINAL
        if existing and not retry:
            _record_sender(connection, existing.receipt_id)
            continue
        receipt, rejection, created = None, "", False
        try:
            data = _read_attachment(session, url, body, deadline)
            receipt, created = import_receipt(
                connection.owner, filename, data,
                assisted_source_id=gmail_source_id(message_id, filename, part_id if repeated else None),
            )
        except ReceiptInputError as exc:
            rejection = str(exc)
        values = {"attachment_id": body.get("attachmentId", ""), "receipt": receipt, "rejection": rejection}
        with transaction.atomic():
            if retry:
                linked = GmailAttachment.objects.filter(pk=existing.pk, rejection=DIFFERENT_ORIGINAL).update(**values)
                attached_receipt_id = receipt.pk if linked and receipt else None
            else:
                attachment, linked = GmailAttachment.objects.get_or_create(**source, defaults=values)
                attached_receipt_id = attachment.receipt_id
            _record_sender(connection, attached_receipt_id)
        imported += created
        rejected += bool(linked and rejection)
    return imported, rejected


def sync_mailbox(connection, full=False):
    started = timezone.now()
    deadline = time.monotonic() + MAX_SYNC_SECONDS
    receipts = QUERY
    payback = f"from:{PAYBACK_SENDER} Punktestand"
    if connection.cursor and not full:
        after = connection.cursor - timedelta(days=2)
        window = f" after:{int(after.timestamp())}"
        receipts += window
        if connection.payback_received:
            payback += window
    query = f"{{({receipts}) ({payback})}} before:{int(started.timestamp())}"
    imported = rejected = 0
    with AuthorizedSession(_credentials(connection)) as session:
        for message_id in _message_ids(session, query, deadline):
            source = {"connection": connection, "message_id": message_id}
            if not full and GmailProcessedMessage.objects.filter(**source).exists():
                continue
            new, invalid = _check_message(session, connection, message_id, deadline)
            GmailProcessedMessage.objects.get_or_create(**source)
            imported += new
            rejected += invalid
    with transaction.atomic():
        current = GmailConnection.objects.select_for_update().get(pk=connection.pk)
        if current.cursor is None or current.cursor < started:
            current.cursor = started
            current.last_success = timezone.now()
            current.save(update_fields=["cursor", "last_success"])
    return imported, rejected
