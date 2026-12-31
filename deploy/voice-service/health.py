"""Check the local TLS listener without loading either model."""
from http.client import HTTPResponse
import socket
import ssl

context = ssl.create_default_context(cafile="voice.pem")
with socket.create_connection(("127.0.0.1", 18473), timeout=6) as sock:
    with context.wrap_socket(sock, server_hostname="172.19.2.4") as tls:
        tls.sendall(b"GET /healthz HTTP/1.0\r\n\r\n")
        with HTTPResponse(tls) as response:
            response.begin()
            if response.status != 204:
                raise SystemExit(1)
