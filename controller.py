import fcntl
import hashlib
import ipaddress
import json
import math
import os
import re
import secrets
import subprocess
import sys
import webbrowser
from argparse import ArgumentParser
from contextlib import nullcontext
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock, Thread
from time import monotonic

from gi.repository import GLib

from bluetooth import BluetoothRemote
from desktop import ACTIONS, MAX_POINTER_DELTA, ControlError, Desktop
from qr import qr_image


PORT = 8765
COOKIE = "remote_control"
WEB = Path(__file__).resolve().parent / "web"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/controller.js": ("controller.js", "text/javascript"),
    "/bluetooth.js": ("bluetooth.js", "text/javascript"),
}
PAIRING_ASSETS = {
    "/": ("pairing.html", "text/html"),
    "/style.css": ASSETS["/style.css"],
    "/pairing.js": ("pairing.js", "text/javascript"),
}
PAIRING_TTL = 300


class Pairing:
    def __init__(self, file):
        self.file = file
        self.digest = file.read_text().strip() if file.exists() else ""
        self.code = None
        self.ticket = None
        self.expires = 0
        self.attempts = 0
        self.lock = RLock()

    def open(self):
        with self.lock:
            self.code = f"{secrets.randbelow(1_000_000):06d}"
            self.ticket = secrets.token_urlsafe(24)
            self.expires = monotonic() + PAIRING_TTL
            self.attempts = 5
            return self.code

    def valid(self, token):
        digest = hashlib.sha256(token.encode()).hexdigest()
        return bool(self.digest) and secrets.compare_digest(self.digest, digest)

    def accept(self, credential, *, scanned=False):
        with self.lock:
            expected = self.ticket if scanned else self.code
            if not expected or monotonic() >= self.expires or (not scanned and self.attempts <= 0):
                raise ControlError(429, "This pairing link or code is no longer active. Generate a new QR code on the computer.")
            if not secrets.compare_digest(expected, credential):
                if not scanned:
                    self.attempts -= 1
                raise ControlError(403, "Incorrect pairing link or code.")
            token = secrets.token_urlsafe(32)
            self.remember(token)
            return token

    def remember(self, token):
        with self.lock:
            digest = hashlib.sha256(token.encode()).hexdigest()
            with NamedTemporaryFile(mode="w", dir=self.file.parent, delete_on_close=False) as temporary:
                temporary.write(digest + "\n")
                temporary.close()
                os.replace(temporary.name, self.file)
            self.digest = digest
            self.code = None
            self.ticket = None

    def revoke(self):
        with self.lock:
            self.file.unlink(missing_ok=True)
            self.digest = ""
            self.code = None
            self.ticket = None


class Server(ThreadingHTTPServer):
    def __init__(self, address, port, network, pairing, desktop, handler=None):
        self.network = network
        self.pairing = pairing
        self.desktop = desktop
        super().__init__((address, port), handler or Handler)
        self.host = f"{address}:{self.server_port}"
        self.origin = "http://" + self.host

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(4)
        return connection, address


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, status, body=b"", content_type="application/json", cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, payload, cookie=None):
        self.reply(status, json.dumps(payload).encode(), cookie=cookie)

    def check_host(self):
        return (
            ipaddress.ip_address(self.client_address[0]) in self.server.network
            and self.headers.get_all("Host") == [self.server.host]
        )

    def token(self):
        try:
            token = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            return ""
        return token.value if token else ""

    def do_GET(self):
        if not self.check_host():
            return self.json(403, {"error": "Open the remote using the link from the computer's pairing page."})
        if self.path == "/session":
            with self.server.pairing.lock:
                return self.json(200, {"paired": self.server.pairing.valid(self.token())})
        asset = self.path.partition("?")[0]
        if asset in ASSETS:
            file, content_type = ASSETS[asset]
            return self.reply(200, (WEB / file).read_bytes(), content_type)
        return self.json(404, {"error": "Page not found."})

    def read_payload(self):
        sizes = self.headers.get_all("Content-Length", [])
        if (
            self.headers.get_content_type() != "application/json"
            or self.headers.get("Transfer-Encoding") is not None
            or len(sizes) != 1 or not sizes[0].isascii() or not sizes[0].isdigit()
            or len(sizes[0]) > 3 or not 0 < int(sizes[0]) <= 256
        ):
            raise ControlError(400, "Invalid request format.")
        try:
            payload = json.loads(self.rfile.read(int(sizes[0])))
        except (ValueError, TimeoutError) as error:
            raise ControlError(400, "Invalid request format.") from error
        if not isinstance(payload, dict):
            raise ControlError(400, "Invalid request format.")
        return payload

    def pair_phone(self, payload):
        ticket = payload.get("ticket")
        if ticket is not None:
            if not isinstance(ticket, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32}", ticket):
                raise ControlError(400, "Scan the QR code on the computer's pairing page.")
            token = self.server.pairing.accept(ticket, scanned=True)
        else:
            code = payload.get("code")
            if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
                raise ControlError(400, "Enter the 6-digit code from the computer's pairing page.")
            token = self.server.pairing.accept(code)
        cookie = f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000"
        return self.json(200, {"paired": True}, cookie)

    def do_POST(self):
        if not self.check_host() or self.headers.get_all("Origin") != [self.server.origin]:
            return self.json(403, {"error": "Open the remote using the link from the computer's pairing page."})
        try:
            payload = self.read_payload()
            if self.path == "/pair":
                return self.pair_phone(payload)
            if self.path != "/action":
                raise ControlError(404, "Unknown command.")
            action = payload.get("action")
            if not isinstance(action, str) or action not in ACTIONS:
                raise ControlError(400, "Unknown command.")
            movement = ()
            if action == "pointer-move":
                movement = (payload.get("dx"), payload.get("dy"))
                if not all(type(value) in (int, float) and -MAX_POINTER_DELTA <= value <= MAX_POINTER_DELTA
                           for value in movement):
                    raise ControlError(400, "Invalid pointer movement.")
            if not self.server.pairing.lock.acquire(blocking=False):
                raise ControlError(503, "The computer is busy. Try again.")
            try:
                if not self.server.pairing.valid(self.token()):
                    raise ControlError(401, "Pair your phone again from the computer's pairing page.")
                self.server.desktop.perform(action, *movement)
            finally:
                self.server.pairing.lock.release()
        except ControlError as error:
            return self.json(error.status, {"error": str(error)})
        except (GLib.Error, OSError, subprocess.SubprocessError) as error:
            print(f"Command failed: {error}", file=sys.stderr)
            return self.json(503, {"error": "The computer could not run this command."})
        self.reply(HTTPStatus.NO_CONTENT)


class PairingHandler(Handler):
    def authorized(self):
        header = self.headers.get("Authorization", "")
        return header.isascii() and secrets.compare_digest(header, "Bearer " + self.server.admin_key)

    def do_GET(self):
        if not self.check_host():
            return self.json(403, {"error": "Open the pairing page on the computer."})
        if self.path in PAIRING_ASSETS:
            file, content_type = PAIRING_ASSETS[self.path]
            return self.reply(200, (WEB / file).read_bytes(), content_type)
        if self.path != "/pairing":
            return self.json(404, {"error": "Page not found."})
        if not self.authorized():
            return self.json(401, {"error": "Open the latest pairing link from the computer's terminal."})
        pairing = self.server.pairing
        with pairing.lock:
            paired = bool(pairing.digest)
            seconds = max(0, math.ceil(pairing.expires - monotonic())) if pairing.ticket else 0
            ticket = pairing.ticket if seconds else None
            code = pairing.code if ticket and pairing.attempts else None
        try:
            qr = qr_image(self.server.phone_origin + "/#pair=" + ticket) if ticket and self.server.phone_origin else None
        except OSError as error:
            print(f"QR generation failed: {error}", file=sys.stderr)
            return self.json(503, {"error": "Could not generate the QR code. Check that qrencode-libs is installed."})
        return self.json(200, {
            "paired": paired,
            "qr": qr,
            "code": code,
            "seconds": seconds,
            "input": bool(self.server.desktop.session),
            "wifi": self.server.phone_origin is not None,
            "bluetooth": self.server.bluetooth.pairing_status() if self.server.bluetooth else None,
        })

    def do_POST(self):
        if (not self.check_host() or self.headers.get_all("Origin") != [self.server.origin]
                or not self.authorized()):
            return self.json(403, {"error": "Open the pairing page on the computer."})
        try:
            payload = self.read_payload()
            if self.path == "/new" and self.server.phone_origin:
                self.server.pairing.open()
            elif self.path == "/revoke" and self.server.phone_origin:
                self.server.pairing.revoke()
            elif self.path == "/bluetooth/allow" and self.server.bluetooth:
                self.server.bluetooth.approve(payload.get("id"))
            elif self.path == "/bluetooth/revoke" and self.server.bluetooth:
                self.server.bluetooth.revoke()
            elif self.path == "/input":
                GLib.idle_add(self.server.enable_input)
            else:
                return self.json(404, {"error": "Unknown command."})
        except ControlError as error:
            return self.json(error.status, {"error": str(error)})
        except OSError as error:
            print(f"Pairing update failed: {error}", file=sys.stderr)
            return self.json(503, {"error": "Could not update pairing access."})
        return self.reply(HTTPStatus.NO_CONTENT)


class PairingServer(Server):
    def __init__(self, pairing, desktop, phone_origin, enable_input):
        self.admin_key = secrets.token_urlsafe(24)
        self.phone_origin = phone_origin
        self.enable_input = enable_input
        self.bluetooth = None
        super().__init__("127.0.0.1", 0, ipaddress.ip_network("127.0.0.1/32"),
                         pairing, desktop, PairingHandler)
        self.link = self.origin + "/#setup=" + self.admin_key


def wifi_address():
    interfaces = json.loads(subprocess.check_output(["ip", "-j", "-4", "address", "show", "up", "scope", "global"]))
    for interface in interfaces:
        if not (Path("/sys/class/net") / interface["ifname"] / "wireless").exists():
            continue
        for address in interface["addr_info"]:
            return ipaddress.IPv4Interface(f"{address['local']}/{address['prefixlen']}")
    return None


def main():
    parser = ArgumentParser(description="Run GNOME Phone Remote on Wi-Fi or direct Bluetooth.")
    parser.add_argument("--bluetooth", action="store_true", help="enable Bluetooth alongside Wi-Fi when available")
    args = parser.parse_args()
    os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    address = wifi_address()
    if not address and not args.bluetooth:
        raise RuntimeError("Connect the computer to Wi-Fi with an IPv4 address, then try again.")
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "remote-control"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / "instance.lock").open("a") as instance:
        try:
            fcntl.flock(instance, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Remote Control is already running.") from error
        pairing = Pairing(state / "pairing.sha256")
        desktop = Desktop()
        bluetooth = None
        loop = GLib.MainLoop()

        def enable_input():
            try:
                print("Approve keyboard and mouse access on the computer if GNOME prompts you.", flush=True)
                desktop.connect_input()
                print("Keyboard and mouse ready.", flush=True)
            except (GLib.Error, RuntimeError) as error:
                print(f"Keyboard and mouse unavailable: {error}\nRetry from the pairing page.", flush=True)

        def show_code():
            print(f"Pairing code: {pairing.open()} (valid for 5 minutes)", flush=True)

        def terminal():
            for line in sys.stdin:
                command = line.strip().lower()
                if command == "pair" and address:
                    show_code()
                elif command == "revoke" and address:
                    try:
                        pairing.revoke()
                        print("Browser access revoked. Type pair to connect a phone.", flush=True)
                    except OSError as error:
                        print(f"Could not revoke access: {error}", file=sys.stderr)
                elif command == "keyboard":
                    GLib.idle_add(enable_input)
                elif command:
                    print("Commands: pair, revoke, keyboard. Press Ctrl+C to stop.", flush=True)

        with (
            (Server(str(address.ip), PORT, address.network, pairing, desktop) if address else nullcontext()) as server,
            PairingServer(pairing, desktop, server.origin if server else None, enable_input) as setup,
        ):
            try:
                if args.bluetooth:
                    try:
                        bluetooth = BluetoothRemote(
                            Pairing(state / "bluetooth-pairing.sha256"), desktop, address.ip if address else None,
                        )
                        bluetooth.start()
                    except (GLib.Error, RuntimeError) as error:
                        if not server:
                            raise
                        print(f"Bluetooth unavailable: {error}", file=sys.stderr)
                    else:
                        setup.bluetooth = bluetooth
                        print("Bluetooth device GNOME RC is ready to connect.", flush=True)
                if server:
                    pairing.open()
                print(f"Open the pairing page on this computer: {setup.link}", flush=True)
                print("Commands: pair, revoke, keyboard. Press Ctrl+C to stop.", flush=True)
                listeners = (server, setup) if server else (setup,)
                for listener in listeners:
                    Thread(target=listener.serve_forever, daemon=True).start()
                Thread(target=webbrowser.open, args=(setup.link,), daemon=True).start()
                Thread(target=terminal, daemon=True).start()
                GLib.idle_add(enable_input)
                try:
                    loop.run()
                finally:
                    for listener in listeners:
                        listener.shutdown()
            finally:
                if bluetooth:
                    bluetooth.close()
                desktop.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (GLib.Error, OSError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
