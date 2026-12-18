"use strict";
// Going Out: browse events, keep stars/hides/going, add events to your calendar.

const TZ = "America/New_York";
const isNew = (e) => e.first_seen > state.firstImport && e.first_seen >= addDays(today(), -7);
const state = {
  firstImport: "", token: null, open: new Set(), events: [], flags: {}, history: [],
  view: "upcoming", search: "", categories: new Set(), showHidden: false,
};
const $ = (id) => document.getElementById(id);

// ---------------------------------------------------------------- dates

const parts = (date) => Object.fromEntries(
  new Intl.DateTimeFormat("en-US", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit", weekday: "short" })
    .formatToParts(date).map((p) => [p.type, p.value]));
const localDay = (date) => { const p = parts(date); return `${p.year}-${p.month}-${p.day}`; };
const today = () => localDay(new Date());
const addDays = (day, n) => {
  const d = new Date(day + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};
const weekday = (day) => new Date(day + "T12:00:00Z").getUTCDay(); // 0 = Sunday

function firstDay(e) { return e.all_day ? e.start.slice(0, 10) : localDay(new Date(e.start)); }
function lastDay(e) { return e.all_day && e.end ? e.end.slice(0, 10) : firstDay(e); }
function onDay(e, day) { return firstDay(e) <= day && day <= lastDay(e); }

function weekendRange() {
  const t = today(), w = weekday(t);
  if (w === 5 || w === 6 || w === 0) return [t, addDays(t, w === 0 ? 0 : 7 - w)];
  const friday = addDays(t, 5 - w);
  return [friday, addDays(friday, 2)];
}

const timeText = (e) => e.all_day
  ? (e.end ? `Runs to ${new Date(e.end + "T12:00:00Z").toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })}` : "All day")
  : new Date(e.start).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: TZ });
const dayHeading = (day) => {
  if (day === today()) return "Today";
  if (day === addDays(today(), 1)) return "Tomorrow";
  return new Date(day + "T12:00:00Z").toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric", timeZone: "UTC" });
};

// ------------------------------------------------------- calendar export

function endOf(e) {
  if (e.end && !e.all_day) return new Date(e.end);
  return new Date(new Date(e.start).getTime() + (e.category === "sports" ? 3 : 2) * 3600e3);
}
const utcStamp = (d) => d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
const dayStamp = (day) => day.replace(/-/g, "");

function calendarDates(e) {
  if (e.all_day) return [dayStamp(firstDay(e)), dayStamp(addDays(lastDay(e), 1))];
  return [utcStamp(new Date(e.start)), utcStamp(endOf(e))];
}

function googleLink(e) {
  const [from, to] = calendarDates(e);
  const q = new URLSearchParams({
    action: "TEMPLATE", text: e.title, dates: `${from}/${to}`,
    details: [e.details, e.url].filter(Boolean).join("\n"), location: e.venue, ctz: TZ,
  });
  return `https://calendar.google.com/calendar/render?${q}`;
}

function downloadIcs(e) {
  const esc = (s) => String(s || "").replace(/[\\;,]/g, (c) => "\\" + c).replace(/\n/g, "\\n");
  const [from, to] = calendarDates(e);
  const kind = e.all_day ? ";VALUE=DATE" : "";
  const text = [
    "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//social-calendar//EN", "BEGIN:VEVENT",
    `UID:${e.id}@social-calendar`, `DTSTAMP:${utcStamp(new Date())}`,
    `DTSTART${kind}:${from}`, `DTEND${kind}:${to}`, `SUMMARY:${esc(e.title)}`,
    `LOCATION:${esc(e.venue)}`, `DESCRIPTION:${esc([e.details, e.url].filter(Boolean).join("\n"))}`,
    `URL:${e.url}`, "END:VEVENT", "END:VCALENDAR",
  ].join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/calendar" }));
  link.download = e.title.replace(/[^\w]+/g, "-").slice(0, 60) + ".ics";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

// --------------------------------------------------------------- API

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json" };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401) { signOut(); throw new Error("Please sign in again."); }
  if (!response.ok) throw new Error(`Something went wrong (${response.status}).`);
  return response.json();
}

async function load() {
  setStatus("Loading…");
  try {
    const data = await api("/api/events");
    state.events = data.events; state.flags = data.flags || {};
    // Everything from the very first collection isn't "new"; only later arrivals are.
    state.firstImport = state.events.reduce((m, e) => (e.first_seen && e.first_seen < m ? e.first_seen : m), "9999");
    $("who").textContent = data.user;
    buildChips();
    render();
  } catch (error) { setStatus(error.message); }
}

async function setFlag(id, change) {
  const before = state.flags[id];
  state.flags[id] = { ...(before || {}), ...change };
  render();
  try {
    const data = await api(`/api/flags/${id}`, { method: "PUT", body: JSON.stringify(change) });
    state.flags[id] = data.flag;
  } catch (error) {
    state.flags[id] = before;
    render();
    setStatus(error.message);
  }
}

// -------------------------------------------------------------- sign-in

function saveToken(token) {
  state.token = token;
  try { token ? sessionStorage.setItem("token", token) : sessionStorage.removeItem("token"); } catch (_) {}
}

function signOut() {
  saveToken(null);
  $("signin").hidden = false;
  $("list").replaceChildren();
  setStatus("");
  if (window.google?.accounts?.id) google.accounts.id.prompt();
}

function loadGoogle(clientId) {
  const script = document.createElement("script");
  script.src = "https://accounts.google.com/gsi/client";
  script.async = true;
  script.onload = () => {
    google.accounts.id.initialize({
      client_id: clientId, auto_select: true, use_fedcm_for_prompt: true,
      callback: (answer) => { saveToken(answer.credential); $("signin").hidden = true; load(); },
    });
    google.accounts.id.renderButton($("gbutton"), { theme: "outline", size: "large", shape: "pill" });
    if (!state.token) { $("signin").hidden = false; setStatus(""); google.accounts.id.prompt(); }
  };
  document.head.append(script);
}

// ------------------------------------------------------------- display

function setStatus(text) { $("status").textContent = text; $("status").hidden = !text; }

function buildChips() {
  const names = new Map(state.events.map((e) => [e.category, e.category_name]));
  $("chips").replaceChildren(...[...names].sort((a, b) => a[1].localeCompare(b[1])).map(([key, name]) => {
    const chip = document.createElement("button");
    chip.textContent = name;
    chip.classList.toggle("on", state.categories.has(key));
    chip.onclick = () => {
      state.categories.has(key) ? state.categories.delete(key) : state.categories.add(key);
      chip.classList.toggle("on");
      render();
    };
    return chip;
  }));
}

function visible() {
  const t = today(), now = Date.now();
  const words = state.search.toLowerCase().split(/\s+/).filter(Boolean);
  const [wkStart, wkEnd] = weekendRange();
  const source = state.view === "history" ? state.history : state.events;
  return source.filter((e) => {
    const flag = state.flags[e.id] || {};
    if (state.view !== "history") {
      if (flag.hide && !state.showHidden) return false;
      if (!e.all_day && new Date(e.start).getTime() < now - 30 * 60e3) return false;
    }
    if (state.categories.size && !state.categories.has(e.category)) return false;
    if (words.length) {
      const text = `${e.title} ${e.venue} ${e.category_name} ${e.details || ""}`.toLowerCase();
      if (!words.every((w) => text.includes(w))) return false;
    }
    switch (state.view) {
      case "weekend": return firstDay(e) <= wkEnd && lastDay(e) >= wkStart;
      case "new": return isNew(e);
      case "starred": return flag.star || flag.going || e.favorite;
      default: return true;
    }
  });
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function row(e) {
  const flag = state.flags[e.id] || {};
  const r = el("div", "row" + (flag.hide ? " hidden-event" : "") + (flag.going ? " is-going" : ""));

  r.append(el("div", "time", timeText(e)));

  const what = el("div", "what");
  const title = el("a", "title", e.title);
  title.href = e.url; title.target = "_blank"; title.rel = "noopener";
  const sub = el("div", "sub");
  sub.append(el("span", "venue", e.venue.split(",")[0]), el("span", "tag", e.category_name));
  if (flag.going) sub.append(el("span", "badge going-badge", "✓ going"));
  if (e.favorite) sub.append(el("span", "badge", "★ favorite"));
  if (isNew(e)) sub.append(el("span", "badge", "new"));
  if (e.status === "gone") sub.append(el("span", "badge", "no longer listed"));
  what.append(title, sub);

  const acts = el("div", "acts");
  if (state.view !== "history") {
    const star = el("button", "icon" + (flag.star ? " on" : ""), flag.star ? "★" : "☆");
    star.title = flag.star ? "Unstar" : "Star";
    star.setAttribute("aria-label", star.title);
    star.onclick = () => setFlag(e.id, { star: !flag.star });
    acts.append(star);
  }
  const gcal = el("a", "icon", "+");
  gcal.href = googleLink(e); gcal.target = "_blank"; gcal.rel = "noopener";
  gcal.title = "Add to Google Calendar"; gcal.setAttribute("aria-label", gcal.title);
  const more = el("button", "icon", "⋯");
  more.title = "More"; more.setAttribute("aria-label", "More options");
  acts.append(gcal, more);

  const panel = el("div", "panel");
  panel.hidden = !state.open.has(e.id);
  panel.append(el("div", "full-venue", e.venue));
  if (e.details) panel.append(el("div", "details", e.details));
  const buttons = el("div", "buttons");
  if (state.view !== "history") {
    const going = el("button", flag.going ? "on" : "", flag.going ? "✓ Going" : "Going?");
    going.onclick = () => setFlag(e.id, { going: !flag.going });
    const hide = el("button", "", flag.hide ? "Unhide" : "Hide");
    hide.onclick = () => setFlag(e.id, { hide: !flag.hide });
    buttons.append(going, hide);
  }
  const ics = el("button", "", "Download .ics");
  ics.onclick = () => downloadIcs(e);
  const link = el("a", "", "Event page ↗");
  link.href = e.url; link.target = "_blank"; link.rel = "noopener";
  buttons.append(ics, link);
  panel.append(buttons);
  more.onclick = () => {
    panel.hidden = !panel.hidden;
    panel.hidden ? state.open.delete(e.id) : state.open.add(e.id);
  };

  r.append(what, acts, panel);
  return r;
}

function dayLabel(day) {
  const label = el("div", "day-label");
  const date = new Date(day + "T12:00:00Z");
  const long = date.toLocaleDateString("en-US", { weekday: "long", timeZone: "UTC" });
  const short = date.toLocaleDateString("en-US", { weekday: "short", timeZone: "UTC" });
  const name = day === today() ? "Today" : day === addDays(today(), 1) ? "Tomorrow" : null;
  const nameEl = el("span", "day-name");
  nameEl.append(el("span", "long", name || long), el("span", "short", name === "Tomorrow" ? "Tmrw" : name || short));
  label.append(nameEl,
    el("span", "day-date", date.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })));
  if (day === today()) label.classList.add("is-today");
  return label;
}

function render() {
  const items = visible();
  const groups = new Map();
  const t = today();
  for (const e of items) {
    const day = state.view === "history" ? firstDay(e) : (firstDay(e) < t ? t : firstDay(e));
    if (!groups.has(day)) groups.set(day, []);
    groups.get(day).push(e);
  }
  const days = [...groups.keys()].sort();
  if (state.view === "history") days.reverse();
  $("list").replaceChildren(...days.map((day) => {
    const section = el("section", "day");
    const rows = el("div", "rows");
    rows.append(...groups.get(day).map(row));
    section.append(dayLabel(day), rows);
    return section;
  }));
  const empty = { new: "Nothing new this week.", starred: "No starred events yet.", history: "Nothing marked as going yet." };
  setStatus(items.length ? "" : (empty[state.view] || "No matching events."));
}

// Keep the pinned day labels just under the header, whatever its height.
function trackHeader() {
  const set = () => document.documentElement.style.setProperty("--head", $("top").offsetHeight + "px");
  new ResizeObserver(set).observe($("top"));
  set();
}

// ------------------------------------------------------------ controls

$("views").onclick = async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  state.view = button.dataset.view;
  for (const b of $("views").children) b.classList.toggle("on", b === button);
  if (state.view === "history") {
    try { state.history = (await api("/api/history")).events; } catch (error) { setStatus(error.message); return; }
  }
  render();
};
$("search").oninput = (event) => { state.search = event.target.value; render(); };
$("showHidden").onchange = (event) => { state.showHidden = event.target.checked; render(); };

trackHeader();
(async function start() {
  try { state.token = sessionStorage.getItem("token"); } catch (_) {}
  const config = await (await fetch("/api/config")).json();
  if (config.dev) { $("who").textContent = "local test mode"; return load(); }
  loadGoogle(config.client_id);
  if (state.token) load();
})();
