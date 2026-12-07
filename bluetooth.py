import secrets
import struct
import subprocess
import sys
from time import monotonic

from gi.repository import Gio, GLib

from desktop import ACTIONS, MAX_POINTER_DELTA, ControlError


BLUEZ = "org.bluez"
OBJECT_MANAGER = "org.freedesktop.DBus.ObjectManager"
GATT_MANAGER = BLUEZ + ".GattManager1"
ADVERTISING_MANAGER = BLUEZ + ".LEAdvertisingManager1"
GATT_SERVICE = BLUEZ + ".GattService1"
GATT_CHARACTERISTIC = BLUEZ + ".GattCharacteristic1"
ADVERTISEMENT = BLUEZ + ".LEAdvertisement1"
SERVICE_UUID = "62de7e02-2125-4a45-b4f1-abfb40d6d601"
COMMAND_UUID = "62de7e02-2125-4a45-b4f1-abfb40d6d602"
ROOT = "/org/gnome/PhoneRemote"
SERVICE = ROOT + "/service"
COMMAND = SERVICE + "/command"
ADVERT = ROOT + "/advertisement"

INTROSPECTION = """
<node>
  <interface name="org.freedesktop.DBus.ObjectManager">
    <method name="GetManagedObjects"><arg type="a{oa{sa{sv}}}" direction="out"/></method>
  </interface>
  <interface name="org.bluez.GattService1">
    <property name="UUID" type="s" access="read"/>
    <property name="Primary" type="b" access="read"/>
  </interface>
  <interface name="org.bluez.GattCharacteristic1">
    <property name="UUID" type="s" access="read"/>
    <property name="Service" type="o" access="read"/>
    <property name="Flags" type="as" access="read"/>
    <method name="ReadValue">
      <arg type="a{sv}" direction="in"/><arg type="ay" direction="out"/>
    </method>
    <method name="WriteValue">
      <arg type="ay" direction="in"/><arg type="a{sv}" direction="in"/>
    </method>
  </interface>
  <interface name="org.bluez.LEAdvertisement1">
    <property name="Type" type="s" access="read"/>
    <property name="ServiceUUIDs" type="as" access="read"/>
    <property name="LocalName" type="s" access="read"/>
    <method name="Release"/>
  </interface>
</node>
"""


class BluetoothRemote:
    def __init__(self, pairing, desktop, wifi_ip=None):
        self.pairing = pairing
        self.desktop = desktop
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.objects = []
        self.active = []
        self.last_error = None
        self.pending = None
        self.wifi_address = wifi_ip.packed if wifi_ip else bytes(4)
        self.properties = {
            SERVICE: {GATT_SERVICE: {
                "UUID": GLib.Variant("s", SERVICE_UUID), "Primary": GLib.Variant("b", True),
            }},
            COMMAND: {GATT_CHARACTERISTIC: {
                "UUID": GLib.Variant("s", COMMAND_UUID), "Service": GLib.Variant("o", SERVICE),
                "Flags": GLib.Variant("as", ["encrypt-authenticated-read", "encrypt-authenticated-write"]),
            }},
            ADVERT: {ADVERTISEMENT: {
                "Type": GLib.Variant("s", "peripheral"), "ServiceUUIDs": GLib.Variant("as", [SERVICE_UUID]),
                "LocalName": GLib.Variant("s", "GNOME RC"),
            }},
        }

    def start(self):
        self.owner, = self.bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
            GLib.Variant("(s)", (BLUEZ,)), None, Gio.DBusCallFlags.NONE, 2000, None,
        ).unpack()
        objects, = self.bus.call_sync(
            self.owner, "/", OBJECT_MANAGER, "GetManagedObjects",
            None, None, Gio.DBusCallFlags.NONE, 2000, None,
        ).unpack()
        self.adapter = next((
            path for path, interfaces in objects.items()
            if GATT_MANAGER in interfaces and ADVERTISING_MANAGER in interfaces
            and interfaces.get(BLUEZ + ".Adapter1", {}).get("Powered")
        ), None)
        if not self.adapter:
            raise RuntimeError("Turn on a Bluetooth adapter with LE advertising in GNOME Settings.")
        info = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION)
        for path, interface in (
            (ROOT, OBJECT_MANAGER), (SERVICE, GATT_SERVICE),
            (COMMAND, GATT_CHARACTERISTIC), (ADVERT, ADVERTISEMENT),
        ):
            self.objects.append(self.bus.register_object(
                path, info.lookup_interface(interface), self.handle_method, self.get_property, None,
            ))
        self.register(GATT_MANAGER, "Application", ROOT)
        self.register(ADVERTISING_MANAGER, "Advertisement", ADVERT)

    def register(self, manager, kind, path):
        loop = GLib.MainLoop()
        errors = []

        def finished(bus, result, *_):
            try:
                bus.call_finish(result)
            except GLib.Error as error:
                errors.append(error)
            finally:
                loop.quit()

        self.bus.call(
            self.owner, self.adapter, manager, "Register" + kind,
            GLib.Variant("(oa{sv})", (path, {})), None, Gio.DBusCallFlags.NONE, 5000, None, finished,
        )
        loop.run()
        if errors:
            raise errors[0]
        self.active.append((manager, kind, path))

    def close(self):
        for manager, kind, path in reversed(self.active):
            try:
                self.bus.call_sync(
                    self.owner, self.adapter, manager, "Unregister" + kind,
                    GLib.Variant("(o)", (path,)), None, Gio.DBusCallFlags.NONE, 1500, None,
                )
            except GLib.Error:
                pass
        for registration in self.objects:
            self.bus.unregister_object(registration)

    def get_property(self, _bus, _sender, path, interface, name):
        return self.properties[path][interface][name]

    def bonded_device(self, options):
        path = options.get("device", "")
        if not path.startswith(self.adapter + "/dev_") or options.get("link", "LE") != "LE":
            raise ControlError(403, "Bluetooth device required.")
        device, = self.bus.call_sync(
            self.owner, path, "org.freedesktop.DBus.Properties", "GetAll",
            GLib.Variant("(s)", (BLUEZ + ".Device1",)),
            None, Gio.DBusCallFlags.NONE, 1000, None,
        ).unpack()
        if not device.get("Bonded"):
            raise ControlError(403, "Approve Bluetooth pairing on both devices.")
        return path, device.get("Alias") or "Phone"

    def pairing_status(self):
        with self.pairing.lock:
            request = self.pending
            pending = {"id": request[0], "name": request[2]} if request and request[3] > monotonic() else None
            return {"paired": bool(self.pairing.digest), "pending": pending}

    def approve(self, request_id):
        with self.pairing.lock:
            request = self.pending
            if not request or request[0] != request_id or request[3] <= monotonic():
                raise ControlError(409, "This request expired. Reconnect the phone and try again.")
            self.pairing.remember(request[1])
            self.pending = None

    def revoke(self):
        with self.pairing.lock:
            self.pairing.revoke()
            self.pending = None

    def read(self, device, name):
        with self.pairing.lock:
            paired = self.pairing.valid(device)
            now = monotonic()
            if not paired and (not self.pending or self.pending[3] <= now):
                self.pending = (secrets.token_urlsafe(12), device, name, now + 90)
        status = self.last_error[1] if self.last_error and self.last_error[0] == device else 0
        return struct.pack("<BH", paired, status) + (self.wifi_address if paired else bytes(4))

    def write(self, device, packet):
        with self.pairing.lock:
            if not self.pairing.valid(device):
                raise ControlError(401, "Allow this phone on the computer.")
            if packet[:1] == b"\x02" and len(packet) == 5:
                movement = struct.unpack("<hh", packet[1:])
                if all(-MAX_POINTER_DELTA <= value <= MAX_POINTER_DELTA for value in movement):
                    self.desktop.perform("pointer-move", *movement)
                    return
            if packet[:1] == b"\x01" and len(packet) <= 20:
                action = packet[1:].decode("ascii", errors="replace")
                if action in ACTIONS and action != "pointer-move":
                    self.desktop.perform(action)
                    return
        raise ControlError(400, "Invalid Bluetooth command.")

    def handle_method(self, _bus, sender, _path, _interface, method, parameters, invocation):
        if sender != self.owner:
            invocation.return_dbus_error("org.bluez.Error.NotAuthorized", "BlueZ access required.")
            return
        if method == "GetManagedObjects":
            managed = {path: self.properties[path] for path in (SERVICE, COMMAND)}
            invocation.return_value(GLib.Variant("(a{oa{sa{sv}}})", (managed,)))
            return
        if method == "Release":
            invocation.return_value(None)
            return
        *payload, options = parameters.unpack()
        if options.get("offset") or options.get("prepare-authorize"):
            invocation.return_dbus_error("org.bluez.Error.InvalidOffset", "Send commands in one write.")
            return
        device = None
        try:
            device, name = self.bonded_device(options)
            if method == "ReadValue":
                invocation.return_value(GLib.Variant("(ay)", (self.read(device, name),)))
            else:
                self.last_error = None
                self.write(device, bytes(payload[0]))
                invocation.return_value(None)
        except ControlError as error:
            if device:
                self.last_error = (device, error.status)
            invocation.return_dbus_error("org.bluez.Error.Failed", "0x80")
        except (GLib.Error, OSError, subprocess.SubprocessError) as error:
            print(f"Bluetooth command failed: {error}", file=sys.stderr)
            if device:
                self.last_error = (device, 503)
            invocation.return_dbus_error("org.bluez.Error.Failed", "0x80")
