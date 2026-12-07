"use strict";

const hash = new URLSearchParams(location.hash.slice(1));
const initialKey = hash.get("setup");
if (initialKey) {
  sessionStorage.setItem("pairing-key", initialKey);
  history.replaceState(null, "", location.pathname);
}

const key = sessionStorage.getItem("pairing-key");
const setupStatus = document.querySelector("#setup-status");
const setupMessage = document.querySelector("#setup-message");
const setupControls = document.querySelector("#setup-controls");
const scan = document.querySelector("#scan");
const qr = document.querySelector("#qr");
const expiry = document.querySelector("#expiry");
const manual = document.querySelector("#manual");
const manualCode = document.querySelector("#manual-code");
const revoke = document.querySelector("#revoke");
const inputPanel = document.querySelector("#input-panel");
const pairingTitle = document.querySelector("#pairing-title");
const pairingHelp = document.querySelector("#pairing-help");
const newCode = document.querySelector("#new-qr");
let busy = false;

async function api(path, method = "GET") {
  const headers = { Authorization: "Bearer " + key };
  const options = { method, headers, signal: AbortSignal.timeout(4000) };
  if (method === "POST") {
    headers["Content-Type"] = "application/json";
    options.body = "{}";
  }
  const response = await fetch(path, options);
  if (response.status === 204) return {};
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

async function refresh() {
  const state = await api("/pairing");
  setupControls.hidden = false;
  scan.hidden = !state.qr && !(state.bluetooth && state.code);
  revoke.hidden = !state.paired;
  inputPanel.hidden = state.input;
  setupStatus.textContent = state.paired ? "Phone paired" : "Waiting for phone";
  setupStatus.dataset.state = state.paired ? "ready" : "idle";
  if (state.bluetooth) {
    pairingTitle.textContent = "Pair over Bluetooth";
    pairingHelp.textContent = "Select GNOME RC in Chrome on your phone and enter this pairing code.";
    newCode.textContent = "New pairing code";
    qr.hidden = true;
    manual.querySelector("summary").hidden = true;
  }
  if (!scan.hidden) {
    if (state.qr && qr.getAttribute("src") !== state.qr) qr.src = state.qr;
    expiry.textContent = "Expires in " + Math.floor(state.seconds / 60) + ":" +
      String(state.seconds % 60).padStart(2, "0");
    manual.hidden = !state.code;
    if (state.bluetooth) manual.open = true;
    manualCode.textContent = state.code || "";
  } else {
    qr.removeAttribute("src");
    manual.open = false;
  }
}

async function run(path, button) {
  if (busy) return;
  busy = true;
  if (button) button.disabled = true;
  try {
    if (path) await api(path, "POST");
    await refresh();
    setupMessage.textContent = path === "/input" ? "Approve access in the GNOME dialog." : "";
    if (setupStatus.dataset.state === "ready" && inputPanel.hidden) setupMessage.textContent = "";
  } catch (error) {
    setupStatus.textContent = "Pairing unavailable";
    setupStatus.dataset.state = "error";
    setupMessage.textContent = error.name === "Error" && error.message
      ? error.message
      : "Start the controller on the computer and reopen the pairing link.";
  } finally {
    if (button) button.disabled = false;
    busy = false;
  }
}

if (key) {
  for (const button of document.querySelectorAll("[data-path]")) {
    button.addEventListener("click", () => run(button.dataset.path, button));
  }
  run();
  setInterval(() => {
    if (!document.hidden) run();
  }, 1200);
} else {
  setupStatus.textContent = "Pairing link required";
  setupMessage.textContent = "Open the pairing link shown in the computer's terminal.";
}
