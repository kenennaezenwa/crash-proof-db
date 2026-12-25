"use strict";

const POLL_INTERVAL = 400;
const TRAVEL_TIME = 900;
const TRAVEL_GAP = 220; // between dots when a server is catching up
const ROWS = 6;

const OUTCOMES = {
  confirmed: "Confirmed",
  not_confirmed: "Not confirmed",
  not_saved: "Not saved",
  unknown: "Result unknown",
};
const STATUSES = {
  running: "Running",
  starting: "Starting",
  stopped: "Shut down",
  "catching-up": "Catching up",
};

const $ = (id) => document.getElementById(id);
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");

let state = null; // the latest facts from the demo server
let saving = false;
const saves = []; // this visitor's saves, newest first
const views = new Map(); // node number -> what the page shows for that server

/* ---------- Talking to the demo server ---------- */

async function request(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(`${path} returned ${response.status}`);
  return response.json();
}

let requested = 0;
let applied = 0;

async function refresh() {
  const number = ++requested;
  const next = await request("/api/state");
  if (number < applied) return; // a newer answer has already arrived
  applied = number;
  state = next;
  if (views.size === 0) build();
  for (const server of state.servers) receive(server);
  render();
}

async function poll() {
  try {
    if (!document.hidden) await refresh();
  } catch {
    showDisconnected();
  }
  setTimeout(poll, POLL_INTERVAL);
}

/* ---------- Turning real log changes into movement ---------- */

function receive(server) {
  const view = views.get(server.node);
  view.server = server;
  if (server.status !== "running") view.wasDown = true;

  // First look at the page, or the demo was restarted: show it as it is.
  if (view.seen === null || server.last_index < view.seen) {
    view.seen = view.shown = server.last_index;
    view.entries = server.entries;
    view.wasDown = server.status !== "running";
    return;
  }

  const arrived = server.entries.filter((entry) => entry.index > view.seen);
  view.seen = server.last_index;
  if (arrived.length === 0) {
    // It restarted and had missed nothing.
    if (isLevel(server) && view.moving === 0) view.wasDown = false;
    return;
  }

  if (server.node === 1 || reducedMotion.matches) {
    // The leader writes to its own disk first, so nothing travels to it.
    arrived.forEach((entry) => land(view, entry));
    if (isLevel(server)) view.wasDown = false;
    return;
  }
  view.catchingUp = view.wasDown;
  arrived.forEach((entry, order) => travel(view, entry, order * TRAVEL_GAP));
}

function isLevel(server) {
  return server.status === "running"
    && server.last_index >= state.servers[0].last_index;
}

function land(view, entry) {
  if (entry.index <= view.shown) return;
  view.shown = entry.index;
  view.entries = [...view.entries, entry].slice(-ROWS);
}

function travel(view, entry, delay) {
  const box = $("cluster").getBoundingClientRect();
  const drops = document.querySelectorAll(".drop");
  const start = drops[0].getBoundingClientRect();
  const end = drops[view.server.node - 1].getBoundingClientRect();
  const x1 = start.left + start.width / 2 - box.left;
  const x2 = end.left + end.width / 2 - box.left;
  const top = start.top - box.top + 11;
  const bottom = start.bottom - box.top;

  const packet = document.createElement("span");
  packet.className = "packet";
  packet.style.setProperty("--colour", `var(--${entry.colour})`);
  packet.textContent = entry.index;
  $("cluster").append(packet);
  view.moving += 1;

  const at = (x, y) => `translate(${x}px, ${y}px)`;
  packet.animate(
    [
      { transform: at(x1, bottom), offset: 0 },
      { transform: at(x1, top), offset: 0.15 },
      { transform: at(x2, top), offset: 0.85 },
      { transform: at(x2, bottom), offset: 1 },
    ],
    { duration: TRAVEL_TIME, delay, fill: "backwards" },
  ).finished.finally(() => {
    packet.remove();
    view.moving -= 1;
    land(view, entry);
    if (view.moving === 0) {
      view.catchingUp = false;
      if (isLevel(view.server)) view.wasDown = false;
    }
    render();
  });
}

async function dotsHaveLanded() {
  const deadline = Date.now() + 2500;
  while ([...views.values()].some((view) => view.moving) && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
}

/* ---------- What visitors can do ---------- */

async function save(colour) {
  saving = true;
  showVerdict("saving", `Saving ${colour}…`, "Waiting for two servers to have it on disk.");
  render();
  let result;
  try {
    result = await request("/api/save", { colour });
    await refresh();
    await dotsHaveLanded();
  } catch {
    result ??= {
      outcome: "unknown", reason: "The demo stopped answering.", index: null,
    };
  }
  saving = false;
  saves.unshift({ colour, ...result });
  saves.length = Math.min(saves.length, 5);
  showVerdict(result.outcome, `${OUTCOMES[result.outcome]}: ${colour}`, result.reason);
  render();
}

async function togglePower(view) {
  const action = view.server.status === "stopped" ? "start" : "kill";
  view.busy = action;
  render();
  try {
    await request(`/api/servers/${view.server.node}/${action}`, {});
    await refresh();
  } catch {
    showDisconnected();
  }
  view.busy = null;
  render();
}

/* ---------- Drawing the page ---------- */

function build() {
  for (const colour of state.colours) {
    const button = document.createElement("button");
    button.type = "button";
    button.append(swatch(colour), colour);
    button.addEventListener("click", () => save(colour));
    $("colours").append(button);
  }
  for (const server of state.servers) {
    const card = $("server-template").content.firstElementChild.cloneNode(true);
    card.querySelector("h3").textContent = server.name;
    const view = {
      card, server, entries: [], seen: null, shown: 0,
      moving: 0, wasDown: false, catchingUp: false, busy: null,
    };
    card.querySelector("button").addEventListener("click", () => togglePower(view));
    views.set(server.node, view);
    $("servers").append(card);
  }
}

function swatch(colour) {
  const dot = document.createElement("i");
  dot.className = "swatch";
  dot.style.setProperty("--colour", `var(--${colour})`);
  return dot;
}

function render() {
  if (!state) return;
  for (const view of views.values()) renderServer(view);
  renderRead();
  renderSaves();

  const leaderRunning = state.servers[0].status === "running";
  $("leader-note").classList.toggle("active", !leaderRunning);
  for (const button of $("colours").children) {
    button.disabled = saving || !leaderRunning;
  }
}

function renderServer(view) {
  const { card, server } = view;
  const catchingUp = view.catchingUp && server.status === "running";
  const status = catchingUp ? "catching-up" : server.status;
  card.dataset.status = status;
  card.querySelector(".status span").textContent = STATUSES[status];
  card.querySelector(".pid").textContent = server.pid ? `Process ${server.pid}` : "No process";
  document.querySelectorAll(".drop")[server.node - 1]
    .classList.toggle("off", server.status === "stopped");

  const button = card.querySelector("button");
  const label = server.status === "stopped" ? "Restart" : "Shut down";
  const busyLabel = view.busy === "kill" ? "Stopping…" : "Starting…";
  button.textContent = view.busy ? busyLabel : label;
  button.setAttribute("aria-label", `${label} ${server.name}`);
  button.disabled = view.busy !== null;

  // Rebuild the rows only when they change, newest first.
  const key = view.entries.map((entry) => entry.index).join() || "empty";
  const log = card.querySelector(".log");
  if (log.dataset.key !== key) {
    log.dataset.key = key;
    log.replaceChildren(...[...view.entries].reverse().map(row));
    if (view.entries.length === 0) {
      const empty = document.createElement("li");
      empty.className = "empty";
      empty.textContent = "Empty";
      log.append(empty);
    }
  }
  const older = view.shown - view.entries.length;
  card.querySelector(".more").textContent = older > 0 ? `and ${older} older` : "";
}

function row(entry) {
  const item = document.createElement("li");
  const number = document.createElement("span");
  number.className = "number";
  number.textContent = entry.index;
  item.append(number, swatch(entry.colour), entry.colour);
  return item;
}

function renderRead() {
  const { status, colour, reason } = state.read;
  const read = $("read");
  read.dataset.status = status;
  if (status === "ok") read.replaceChildren(swatch(colour), colour);
  else read.textContent = status === "empty" ? "Nothing yet" : `Paused. ${reason}`;
}

function renderSaves() {
  // The leader only confirms a save while it is running, so check that too.
  const leaderRunning = state.servers[0].status === "running";
  const latest = saves[0];
  for (const item of saves) {
    if (!["not_confirmed", "unknown"].includes(item.outcome) || !item.index) continue;
    const copies = [...views.values()].filter((view) => view.shown >= item.index);
    if (!leaderRunning || copies.length < 2) continue;
    item.outcome = "confirmed";
    item.late = true;
    if (item === latest && !saving) {
      showVerdict("confirmed", `Confirmed later: ${item.colour}`,
        "A second server now has it on disk, so it counts.");
    }
  }

  $("history-empty").hidden = saves.length > 0;
  $("history").replaceChildren(...saves.map((item) => {
    const line = document.createElement("li");
    line.dataset.outcome = item.outcome;
    const result = document.createElement("span");
    result.className = "result";
    result.textContent = item.late ? "Confirmed later" : OUTCOMES[item.outcome];
    line.append(swatch(item.colour), item.colour, result);
    return line;
  }));
}

function showVerdict(outcome, title, reason) {
  $("verdict").dataset.outcome = outcome;
  $("verdict-title").textContent = title;
  $("verdict-reason").textContent = reason;
}

function showDisconnected() {
  $("read").dataset.status = "paused";
  $("read").textContent = "The demo has stopped. Run python demo.py to start it again.";
  for (const button of document.querySelectorAll("button")) button.disabled = true;
}

poll();
