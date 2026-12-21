"""Download a public recipe page without letting the server reach internal addresses.

Every hop (including redirects) is resolved first; only globally routable
addresses are accepted, and the connection goes to exactly the checked
address so a second DNS answer cannot redirect it (DNS rebinding).
"""

import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import quote, urljoin, urlsplit

TIMEOUT_SECONDS = 10
MAX_PAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_REDIRECTS = 4
TOTAL_SECONDS = 25
_BLOCKED_V6 = [ipaddress.ip_network(net) for net in (
    "64:ff9b::/96", "64:ff9b:1::/48", "::/96", "fec0::/10", "2002::/16", "2001::/32",
)]
USER_AGENT = "Mozilla/5.0 (compatible; RainerApp-Rezeptimport/1.0)"
ALLOWED_PORTS = {"http": 80, "https": 443}


class FetchError(ValueError):
    """Shown to the user; never contains internal details."""


def _checked_address(host, port):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as error:
        raise FetchError("Die Adresse konnte nicht aufgelöst werden.") from error
    addresses = []
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if isinstance(address, ipaddress.IPv6Address):
            if address.ipv4_mapped:
                address = address.ipv4_mapped
            elif any(address in network for network in _BLOCKED_V6):
                raise FetchError("Diese Adresse ist nicht öffentlich erreichbar und wird nicht abgerufen.")
        if not address.is_global or address.is_multicast:
            raise FetchError("Diese Adresse ist nicht öffentlich erreichbar und wird nicht abgerufen.")
        addresses.append(str(address))
    if not addresses:
        raise FetchError("Die Adresse konnte nicht aufgelöst werden.")
    return addresses[0]


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, ip, **kwargs):
        super().__init__(host, **kwargs)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, ip, **kwargs):
        super().__init__(host, context=ssl.create_default_context(), **kwargs)
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def validate_url(url):
    parts = urlsplit(url.strip())
    if parts.scheme not in ALLOWED_PORTS or not parts.hostname:
        raise FetchError("Bitte gib eine vollständige Internetadresse mit https:// an.")
    if parts.username or parts.password:
        raise FetchError("Adressen mit Zugangsdaten werden nicht abgerufen.")
    try:
        port = parts.port or ALLOWED_PORTS[parts.scheme]
    except ValueError as error:
        raise FetchError("Die Adresse enthält einen ungültigen Port.") from error
    if port != ALLOWED_PORTS[parts.scheme]:
        raise FetchError("Nur die Standardports 80 und 443 werden abgerufen.")
    return parts, port


def fetch(url, *, max_bytes=MAX_PAGE_BYTES, accept="text/html,application/xhtml+xml,application/ld+json"):
    """Return (final_url, content_type, body)."""
    deadline = time.monotonic() + TOTAL_SECONDS
    for _ in range(MAX_REDIRECTS + 1):
        parts, port = validate_url(url)
        ip = _checked_address(parts.hostname, port)
        connection_class = _PinnedHTTPSConnection if parts.scheme == "https" else _PinnedHTTPConnection
        if time.monotonic() > deadline:
            raise FetchError("Die Seite antwortet zu langsam.")
        connection = connection_class(parts.hostname, ip, port=port, timeout=TIMEOUT_SECONDS)
        safe = "/%:@!$&'()*+,;=-._~"
        path = quote(parts.path or "/", safe=safe)
        if parts.query:
            path += "?" + quote(parts.query, safe=safe + "?")
        try:
            connection.request("GET", path, headers={
                "User-Agent": USER_AGENT, "Accept": accept, "Accept-Language": "de,en;q=0.8",
            })
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location:
                    raise FetchError("Die Seite leitet ohne Ziel weiter.")
                url = urljoin(url, location)
                continue
            if response.status != 200:
                raise FetchError(f"Die Seite antwortet mit Status {response.status}.")
            length = response.getheader("Content-Length")
            if length and length.isdigit() and int(length) > max_bytes:
                raise FetchError("Die Seite ist zu groß.")
            chunks, size = [], 0
            while True:
                if time.monotonic() > deadline:
                    raise FetchError("Die Seite antwortet zu langsam.")
                chunk = response.read1(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise FetchError("Die Seite ist zu groß.")
                chunks.append(chunk)
            return url, response.getheader("Content-Type") or "", b"".join(chunks)
        except (OSError, http.client.HTTPException, ssl.SSLError, UnicodeError) as error:
            raise FetchError("Die Seite konnte nicht abgerufen werden.") from error
        finally:
            connection.close()
    raise FetchError("Die Seite leitet zu oft weiter.")
