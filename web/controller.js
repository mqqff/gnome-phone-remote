"use strict";

const controls = document.querySelector("#controls");
const trackpad = document.querySelector("#trackpad");
const form = document.querySelector("#pairing");
const code = document.querySelector("#code");
const connection = document.querySelector("#connection");
const message = document.querySelector("#message");
const bluetoothPanel = document.querySelector("#bluetooth-panel");
const bluetooth = new URLSearchParams(location.search).get("mode") === "bluetooth"
  ? new BluetoothTransport(() => {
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

function showStatus(text, state = "idle") {
  connection.textContent = text;
  connection.dataset.state = state;
}

function showPairing(paired) {
  const needsBluetooth = bluetooth && !bluetooth.connected;
  bluetoothPanel.hidden = !needsBluetooth;
  form.hidden = paired || Boolean(needsBluetooth);
  controls.hidden = !paired;
  showStatus(paired ? "Connected" : needsBluetooth ? "Bluetooth disconnected" : "Pairing required",
    paired ? "ready" : "idle");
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
    showPairing(session.paired === true);
    message.textContent = session.error || "";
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
    if (result.status === 401) showPairing(false);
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
if (bluetooth) {
  const button = document.querySelector("#connect-bluetooth");
  document.querySelector("#code-help").textContent = "Enter the pairing code shown on the computer.";
  showPairing(false);
  if (!navigator.bluetooth) {
    button.disabled = true;
    message.textContent = "Open this page over HTTPS in Chrome on Android to use Bluetooth.";
  }
  button.addEventListener("click", async () => {
    button.disabled = true;
    showStatus("Connecting…");
    message.textContent = "";
    try {
      showPairing(await bluetooth.connect());
    } catch (error) {
      showPairing(false);
      if (error.name !== "NotFoundError") {
        message.textContent = "Check that the Bluetooth controller is running and approve pairing on both devices.";
      }
    } finally {
      button.disabled = false;
    }
  });
} else if (ticket) {
  history.replaceState(null, "", location.pathname + location.search);
  pair({ ticket });
} else {
  refresh();
}
