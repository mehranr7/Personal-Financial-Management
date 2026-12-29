"""Opt-in forecast publisher. Run separately from the loopback finance API."""

import base64
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import socketserver
import time
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PORT = 47831
FIELDS = ("month", "fixed", "variable", "amount", "income", "expenses", "surplus")
NETWORKS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def load_forecast():
    opener = build_opener(ProxyHandler({}), NoRedirect())
    url = "http://127.0.0.1:8000/api/recurring-payments/forecast?months=12"
    with opener.open(url, timeout=4) as response:
        return json.load(response)


def key(secret, purpose):
    return hmac.digest(secret, b"ledgerly/v1/" + purpose, hashlib.sha256)


def respond(
    request, secret, load=load_forecast, *, body=b"", review=None, seen=None, full=False, rpc=False
):
    if len(request) != 96:
        return None
    packet = bytes.fromhex(request.decode("ascii"))
    challenge, tag = packet[:16], packet[16:]
    if not hmac.compare_digest(
        tag, hmac.digest(key(secret, b"rpc" if rpc else b"request"), challenge + body, "sha256")
    ):
        return None
    if seen is not None:
        if challenge in seen:
            return None
        seen.add(challenge)
    if rpc:
        if not full:
            return None
        from .companion_full import exchange

        return exchange(body, challenge, key(secret, b"input"), key(secret, b"output"))
    edits = []
    if body:
        packet = bytes.fromhex(body.decode("ascii"))
        raw = AESGCM(key(secret, b"edits")).decrypt(packet[:12], packet[12:], challenge)
        edits = json.loads(raw)
        if (
            not isinstance(edits, list)
            or len(edits) > 40
            or not all(
                isinstance(e, dict)
                and set(e) == {"id", "base", "choice"}
                and all(isinstance(s, str) and re.fullmatch("[a-f0-9]{32}", s) for s in e.values())
                for e in edits
            )
            or len({e["id"] for e in edits}) != len(edits)
        ):
            raise ValueError("Invalid change set")
    if edits and not review:
        raise ValueError("Review disabled")
    details = review(edits) if review else None
    source = load()
    if source["currency"] != "EUR" or not 1 <= len(source["months"]) <= 12:
        raise ValueError("Invalid source")
    content = {
        "version": 1,
        "currency": "EUR",
        "revision": time.time_ns() // 1_000_000,
        "months": [{field: row[field] for field in FIELDS} for row in source["months"]],
    }
    if details is not None:
        content["review"] = details
    if full:
        content["full"] = True
    iv = secrets.token_bytes(12)
    sealed = AESGCM(key(secret, b"forecast")).encrypt(iv, json.dumps(content).encode(), challenge)
    return base64.b64encode(iv + sealed)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            self.request.settimeout(2)
            deadline = time.monotonic() + 2

            def receive(size):
                result = bytearray()
                while len(result) < size:
                    self.request.settimeout(max(0.001, deadline - time.monotonic()))
                    chunk = self.request.recv(size - len(result))
                    if not chunk or time.monotonic() > deadline:
                        raise ValueError("Incomplete frame")
                    result.extend(chunk)
                return bytes(result)

            request = receive(96)
            size = int(receive(4), 16)
            rpc = size == 65535
            full = getattr(self.server, "full", False)
            registry = getattr(self.server, "registry", None)
            if rpc and (full or registry):
                size = int(receive(8), 16)
                if not 0 < size <= 16777216:
                    return
                deadline = time.monotonic() + 30
            elif not 0 <= size <= 16384:
                return
            body = receive(size)
            review = self.server.review
            if registry:
                device = registry.authenticate(request, body, rpc)
                if device is None:
                    return
                secret, mode = device
                full = mode == "FULL"
                if mode == "VIEW":
                    review = None
            else:
                secret = self.server.secret
            response = respond(
                request,
                secret,
                body=body,
                review=review,
                seen=getattr(self.server, "seen", None),
                full=full,
                rpc=rpc,
            )
            if response:
                self.request.settimeout(30)
                self.request.sendall(response)
        except (OSError, ValueError, KeyError, TypeError, InvalidTag):
            return


def main():
    import os

    if os.name == "nt":
        from .devices import manage

        manage()
        return
    addresses = sorted(
        {
            ip
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]
            if any(ipaddress.ip_address(ip) in net for net in NETWORKS)
        }
    )
    if not addresses:
        raise SystemExit("Connect to your private Wi-Fi network first.")
    print("Select a trusted private network to share encrypted forecasts.")
    for i, ip in enumerate(addresses, 1):
        print(f"{i}. {ip}")
    choice = input("Address number (Enter to cancel): ").strip()
    if choice not in {str(i) for i in range(1, len(addresses) + 1)}:
        return
    host = addresses[int(choice) - 1]
    load_forecast()
    with socketserver.TCPServer((host, PORT), Handler) as server:
        server.seen = set()
        server.review = None
        print("Optional: share categories and up to 40 purchases (merchant, date and amount).")
        print("Anyone with the code can then change eligible categories. A backup will be made.")
        print("FULL grants all paired devices access to private data, imports, edits and deletion.")
        mode = input("FULL for all features, EDIT for categories, Enter for forecasts: ").strip()
        server.full = mode == "FULL"
        if mode in {"EDIT", "FULL"}:
            from .companion_edits import backup, exchange

            backup()
            server.review = exchange
        server.secret = secrets.token_bytes(16)
        print(f"Desktop address: {host}")
        print("Private pairing code:", server.secret.hex("-", 2))
        print("Keep this window open. Ctrl+C revokes the session for every device.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
