"use strict";

const controls = document.querySelector("#controls");
const trackpad = document.querySelector("#trackpad");
const form = document.querySelector("#pairing");
const code = document.querySelector("#code");
const connection = document.querySelector("#connection");
const message = document.querySelector("#message");
const wifiPanel = document.querySelector("#wifi-panel");
const wifiMode = document.querySelector("#wifi-mode");
const bluetoothMode = document.querySelector("#bluetooth-mode");
const openWifi = document.querySelector("#open-wifi");
const bluetoothPanel = document.querySelector("#bluetooth-panel");
const bluetoothHelp = document.querySelector("#bluetooth-help");
const connectBluetooth = document.querySelector("#connect-bluetooth");
const publicPanel = new URL("https://mqqff.github.io/gnome-phone-remote/web/");
const mode = new URLSearchParams(location.search).get("mode");
const hosted = location.origin === publicPanel.origin || mode === "wifi";
let approvalTimer;
const bluetooth = mode === "bluetooth"
  ? new BluetoothTransport(() => {
    clearTimeout(approvalTimer);
    stopInteractions();
    showPairing(false);
    message.textContent = "Reconnect to the computer over Bluetooth.";
  })
  : null;
let busy = false;
let hold = null;
let suppressClick = null;
let gesture = null;
let dx = 0;
let dy = 0;
let moveFrame = null;
let motionRequest = null;

function modeUrl(mode) {
  const url = new URL(publicPanel);
  url.searchParams.set("mode", mode);
  return url;
}

function rememberWifi(address) {
  try {
    const url = new URL(address);
    if (url.protocol !== "http:" || url.port !== "8765" || url.username || url.password
        || !/^(?:10\.|127\.|169\.254\.|172\.(?:1[6-9]|2[0-9]|3[01])\.|192\.168\.)[\d.]+$/.test(url.hostname)) return;
    localStorage.setItem("remote-wifi", url.origin);
    openWifi.href = url.origin;
    openWifi.hidden = false;
    if (bluetooth) wifiMode.href = url.origin;
  } catch {
    return;
  }
}

function showStatus(text, state = "idle") {
  connection.textContent = text;
  connection.dataset.state = state;
}

function showPairing(paired) {
  bluetoothPanel.hidden = !bluetooth || paired;
  connectBluetooth.hidden = Boolean(bluetooth?.connected);
  form.hidden = paired || hosted || Boolean(bluetooth);
  controls.hidden = !paired;
  showStatus(paired ? "Connected" : bluetooth ? "Bluetooth disconnected" : "Pairing required",
    paired ? "ready" : "idle");
}

function showBluetooth(state) {
  clearTimeout(approvalTimer);
  showPairing(state.paired);
  if (state.wifi) rememberWifi(state.wifi);
  if (state.paired || !bluetooth.connected) return;
  if (!state.approval) {
    message.textContent = "Update the controller on the computer to use approval without a code.";
    return;
  }
  showStatus("Waiting for approval");
  bluetoothHelp.textContent = "Select Allow phone on the computer's pairing page.";
  approvalTimer = setTimeout(refresh, 1200);
}

async function request(path, payload) {
  if (bluetooth) return bluetooth.request(path, payload);
  const options = { signal: AbortSignal.timeout(4000) };
  if (payload) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(payload);
  }
  const response = await fetch(path, options);
  const result = response.status === 204 ? {} : await response.json();
  return { ok: response.ok, status: response.status, ...result };
}

async function refresh() {
  try {
    const session = await request("/session");
    message.textContent = session.error || "";
    if (bluetooth) showBluetooth(session);
    else showPairing(session.paired === true);
  } catch {
    if (form.hidden && controls.hidden) showPairing(false);
    showStatus("Computer unreachable", "error");
    message.textContent = "Check Wi-Fi and make sure the controller is running on the computer.";
  }
}

async function pair(payload) {
  const submit = form.querySelector("button");
  if (submit.disabled) return;
  submit.disabled = true;
  showStatus("Connecting…");
  message.textContent = "";
  try {
    const result = await request("/pair", payload);
    const session = result.ok ? result : await request("/session");
    showPairing(session.paired === true);
    message.textContent = result.error || "";
    if (result.paired) {
      form.reset();
      if (!payload.ticket) controls.querySelector("button").focus();
    } else if (!payload.ticket && !session.paired) {
      code.focus();
      code.select();
    }
  } catch {
    showPairing(false);
    showStatus("Computer unreachable", "error");
    message.textContent = "Check Wi-Fi and make sure the controller is running on the computer.";
  } finally {
    submit.disabled = false;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  pair({ code: code.value });
});

async function send(payload) {
  if (busy || controls.hidden) return false;
  busy = true;
  try {
    const result = await request("/action", payload);
    if (result.status === 401) {
      showPairing(false);
      if (bluetooth && bluetooth.connected) refresh();
    }
    else if (result.status === 423) showStatus("Screen locked", "error");
    else showStatus("Connected", "ready");
    message.textContent = result.error || "";
    return result.ok;
  } catch {
    showStatus("Computer unreachable", "error");
    message.textContent = "Check Wi-Fi and make sure the controller is running on the computer.";
    return false;
  } finally {
    busy = false;
  }
}

function stopTrackpad() {
  gesture = null;
  trackpad.classList.remove("tracking");
  dx = dy = 0;
  if (moveFrame !== null) cancelAnimationFrame(moveFrame);
  moveFrame = null;
}

function scheduleMotion() {
  if (moveFrame === null && !motionRequest && (dx || dy)) {
    moveFrame = requestAnimationFrame(flushMotion);
  }
}

async function flushMotion() {
  if (moveFrame !== null) cancelAnimationFrame(moveFrame);
  moveFrame = null;
  if (busy) {
    scheduleMotion();
    return;
  }
  if (!dx && !dy) return;
  motionRequest = send({ action: "pointer-move", dx, dy });
  dx = dy = 0;
  const moved = await motionRequest;
  motionRequest = null;
  if (moved) scheduleMotion();
  else stopTrackpad();
}

trackpad.addEventListener("pointerdown", (event) => {
  if (event.button !== 0 || !event.isPrimary) return;
  gesture = { id: event.pointerId, x: event.clientX, y: event.clientY };
  trackpad.setPointerCapture(event.pointerId);
  trackpad.classList.add("tracking");
});

trackpad.addEventListener("pointermove", (event) => {
  if (event.pointerId !== gesture?.id) return;
  dx = Math.max(-240, Math.min(240, dx + (event.clientX - gesture.x) * 1.5));
  dy = Math.max(-240, Math.min(240, dy + (event.clientY - gesture.y) * 1.5));
  gesture.x = event.clientX;
  gesture.y = event.clientY;
  scheduleMotion();
});

trackpad.addEventListener("pointerup", (event) => {
  if (event.pointerId !== gesture?.id) return;
  gesture = null;
  trackpad.classList.remove("tracking");
});

for (const type of ["pointercancel", "lostpointercapture"]) {
  trackpad.addEventListener(type, (event) => {
    if (event.pointerId === gesture?.id) stopTrackpad();
  });
}

trackpad.addEventListener("keydown", (event) => {
  const steps = { ArrowUp: [0, -18], ArrowDown: [0, 18], ArrowLeft: [-18, 0], ArrowRight: [18, 0] };
  if (!Object.hasOwn(steps, event.key)) return;
  event.preventDefault();
  const [dx, dy] = steps[event.key];
  send({ action: "pointer-move", dx, dy });
});

function stopHold() {
  if (!hold) return;
  clearTimeout(hold.timer);
  hold = null;
}

async function repeat(press) {
  if (hold !== press) return;
  if (!busy) {
    suppressClick = press.button;
    if (!await send({ action: press.button.dataset.action })) {
      if (hold === press) stopHold();
      return;
    }
  }
  if (hold === press) press.timer = setTimeout(() => repeat(press), 120);
}

controls.addEventListener("pointerdown", (event) => {
  const button = event.target.closest("button");
  if (!button || event.button !== 0 || !event.isPrimary) return;
  stopHold();
  suppressClick = null;
  if (!button.hasAttribute("data-repeat")) return;
  const press = { button, pointerId: event.pointerId };
  hold = press;
  button.setPointerCapture(event.pointerId);
  press.timer = setTimeout(() => repeat(press), 350);
});

controls.addEventListener("pointermove", (event) => {
  if (event.pointerId !== hold?.pointerId) return;
  const { left, right, top, bottom } = hold.button.getBoundingClientRect();
  if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) {
    suppressClick = hold.button;
    stopHold();
  }
});

for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
  controls.addEventListener(type, (event) => {
    if (event.pointerId === hold?.pointerId) stopHold();
  });
}

controls.addEventListener("contextmenu", (event) => {
  if (event.target.closest("button, .trackpad")) event.preventDefault();
});

controls.addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (event.detail > 0 && suppressClick === button) {
    suppressClick = null;
    return;
  }
  const action = button.dataset.action;
  if (action === "click" || action === "right-click") {
    if (motionRequest) await motionRequest;
    if (moveFrame !== null) await flushMotion();
  }
  send({ action });
});

function stopInteractions() {
  stopHold();
  stopTrackpad();
}

window.addEventListener("blur", stopInteractions);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) stopInteractions();
  else if (!busy && form.hidden) refresh();
});
const ticket = new URLSearchParams(location.hash.slice(1)).get("pair");
wifiMode.href = hosted || bluetooth ? modeUrl("wifi") : "/";
const bluetoothLink = modeUrl("bluetooth");
if (!hosted && !bluetooth) bluetoothLink.hash = new URLSearchParams({ wifi: location.origin }).toString();
bluetoothMode.href = bluetoothLink;
(bluetooth ? bluetoothMode : wifiMode).setAttribute("aria-current", "page");
if (hosted || bluetooth) {
  rememberWifi(localStorage.getItem("remote-wifi"));
  const wifi = new URLSearchParams(location.hash.slice(1)).get("wifi");
  if (wifi) {
    rememberWifi(wifi);
    history.replaceState(null, "", location.pathname + location.search);
  }
}
if (bluetooth) {
  showPairing(false);
  if (!navigator.bluetooth) {
    connectBluetooth.disabled = true;
    message.textContent = "Open this page over HTTPS in Chrome on Android to use Bluetooth.";
  }
  async function connect(device) {
    connectBluetooth.disabled = true;
    showStatus("Connecting…");
    message.textContent = "";
    bluetoothHelp.textContent = "Select GNOME RC when Chrome opens the device picker.";
    try {
      showBluetooth(await bluetooth.connect(device));
    } catch (error) {
      showPairing(false);
      if (error.name !== "NotFoundError") {
        message.textContent = "Check that the Bluetooth controller is running and approve pairing on both devices.";
      }
    } finally {
      connectBluetooth.disabled = false;
    }
  }
  connectBluetooth.addEventListener("click", () => connect());
  navigator.bluetooth?.getDevices?.().then((devices) => {
    const remembered = devices.find((device) => device.id === localStorage.getItem("remote-bluetooth-device"));
    if (remembered && !connectBluetooth.disabled) connect(remembered);
  }).catch(() => {});
} else if (hosted) {
  wifiPanel.hidden = false;
  showStatus("Wi-Fi");
} else if (ticket) {
  history.replaceState(null, "", location.pathname + location.search);
  pair({ ticket });
} else {
  refresh();
}
