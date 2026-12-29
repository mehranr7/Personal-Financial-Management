"""Desktop-owned device registry. Secrets use Windows current-user DPAPI."""

import ctypes
import hmac
import json
import os
import secrets
import socket
import socketserver
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

from .companion import NETWORKS, PORT, Handler, key


def protect(data, decrypt=False):
    if os.name != "nt":
        raise RuntimeError("The persistent registry requires Windows DPAPI.")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    source = ctypes.create_string_buffer(data)
    encoded = Blob(len(data), ctypes.addressof(source))
    output = Blob()
    lib = ctypes.windll.crypt32
    call = lib.CryptUnprotectData if decrypt else lib.CryptProtectData
    if not call(ctypes.byref(encoded), None, None, None, None, 1, ctypes.byref(output)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(output.data))


class Registry:
    def __init__(self, path, codec=protect):
        self.path, self.codec = path, codec
        path.parent.mkdir(exist_ok=True, parents=True)
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, label TEXT UNIQUE,
                    mode TEXT, secret BLOB, last_seen TEXT);
                CREATE TABLE IF NOT EXISTS requests(
                    device TEXT, nonce BLOB, PRIMARY KEY(device,nonce));
            """)

    def add(self, label, mode):
        label = label.strip()
        if not 1 <= len(label) <= 40 or mode not in ("FULL", "EDIT", "VIEW"):
            raise ValueError("Choose a device name and permission.")
        identity = secrets.token_hex(8)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT INTO devices VALUES(?,?,?,?,NULL)",
                (identity, label, mode, self.codec(secrets.token_bytes(16))),
            )
        return identity

    def list(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT id,label,mode,last_seen FROM devices ORDER BY label"
            ).fetchall()

    def remove(self, identity):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM devices WHERE id=?", (identity,))
            db.execute("DELETE FROM requests WHERE device=?", (identity,))

    def invitation(self, identity, host):
        with closing(sqlite3.connect(self.path)) as db:
            label, secret = db.execute(
                "SELECT label,secret FROM devices WHERE id=?", (identity,)
            ).fetchone()
        return json.dumps(
            dict(app="ledgerly", v=1, host=host, name=label, code=self.codec(secret, True).hex()),
            separators=(",", ":"),
        )

    def authenticate(self, request, body, rpc):
        packet = bytes.fromhex(request.decode("ascii"))
        nonce, tag = packet[:16], packet[16:]
        with closing(sqlite3.connect(self.path)) as db, db:
            for identity, mode, blob in db.execute("SELECT id,mode,secret FROM devices"):
                if rpc and mode != "FULL":
                    continue
                secret = self.codec(blob, True)
                check = hmac.new(key(secret, b"rpc" if rpc else b"request"), nonce, "sha256")
                check.update(body)
                if not hmac.compare_digest(tag, check.digest()):
                    continue
                db.execute("BEGIN IMMEDIATE")
                if not db.execute(
                    "UPDATE devices SET last_seen=datetime('now','localtime') WHERE id=?",
                    (identity,),
                ).rowcount:
                    return None
                if (
                    body
                    and not db.execute(
                        "INSERT OR IGNORE INTO requests VALUES(?,?)", (identity, nonce)
                    ).rowcount
                ):
                    return None
                return secret, mode
        return None


def addresses():
    from ipaddress import ip_address

    candidates = socket.gethostbyname_ex(socket.gethostname())[2]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            # Route lookup only. No payload is sent.
            probe.connect(("192.0.2.1", 9))
            candidates.insert(0, probe.getsockname()[0])
        except OSError:
            pass
    return list(
        dict.fromkeys(ip for ip in candidates if any(ip_address(ip) in net for net in NETWORKS))
    )


def manage():
    import webbrowser

    webbrowser.open("http://127.0.0.1:5173/devices")


class SyncManager:
    def __init__(self, registry):
        self.devices = registry
        self.lock = threading.RLock()
        self.server = None
        self.backed_up = False
        with closing(sqlite3.connect(registry.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS listener (id INTEGER PRIMARY KEY, host TEXT)")

    def remember(self, host):
        with closing(sqlite3.connect(self.devices.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO listener VALUES (1, ?)", (host,))

    def resume(self):
        with closing(sqlite3.connect(self.devices.path)) as db:
            row = db.execute("SELECT host FROM listener WHERE id=1").fetchone()
        if row and row[0] and self.devices.list() and row[0] in addresses():
            self.start(row[0])

    def stop(self):
        with self.lock:
            if self.server:
                self.server.shutdown()
                self.server.server_close()
                self.server = None

    def start(self, host, mode="VIEW"):
        from .companion_edits import backup, exchange

        if host not in addresses():
            raise ValueError("Select an available private network address.")
        if self.server and self.server.server_address[0] != host:
            raise ValueError("Pause sync before switching networks.")
        if not self.backed_up and (
            mode != "VIEW" or any(row[2] != "VIEW" for row in self.devices.list())
        ):
            backup()
            self.backed_up = True
        if not self.server:
            server = socketserver.TCPServer((host, PORT), Handler)
            server.registry = self.devices
            server.review = exchange
            threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()
            self.server = server
        self.remember(host)

    def update(self, action, host="", label="", mode="VIEW", identity=""):
        import qrcode

        with self.lock:
            result = {}
            rows = self.devices.list()
            if action in ("qr", "remove") and identity not in {row[0] for row in rows}:
                raise ValueError("Device no longer exists.")
            if action == "pause":
                self.stop()
                self.remember(None)
            elif action == "remove":
                self.devices.remove(identity)
                if len(rows) == 1:
                    self.stop()
                    self.remember(None)
            elif action == "start":
                if not rows:
                    raise ValueError("Add a device first.")
                self.start(host)
            elif action in ("add", "qr"):
                if action == "add":
                    if not label.strip() or len(label.strip()) > 40 or mode not in ("VIEW","EDIT","FULL"):
                        raise ValueError("Choose a device name and permission.")
                    if any(row[1].casefold() == label.strip().casefold() for row in rows):
                        raise ValueError("Choose a different device name.")
                    self.start(host, mode)
                    identity = self.devices.add(label, mode)
                if not self.server:
                    raise ValueError("Resume sync to show the QR code.")
                qr = qrcode.QRCode(border=4)
                qr.add_data(self.devices.invitation(identity, self.server.server_address[0]))
                result.update(matrix=qr.get_matrix(), identity=identity)
            elif action != "status":
                raise ValueError("Unknown device action.")
            result.update(
                hosts=addresses(),
                active=self.server.server_address[0] if self.server else None,
                devices=[
                    dict(id=i, name=n, mode=m, seen=s) for i, n, m, s in self.devices.list()
                ],
            )
            return result
