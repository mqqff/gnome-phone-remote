import secrets
import subprocess
from threading import Lock

from gi.repository import Gio, GLib


DBUS = "org.freedesktop.DBus"
PROPERTIES = DBUS + ".Properties"
PORTAL = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
REMOTE_DESKTOP = "org.freedesktop.portal.RemoteDesktop"
REQUEST = "org.freedesktop.portal.Request"
SESSION = "org.freedesktop.portal.Session"
SCREENSAVER = "org.gnome.ScreenSaver"
DISPLAY = "org.gnome.Mutter.DisplayConfig"
PLAYER_PREFIX = "org.mpris.MediaPlayer2."
PLAYER = PLAYER_PREFIX + "Player"
PLAYER_PATH = "/org/mpris/MediaPlayer2"

KEYS = {
    "up": (103,), "down": (108,), "left": (105,), "right": (106,),
    "space": (57,), "enter": (28,), "alt-tab": (56, 15), "alt-grave": (56, 41),
}
VOLUME = {
    "volume-up": ("set-volume", "@DEFAULT_AUDIO_SINK@", "5%+", "--limit", "1.0"),
    "volume-down": ("set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"),
    "mute": ("set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"),
}
MEDIA = {"play-pause": "PlayPause", "next": "Next", "previous": "Previous"}
BRIGHTNESS = {"brightness-down": -1, "brightness-up": 1}
POINTER_BUTTONS = {"click": 272, "right-click": 273}
ACTIONS = KEYS.keys() | VOLUME.keys() | MEDIA.keys() | BRIGHTNESS.keys() | POINTER_BUTTONS.keys() | {"pointer-move"}
MAX_POINTER_DELTA = 240
INPUT_DEVICES = 1 | 2
INPUT_REQUIRED = "Grant keyboard and mouse access from the computer's pairing page."


class ControlError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Desktop:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.session = None
        self.input_lock = Lock()
        self.players = {}
        self.last_player = None
        self.media_lock = Lock()
        self.bus.signal_subscribe(
            DBUS, DBUS, "NameOwnerChanged", "/org/freedesktop/DBus",
            PLAYER_PREFIX.rstrip("."), Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE,
            self.player_owner_changed,
        )
        self.bus.signal_subscribe(
            None, PROPERTIES, "PropertiesChanged", PLAYER_PATH, PLAYER,
            Gio.DBusSignalFlags.NONE, self.player_status_changed,
        )
        self.bus.signal_subscribe(
            PORTAL, SESSION, "Closed", None, None, Gio.DBusSignalFlags.NONE,
            self.input_closed,
        )
        self.discover_players()

    def call(self, name, path, interface, method, signature="()", args=()):
        return self.bus.call_sync(
            name, path, interface, method, GLib.Variant(signature, args),
            None, Gio.DBusCallFlags.NO_AUTO_START if name.startswith(":") else Gio.DBusCallFlags.NONE,
            1600, None,
        ).unpack()

    def discover_players(self):
        names, = self.call(DBUS, "/org/freedesktop/DBus", DBUS, "ListNames")
        playing, paused = [], []
        for name in names:
            if not name.startswith(PLAYER_PREFIX):
                continue
            try:
                owner, = self.call(DBUS, "/org/freedesktop/DBus", DBUS, "GetNameOwner", "(s)", (name,))
                self.players[name] = owner
                status, = self.call(owner, PLAYER_PATH, PROPERTIES, "Get", "(ss)", (PLAYER, "PlaybackStatus"))
            except GLib.Error:
                continue
            if status == "Playing":
                playing.append(owner)
            elif status == "Paused":
                paused.append(owner)
        candidates = playing or paused
        # shortcut: playback history begins at launch, persist observed players if restart history is needed.
        if len(set(candidates)) == 1:
            self.last_player = candidates[0]

    def player_owner_changed(self, _bus, _sender, _path, _interface, _signal, parameters):
        name, _, owner = parameters.unpack()
        if not name.startswith(PLAYER_PREFIX):
            return
        with self.media_lock:
            self.players.pop(name, None)
            if owner:
                self.players[name] = owner
        if owner:
            try:
                status, = self.call(owner, PLAYER_PATH, PROPERTIES, "Get", "(ss)", (PLAYER, "PlaybackStatus"))
            except GLib.Error:
                return
            if status == "Playing":
                with self.media_lock:
                    self.last_player = owner

    def player_status_changed(self, _bus, sender, _path, _interface, _signal, parameters):
        _, changes, _ = parameters.unpack()
        with self.media_lock:
            if sender in self.players.values() and changes.get("PlaybackStatus") == "Playing":
                self.last_player = sender

    def portal_request(self, method, signature, *args, **options):
        token = "request_" + secrets.token_hex(12)
        sender = self.bus.get_unique_name().lstrip(":").replace(".", "_")
        path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        options["handle_token"] = GLib.Variant("s", token)
        loop = GLib.MainLoop()
        response = []

        def received(_bus, _sender, _path, _interface, _signal, parameters):
            response.append(parameters.unpack())
            loop.quit()

        def expired():
            loop.quit()
            return GLib.SOURCE_CONTINUE

        subscription = self.bus.signal_subscribe(
            PORTAL, REQUEST, "Response", path, None, Gio.DBusSignalFlags.NONE, received,
        )
        timeout = GLib.timeout_add_seconds(90, expired)
        try:
            actual_path, = self.call(PORTAL, PORTAL_PATH, REMOTE_DESKTOP, method, signature, (*args, options))
            if actual_path != path:
                raise RuntimeError("The input portal returned an unexpected request path.")
            loop.run()
            if not response:
                self.call(PORTAL, path, REQUEST, "Close")
                raise RuntimeError("Input permission timed out.")
            status, result = response[0]
            if status != 0:
                raise RuntimeError("Input permission was not granted.")
            return result
        finally:
            GLib.source_remove(timeout)
            self.bus.signal_unsubscribe(subscription)

    def connect_input(self):
        if not self.input_lock.acquire(blocking=False):
            raise RuntimeError("Input access is already being processed.")
        try:
            if self.session:
                return
            created = self.portal_request(
                "CreateSession", "(a{sv})",
                session_handle_token=GLib.Variant("s", "input_" + secrets.token_hex(12)),
            )["session_handle"]
            try:
                self.portal_request("SelectDevices", "(oa{sv})", created, types=GLib.Variant("u", INPUT_DEVICES))
                result = self.portal_request("Start", "(osa{sv})", created, "")
                if (result.get("devices", 0) & INPUT_DEVICES) != INPUT_DEVICES:
                    raise RuntimeError("The portal did not grant keyboard and mouse access.")
            except (RuntimeError, GLib.Error):
                self.close_portal(created)
                raise
            self.session = created
        finally:
            self.input_lock.release()

    def input_closed(self, _bus, _sender, path, _interface, _signal, _parameters):
        if self.session == path:
            self.session = None

    def close_portal(self, session):
        try:
            self.call(PORTAL, session, SESSION, "Close")
        except GLib.Error:
            pass

    def close(self):
        with self.input_lock:
            session = self.session
            self.session = None
            if session:
                self.close_portal(session)

    def tap_input(self, method, codes):
        if not self.input_lock.acquire(blocking=False):
            raise ControlError(503, INPUT_REQUIRED)
        try:
            session = self.session
            if not session:
                raise ControlError(503, INPUT_REQUIRED)
            pressed = []
            try:
                for key in codes:
                    pressed.append(key)
                    self.call(PORTAL, PORTAL_PATH, REMOTE_DESKTOP, method,
                              "(oa{sv}iu)", (session, {}, key, 1))
            finally:
                failed = False
                for key in reversed(pressed):
                    try:
                        self.call(PORTAL, PORTAL_PATH, REMOTE_DESKTOP, method,
                                  "(oa{sv}iu)", (session, {}, key, 0))
                    except GLib.Error:
                        failed = True
                if failed:
                    self.close_portal(session)
                    self.session = None
                    raise ControlError(503, INPUT_REQUIRED)
        finally:
            self.input_lock.release()

    def move_pointer(self, dx, dy):
        session = self.session
        if not session:
            raise ControlError(503, INPUT_REQUIRED)
        self.call(PORTAL, PORTAL_PATH, REMOTE_DESKTOP, "NotifyPointerMotion",
                  "(oa{sv}dd)", (session, {}, float(dx), float(dy)))

    def change_brightness(self, direction):
        path = "/org/gnome/Mutter/DisplayConfig"
        (serial, outputs), = self.call(DISPLAY, path, PROPERTIES, "Get", "(ss)", (DISPLAY, "Backlight"))
        for output in outputs:
            if not output["active"] or not output["connector"].startswith(("eDP-", "LVDS-", "DSI-")):
                continue
            low, high = output["min"], output["max"]
            step = max(1, round((high - low) * 0.05))
            value = min(high, max(low, output["value"] + direction * step))
            if value != output["value"]:
                self.call(DISPLAY, path, DISPLAY, "SetBacklight", "(usi)", (serial, output["connector"], value))
            return
        raise ControlError(409, "The built-in display is inactive.")

    def media_action(self, action):
        with self.media_lock:
            target = self.last_player
            if target is None:
                raise ControlError(409, "Play something on the computer first.")
            if target not in self.players.values():
                raise ControlError(409, "The last media player is closed.")
        try:
            self.call(target, PLAYER_PATH, PLAYER, MEDIA[action])
        except GLib.Error as error:
            if Gio.DBusError.get_remote_error(error) in {
                DBUS + ".Error.NameHasNoOwner", DBUS + ".Error.ServiceUnknown",
            }:
                raise ControlError(409, "The last media player is closed.") from error
            raise

    def perform(self, action, *movement):
        try:
            locked, = self.call(SCREENSAVER, "/org/gnome/ScreenSaver", SCREENSAVER, "GetActive")
        except GLib.Error as error:
            raise ControlError(503, "Could not check whether the screen is locked.") from error
        if locked:
            raise ControlError(423, "Unlock the computer to use the remote.")
        if action in KEYS:
            self.tap_input("NotifyKeyboardKeycode", KEYS[action])
        elif action in POINTER_BUTTONS:
            self.tap_input("NotifyPointerButton", (POINTER_BUTTONS[action],))
        elif action == "pointer-move":
            self.move_pointer(*movement)
        elif action in VOLUME:
            subprocess.run(["wpctl", *VOLUME[action]], check=True, stdout=subprocess.DEVNULL, timeout=2)
        elif action in MEDIA:
            self.media_action(action)
        else:
            self.change_brightness(BRIGHTNESS[action])
