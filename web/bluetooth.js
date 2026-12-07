"use strict";

const SERVICE_UUID = "62de7e02-2125-4a45-b4f1-abfb40d6d601";
const COMMAND_UUID = "62de7e02-2125-4a45-b4f1-abfb40d6d602";

class BluetoothTransport {
  constructor(onDisconnect) {
    this.onDisconnect = onDisconnect;
    this.device = null;
    this.command = null;
  }

  get connected() {
    return Boolean(this.command && this.device?.gatt.connected);
  }

  async connect(device) {
    device ||= await navigator.bluetooth.requestDevice({ filters: [{ services: [SERVICE_UUID] }] });
    this.device = device;
    device.addEventListener("gattserverdisconnected", () => {
      if (this.device !== device) return;
      this.command = null;
      this.onDisconnect();
    }, { once: true });
    try {
      const connection = await device.gatt.connect();
      const service = await connection.getPrimaryService(SERVICE_UUID);
      this.command = await service.getCharacteristic(COMMAND_UUID);
      const state = await this.state();
      if (device.id) localStorage.setItem("remote-bluetooth-device", device.id);
      return state;
    } catch (error) {
      device.gatt.disconnect();
      this.command = null;
      throw error;
    }
  }

  async state() {
    if (!this.connected) return { paired: false, status: 401 };
    const value = await this.command.readValue();
    const approval = value.byteLength >= 7;
    const ip = approval ? [3, 4, 5, 6].map((offset) => value.getUint8(offset)).join(".") : "";
    return {
      paired: value.getUint8(0) === 1, status: value.getUint16(1, true), approval,
      wifi: ip && ip !== "0.0.0.0" ? "http://" + ip + ":8765" : "",
    };
  }

  async request(path, payload) {
    if (path === "/session") return { ok: true, ...(await this.state()) };
    let bytes;
    if (payload.action === "pointer-move") {
      bytes = new Uint8Array(5);
      bytes[0] = 2;
      const movement = new DataView(bytes.buffer);
      movement.setInt16(1, Math.round(payload.dx), true);
      movement.setInt16(3, Math.round(payload.dy), true);
    } else {
      bytes = new Uint8Array([1, ...new TextEncoder().encode(payload.action)]);
    }
    try {
      await this.command.writeValueWithResponse(bytes);
      return { ok: true, status: 204, paired: true };
    } catch {
      const { status } = await this.state().catch(() => ({ status: 503 }));
      const errors = {
        401: "Allow this phone on the computer.",
        409: "The selected player or display is unavailable.",
        423: "Unlock the computer to use the remote.",
      };
      return { ok: false, status, error: errors[status] || "The computer could not run this Bluetooth command." };
    }
  }
}
