import ipaddress
import json
import struct
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from unittest.mock import Mock

from gi.repository import GLib

from bluetooth import BluetoothRemote
from controller import Pairing, PairingServer, Server
from desktop import ControlError, Desktop, KEYS, PLAYER


class ControllerTest(unittest.TestCase):
    def test_bluetooth_commands_require_pairing_and_valid_packets(self):
        with TemporaryDirectory() as directory:
            remote = BluetoothRemote.__new__(BluetoothRemote)
            remote.pairing = Pairing(Path(directory) / "bluetooth-pairing.sha256")
            remote.desktop = Mock()
            remote.pending = None
            remote.last_error = None
            remote.wifi_address = ipaddress.IPv4Address("192.168.1.20").packed
            phone = "/org/bluez/hci0/dev_00_01_02_03_04_05"
            other = "/org/bluez/hci0/dev_00_01_02_03_04_06"
            with self.assertRaisesRegex(ControlError, "Allow this phone"):
                remote.write(phone, b"\x01up")
            self.assertEqual(remote.read(phone, "My phone"), bytes(7))
            pending = remote.pairing_status()["pending"]
            self.assertEqual(pending["name"], "My phone")
            remote.read(other, "Another phone")
            self.assertEqual(remote.pairing_status()["pending"], pending)
            with self.assertRaises(ControlError):
                remote.approve("wrong request")
            remote.approve(pending["id"])
            self.assertEqual(remote.read(phone, "My phone"), b"\x01\x00\x00" + remote.wifi_address)
            with self.assertRaises(ControlError):
                remote.write(other, b"\x01up")
            with self.assertRaises(ControlError):
                remote.write(phone, b"\x02" + struct.pack("<hh", 241, 0))
            with self.assertRaises(ControlError):
                remote.write(phone, b"\x01pointer-move")
            remote.desktop.perform.assert_not_called()
            remote.write(phone, b"\x01right-click")
            remote.desktop.perform.assert_called_once_with("right-click")
            remote.write(phone, b"\x02" + struct.pack("<hh", 15, -24))
            remote.desktop.perform.assert_called_with("pointer-move", 15, -24)
            remote.revoke()
            with self.assertRaises(ControlError):
                remote.write(phone, b"\x01up")

    def test_pairing_and_actions(self):
        with TemporaryDirectory() as directory:
            file = Path(directory) / "pairing.sha256"
            pairing = Pairing(file)
            desktop = Mock()
            code = pairing.open()
            with (
                Server("127.0.0.1", 0, ipaddress.ip_network("127.0.0.0/8"), pairing, desktop) as server,
                PairingServer(pairing, desktop, server.origin, Mock()) as setup,
            ):
                for listener in (setup, server):
                    serving = Thread(target=listener.serve_forever)
                    serving.start()
                    self.addCleanup(serving.join)
                try:
                    def request(path, payload=None, listener=server, **headers):
                        connection = HTTPConnection(*listener.server_address, timeout=2)
                        try:
                            method = "GET"
                            body = None
                            if payload is not None:
                                method = "POST"
                                body = json.dumps(payload)
                                headers.setdefault("Origin", listener.origin)
                                headers["Content-Type"] = "application/json"
                            connection.request(method, path, body, headers)
                            response = connection.getresponse()
                            data = response.read()
                            return response.status, json.loads(data) if data else {}, response.headers
                        finally:
                            connection.close()

                    self.assertEqual(request("/session")[1], {"paired": False})
                    self.assertEqual(request("/session", Host="other.local")[0], 403)
                    self.assertEqual(request("/action", {"action": "up"})[0], 401)
                    self.assertEqual(request("/pair", {"code": code}, Origin="http://other.local")[0], 403)
                    self.assertEqual(request("/pair", {"code": "not a code"})[0], 400)
                    self.assertEqual(len(code), 6)
                    self.assertEqual(request("/pair", {"code": "12345678"})[0], 400)
                    wrong = "000000" if code != "000000" else "999999"
                    for _ in range(5):
                        self.assertEqual(request("/pair", {"code": wrong})[0], 403)
                    self.assertEqual(request("/pair", {"code": code})[0], 429)
                    code = pairing.open()
                    status, data, headers = request("/pair", {"code": code})
                    self.assertEqual((status, data), (200, {"paired": True}))
                    self.assertEqual(request("/pair", {"code": code})[0], 429)
                    cookie = headers["Set-Cookie"].split(";")[0]
                    token = cookie.split("=", 1)[1]
                    self.assertTrue(Pairing(file).valid(token))
                    self.assertFalse(token in file.read_text())
                    self.assertEqual(file.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(request("/action", {"action": "delete"}, Cookie=cookie)[0], 400)
                    self.assertEqual(request("/action", {"action": ["up"]}, Cookie=cookie)[0], 400)
                    desktop.perform.assert_not_called()
                    self.assertEqual(request("/action", {"action": "alt-grave"}, Cookie=cookie)[0], 204)
                    desktop.perform.assert_called_once_with("alt-grave")
                    self.assertEqual(request("/action", {"action": "click"}, Cookie=cookie)[0], 204)
                    self.assertEqual(desktop.perform.call_args.args, ("click",))
                    self.assertEqual(request("/action", {"action": "right-click"}, Cookie=cookie)[0], 204)
                    self.assertEqual(desktop.perform.call_args.args, ("right-click",))
                    self.assertEqual(request("/action", {"action": "pointer-move", "dx": True, "dy": 0}, Cookie=cookie)[0], 400)
                    self.assertEqual(request("/action", {"action": "pointer-move", "dx": 241, "dy": 0}, Cookie=cookie)[0], 400)
                    self.assertEqual(request("/action", {"action": "pointer-move", "dx": 2, "dy": -4}, Cookie=cookie)[0], 204)
                    self.assertEqual(desktop.perform.call_args.args, ("pointer-move", 2, -4))
                    desktop.perform.side_effect = ControlError(423, "Locked")
                    self.assertEqual(request("/action", {"action": "volume-down"}, Cookie=cookie)[0], 423)
                    pairing.revoke()
                    self.assertEqual(request("/action", {"action": "up"}, Cookie=cookie)[0], 401)
                    self.assertFalse(Pairing(file).valid(token))
                    self.assertEqual(request("/pairing", listener=setup)[0], 401)
                    self.assertEqual(request("/pairing")[0], 404)
                    admin = {"Authorization": "Bearer " + setup.admin_key}
                    setup.bluetooth = Mock()
                    setup.bluetooth.pairing_status.return_value = {"paired": False, "pending": None}
                    self.assertEqual(request("/bluetooth/allow", {"id": "test"}, listener=setup)[0], 403)
                    self.assertEqual(request("/bluetooth/allow", {"id": "test"}, listener=setup, **admin)[0], 204)
                    setup.bluetooth.approve.assert_called_once_with("test")
                    self.assertEqual(request("/new", {}, listener=setup, Origin=server.origin, **admin)[0], 403)
                    self.assertEqual(request("/new", {}, listener=setup, **admin)[0], 204)
                    ticket = pairing.ticket
                    status, data, _ = request("/pairing", listener=setup, **admin)
                    self.assertEqual(status, 200)
                    self.assertTrue(data["qr"].startswith("data:image/svg+xml;base64,"))
                    status, data, headers = request("/pair", {"ticket": ticket})
                    self.assertEqual((status, data), (200, {"paired": True}))
                    self.assertEqual(request("/pair", {"ticket": ticket})[0], 429)
                    self.assertIsNone(request("/pairing", listener=setup, **admin)[1]["qr"])
                    cookie = headers["Set-Cookie"].split(";")[0]
                    self.assertEqual(request("/session", Cookie=cookie)[1], {"paired": True})
                    self.assertEqual(request("/new", {}, listener=setup, **admin)[0], 204)
                    self.assertEqual(request("/session", Cookie=cookie)[1], {"paired": True})
                    self.assertEqual(request("/revoke", {}, listener=setup, **admin)[0], 204)
                    self.assertEqual(request("/session", Cookie=cookie)[1], {"paired": False})
                finally:
                    setup.shutdown()
                    server.shutdown()

    def test_desktop_lock_and_shortcut(self):
        desktop = Desktop.__new__(Desktop)
        desktop.call = Mock(return_value=(True,))
        desktop.tap_input = Mock()
        with self.assertRaisesRegex(ControlError, "Unlock the computer"):
            desktop.perform("alt-tab")
        desktop.tap_input.assert_not_called()
        desktop.call.return_value = (False,)
        desktop.perform("alt-tab")
        desktop.tap_input.assert_called_once_with("NotifyKeyboardKeycode", KEYS["alt-tab"])
        desktop.perform("right-click")
        desktop.tap_input.assert_called_with("NotifyPointerButton", (273,))
        desktop.move_pointer = Mock()
        desktop.perform("pointer-move", 12, -15)
        desktop.move_pointer.assert_called_once_with(12, -15)
        desktop.call.return_value = (True,)
        with self.assertRaises(ControlError):
            desktop.perform("pointer-move", 12, -15)
        desktop.move_pointer.assert_called_once()

        desktop = Desktop.__new__(Desktop)
        desktop.session = "/portal/session"
        desktop.input_lock = Lock()
        desktop.call = Mock()
        desktop.tap_input("NotifyKeyboardKeycode", KEYS["alt-tab"])
        self.assertEqual(
            [call.args[-1][-2:] for call in desktop.call.call_args_list],
            [(56, 1), (15, 1), (15, 0), (56, 0)],
        )
        desktop.call.reset_mock()
        desktop.tap_input("NotifyPointerButton", (272,))
        self.assertEqual(
            [call.args[-1][-2:] for call in desktop.call.call_args_list],
            [(272, 1), (272, 0)],
        )

    def test_media_remembers_paused_player_and_reports_closed_player(self):
        desktop = Desktop.__new__(Desktop)
        player_a = "org.mpris.MediaPlayer2.a"
        player_b = "org.mpris.MediaPlayer2.b"
        desktop.players = {player_a: ":1.6", player_b: ":1.7"}
        desktop.last_player = ":1.6"
        desktop.media_lock = Lock()
        desktop.call = Mock()

        def status(bus_name, value):
            change = GLib.Variant("(sa{sv}as)", (PLAYER, {"PlaybackStatus": GLib.Variant("s", value)}, []))
            desktop.player_status_changed(None, bus_name, None, None, None, change)

        status(":1.7", "Playing")
        status(":1.7", "Paused")
        desktop.media_action("play-pause")
        self.assertEqual(desktop.call.call_args.args[0], ":1.7")
        self.assertEqual(desktop.call.call_args.args[-1], "PlayPause")

        closed = GLib.Variant("(sss)", (player_b, ":1.7", ""))
        desktop.player_owner_changed(None, None, None, None, None, closed)
        with self.assertRaisesRegex(ControlError, "last media player is closed"):
            desktop.media_action("next")
        desktop.call.assert_called_once()


if __name__ == "__main__":
    unittest.main()
