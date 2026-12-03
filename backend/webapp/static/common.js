// shared by every page: api calls, the device picker in the header, and live glove updates.

// the menu, here once instead of copied into every page
const MENU = [["/", "Gloves"], ["/calibrate", "Calibrate"], ["/record", "Record"],
              ["/train", "Train"], ["/map", "Map"], ["/live", "Live"]];
document.querySelector("header nav").replaceChildren(...MENU.map(([href, text]) => {
  const a = document.createElement("a");
  a.href = href;
  a.textContent = text;
  if (location.pathname === href) a.className = "here";
  return a;
}));

export async function api(path, body, method = "POST") {
  const opts = body === undefined ? {} : {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    throw new Error(detail || res.statusText);
  }
  return data;
}

export const info = await api("/api/info");
export const devices = await api("/api/devices");  // id -> {online, fw, mode, config, recording}
const listeners = [];

// called with every event from the server: status, config, calibration, recording
export function onEvent(fn) { listeners.push(fn); }

export function currentDevice() { return document.getElementById("device").value; }

const picker = document.getElementById("device");
const pill = document.getElementById("device-state");

function renderPicker() {
  const chosen = picker.value || localStorage.getItem("device");
  picker.replaceChildren(...Object.keys(devices).sort().map(id => new Option(id, id)));
  if (!picker.options.length) picker.append(new Option("no glove seen yet", ""));
  if (chosen && devices[chosen]) picker.value = chosen;
  renderPill();
}

function renderPill() {
  const d = devices[picker.value];
  pill.textContent = !d ? "–" : d.online ? `online · ${d.mode}` : "offline";
  pill.className = "pill " + (d && d.online ? "ok" : "bad");
}

picker.addEventListener("change", () => {
  localStorage.setItem("device", picker.value);
  renderPill();
  listeners.forEach(fn => fn({ type: "picked", device: picker.value }));
});
renderPicker();

const events = new EventSource("/api/events");  // reconnects by itself, resuming from the last id
events.onmessage = (msg) => {
  const e = JSON.parse(msg.data);
  if (e.type === "status") {
    const { type, device, ...state } = e;
    const isNew = !devices[device];
    devices[device] = { ...devices[device], ...state };
    isNew ? renderPicker() : renderPill();
  } else if (e.type === "config" && devices[e.device]) {
    devices[e.device].config = e.config;
  }
  listeners.forEach(fn => fn(e));
};

// wait for the first event that matches, or give up
export function waitFor(match, timeoutMs) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { done = true; reject(new Error("no answer from the glove")); }, timeoutMs);
    let done = false;
    onEvent(e => { if (!done && match(e)) { done = true; clearTimeout(timer); resolve(e); } });
  });
}

export const sleep = (ms) => new Promise(r => setTimeout(r, ms));

// a short beep: you can watch your hand instead of the screen
const audio = new AudioContext();
export function beep(freq = 880, ms = 120) {
  // browsers keep audio suspended until the user clicks; the Start click allows it
  if (audio.state === "suspended") audio.resume();
  const osc = audio.createOscillator();
  const gain = audio.createGain();
  osc.frequency.value = freq;
  gain.gain.value = 0.15;
  osc.connect(gain).connect(audio.destination);
  osc.start();
  osc.stop(audio.currentTime + ms / 1000);
}
