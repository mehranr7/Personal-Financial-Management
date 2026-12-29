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
    import tkinter as tk
    from tkinter import messagebox, ttk

    import qrcode

    from .companion_edits import backup, exchange

    devices = Registry(Path("data/companion-devices.db"))
    root = tk.Tk()
    root.title("Ledgerly · Paired devices")
    root.configure(bg="#f5f9f8")
    root.option_add("*Font", "SegoeUI 10")
    panel = ttk.Frame(root, padding=22)
    panel.pack(fill="both", expand=True)
    ttk.Label(panel, text="Paired devices", font=("Segoe UI", 19, "bold")).pack(anchor="w")
    ttk.Label(panel, text="Use trusted Wi-Fi only. Keep this window open for sync.").pack(
        anchor="w", pady=6
    )
    network = ttk.Frame(panel)
    network.pack(fill="x", pady=8)
    hosts = addresses()
    host = ttk.Combobox(network, values=hosts, width=22, state="readonly")
    if hosts:
        host.current(0)
    host.pack(side="left")
    state = tk.StringVar(value="Paused")
    server = None
    backed_up = False

    def stop(closing=False):
        nonlocal server
        if server:
            server.shutdown()
            server.server_close()
            server = None
        if not closing:
            state.set("Paused")
            host.configure(state="readonly")

    def start():
        nonlocal server, backed_up
        if server:
            stop()
            return
        try:
            if host.get() not in hosts:
                raise ValueError("No private network. Reconnect and reopen.")
            if not backed_up and any(row[2] != "VIEW" for row in devices.list()):
                backup()
                backed_up = True
            server = socketserver.TCPServer((host.get(), PORT), Handler)
            server.registry = devices
            server.review = exchange
            threading.Thread(target=server.serve_forever, daemon=True).start()
            host.configure(state="disabled")
            state.set("Sync running")
        except Exception as error:
            messagebox.showerror("Could not start sync", str(error))

    ttk.Button(network, text="Start / pause", command=start).pack(side="left", padx=10)
    ttk.Label(network, textvariable=state).pack(side="left")
    table = ttk.Treeview(
        panel,
        columns=("name", "permission", "seen"),
        show="headings",
        height=6,
        selectmode="browse",
    )
    for col, title in zip(table["columns"], ("Device", "Access", "Last connection"), strict=True):
        table.heading(col, text=title)
        table.column(col, width=185)
    table.pack(fill="x", pady=10)

    def update():
        for identity, label, mode, last in devices.list():
            values = (label, mode, last or "Not connected")
            if table.exists(identity):
                table.item(identity, values=values)
            else:
                table.insert("", "end", iid=identity, values=values)
        root.after(3500, update)

    def show(identity):
        if not host.get():
            return
        payload = devices.invitation(identity, host.get())
        qr = qrcode.QRCode(box_size=1, border=4)
        qr.add_data(payload)
        qr.make(fit=True)
        cells = qr.get_matrix()
        win = tk.Toplevel(root)
        win.title("Scan once · Keep this code private")
        win.transient(root)
        win.grab_set()
        size = len(cells) * 6
        canvas = tk.Canvas(win, width=size, height=size, bg="white", highlightthickness=0)
        canvas.pack()
        for y, row in enumerate(cells):
            for x, black in enumerate(row):
                if black:
                    canvas.create_rectangle(
                        x * 6, y * 6, x * 6 + 6, y * 6 + 6, fill="#102f32", width=0
                    )
        ttk.Label(win, text="Scan in Ledgerly. Anyone with this QR gets access.").pack(padx=15)
        ttk.Button(win, text="Done", command=win.destroy).pack(pady=12)
        win.after(90000, win.destroy)

    def add():
        nonlocal backed_up
        try:
            if mode.get() != "VIEW" and not backed_up:
                backup()
                backed_up = True
            identity = devices.add(name.get(), mode.get())
            name.delete(0, "end")
            if not server:
                start()
            if server:
                show(identity)
        except Exception as error:
            messagebox.showerror("Could not add device", str(error))

    def revoke():
        if table.selection() and messagebox.askyesno(
            "Revoke device", "Block future sync for this code? Existing offline copies remain."
        ):
            identity = table.selection()[0]
            devices.remove(identity)
            table.delete(identity)

    actions = ttk.Frame(panel)
    actions.pack(fill="x")
    ttk.Button(
        actions, text="Show QR", command=lambda: table.selection() and show(table.selection()[0])
    ).pack(side="left")
    ttk.Button(actions, text="Revoke", command=revoke).pack(side="right")
    ttk.Separator(panel).pack(fill="x", pady=14)
    ttk.Label(panel, text="New device · name and access").pack(anchor="w")
    controls = ttk.Frame(panel)
    controls.pack(fill="x", pady=8)
    name = ttk.Entry(controls, width=30)
    name.pack(side="left")
    mode = ttk.Combobox(controls, values=["VIEW", "EDIT", "FULL"], state="readonly", width=10)
    mode.current(0)
    mode.pack(side="left", padx=10)
    ttk.Button(controls, text="Add and pair", command=add).pack(side="right")
    ttk.Label(
        panel,
        text="VIEW forecasts   ·   EDIT categories   ·   FULL private data, edits and deletion",
    ).pack(anchor="w")
    update()
    if hosts and devices.list():
        start()
    root.mainloop()
    stop(closing=True)
