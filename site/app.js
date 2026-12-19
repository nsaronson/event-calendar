"use strict";
// Going Out: browse events, keep stars/hides/going, add events to your calendar.

const TZ = "America/New_York";
// New: found in the past week, but not in the batch that came when its source was added.
const isNew = (e) => Boolean(e.first_seen) && e.first_seen >= addDays(today(), -7)
  && e.first_seen > (state.sourceStarted[e.source] || "");
const state = {
  sourceStarted: {}, token: null, open: new Set(), events: [], flags: {}, history: [],
  view: "upcoming", search: "", categories: new Set(), showHidden: false,
  home: null, maxMiles: 0,
  date: "", dateFrom: "", dateTo: "", time: "", timeFrom: 1080, timeTo: 1260, area: "",
  hiddenVenues: new Set(), hiddenSeries: new Set(), series: new Map(),
  favVenues: new Set(), favSeries: new Set(),
  categoryInfo: {}, reasons: new Map(), feed: "", emails: true, dev: false,
  nextOnly: localStorage.getItem("nextOnly") === "1",
};
const $ = (id) => document.getElementById(id);

// ------------------------------------------------------------- distance

const point = (text) => (text ? text.split(",").map(Number) : null);

// Straight-line miles between [lat, lon] points.
function miles(a, b) {
  const rad = Math.PI / 180;
  const h = Math.sin((b[0] - a[0]) * rad / 2) ** 2
    + Math.cos(a[0] * rad) * Math.cos(b[0] * rad) * Math.sin((b[1] - a[1]) * rad / 2) ** 2;
  return 3958.8 * 2 * Math.asin(Math.sqrt(h));
}

function distance(e) {
  const home = state.home && point(state.home.geo), there = point(e.geo);
  return home && there ? miles(home, there) : null;
}

// Streets add roughly a third to the straight line; walking is about 3 mph.
const milesText = (d) => `${d < 10 ? d.toFixed(1) : Math.round(d)} mi`;
const walkText = (d) => (d <= 1.5 ? `~${Math.max(5, Math.round((d * 1.3 / 3) * 60 / 5) * 5)} min walk` : "");

function directionsLink(e) {
  const query = { api: "1", destination: e.venue, travelmode: "transit" };
  if (state.home) query.origin = state.home.address;
  return "https://www.google.com/maps/dir/?" + new URLSearchParams(query);
}

function showHome() {
  $("homeButton").hidden = false;
  $("homeButton").textContent = "Settings";
  $("homeButton").title = state.home ? state.home.matched : "Set your home address to see distances";
  $("distance").hidden = !state.home;
  if (!state.home) { state.maxMiles = 0; $("distance").value = ""; }
}

async function saveProfile(change) {
  const response = await fetch("/api/profile", {
    method: "PUT", body: JSON.stringify(change),
    headers: { "Content-Type": "application/json", ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}) },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "That didn't work.");
  applySettings(data);
  render();
}

function applySettings(data) {
  state.home = data.home || null;
  if (data.feed) state.feed = data.feed;
  if ("emails" in data) state.emails = data.emails;
  $("prefEmails").checked = state.emails;
  const feedUrl = location.origin + state.feed;
  $("feedGoogle").href = "https://calendar.google.com/calendar/r?cid=" + encodeURIComponent(feedUrl.replace(/^https?:/, "webcal:"));
  state.hiddenVenues = new Set(data.hidden_venues || []);
  state.hiddenSeries = new Set(data.hidden_series || []);
  state.favVenues = new Set(data.fav_venues || []);
  state.favSeries = new Set(data.fav_series || []);
  showHome();
  showHiddenList();
  showFavList();
}

// Hide or unhide a whole venue or series; saved to your account.
async function toggleHidden(kind, name) {
  const set = kind === "venue" ? state.hiddenVenues : state.hiddenSeries;
  const before = new Set(set);
  set.has(name) ? set.delete(name) : set.add(name);
  render();
  try {
    await saveProfile({ [kind === "venue" ? "hidden_venues" : "hidden_series"]: [...set] });
  } catch (error) {
    kind === "venue" ? (state.hiddenVenues = before) : (state.hiddenSeries = before);
    render();
    setStatus(error.message);
  }
}

// Favorite a whole venue or series; saved to your account.
async function toggleFavorite(kind, name) {
  const field = kind === "venue" ? "favVenues" : "favSeries";
  const before = new Set(state[field]);
  state[field].has(name) ? state[field].delete(name) : state[field].add(name);
  render(); showFavList();
  try {
    await saveProfile({ [kind === "venue" ? "fav_venues" : "fav_series"]: [...state[field]] });
  } catch (error) {
    state[field] = before;
    render(); showFavList();
    setStatus(error.message);
  }
}

// Favorites: your favorite venues and series, plus venues marked favorite in config.toml.
function favoriteWhy(e) {
  if (state.favSeries.has(seriesKey(e))) return "series";
  if (state.favVenues.has(venueName(e))) return "venue";
  return e.favorite ? "config" : "";
}
const isFavorite = (e) => Boolean(favoriteWhy(e));

function showFavList() {
  const items = [
    ...[...state.favVenues].sort().map((name) => ["venue", name, `Everything at ${name}`]),
    ...[...state.favSeries].sort().map((key) => ["series", key, key.replace("|", " · ")]),
  ];
  $("favList").replaceChildren(...items.map(([kind, name, text]) => {
    const li = el("li", "", "");
    const undo = el("button", "", "Remove");
    undo.type = "button";
    undo.onclick = () => toggleFavorite(kind, name);
    li.append(el("span", "", `♥ ${text}`), undo);
    return li;
  }));
  $("favNone").hidden = items.length > 0;
}

function showHiddenList() {
  const list = $("hiddenList");
  const items = [
    ...[...state.hiddenVenues].sort().map((name) => ["venue", name, `Everything at ${name}`]),
    ...[...state.hiddenSeries].sort().map((key) => ["series", key, key.replace("|", " · ")]),
  ];
  list.replaceChildren(...items.map(([kind, name, text]) => {
    const li = el("li", "", "");
    const undo = el("button", "", "Unhide");
    undo.type = "button";
    undo.onclick = () => toggleHidden(kind, name);
    li.append(el("span", "", text), undo);
    return li;
  }));
  $("hiddenNone").hidden = items.length > 0;
}

async function saveHome(address) {
  $("homeMessage").textContent = address ? "Looking up…" : "";
  try {
    const response = await fetch("/api/profile", {
      method: "PUT", body: JSON.stringify({ address }),
      headers: { "Content-Type": "application/json", ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}) },
    });
    const data = await response.json();
    if (!response.ok) { $("homeMessage").textContent = data.error || "That didn't work."; return; }
    applySettings(data);
    render();
    $("homeMessage").textContent = state.home ? `Saved. Found as: ${state.home.matched}` : "Removed.";
    $("homeClear").hidden = !state.home;
  } catch (_) { $("homeMessage").textContent = "Couldn't reach the server; try again."; }
}

// -------------------------------------------------------------- sources

const sourcesState = { checked: null, categories: [] };

async function send(path, method, body) {
  const response = await fetch(path, {
    method, body: body === undefined ? undefined : JSON.stringify(body),
    headers: { "Content-Type": "application/json", ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Something went wrong (${response.status}).`);
  return data;
}

const say = (text) => { $("sourcesMessage").textContent = text; };

async function loadSources() {
  const data = await send("/api/sources", "GET");
  sourcesState.categories = data.categories;
  for (const select of document.querySelectorAll(".category-select")) {
    const keep = select.value;
    select.replaceChildren(...data.categories.map((c) => { const o = el("option", "", c.name); o.value = c.key; return o; }));
    select.value = keep || (data.categories.some((c) => c.key === "other") ? "other" : data.categories[0]?.key);
  }
  const kinds = { jsonld: "event page", squarespace_events: "Squarespace events page", weekly: "weekly" };
  $("addedList").replaceChildren(...data.sources.map((src) => {
    const li = el("li");
    const text = el("span", "", `${src.name} · ${kinds[src.type] || src.type}${src.type === "weekly" ? ` (${src.weekday}${src.time ? " " + src.time : ""})` : ""}`);
    li.append(text, removeButton(src.id, `Remove ${src.name}? Its upcoming events will disappear.`));
    return li;
  }));
  $("addedNone").hidden = data.sources.length > 0;
  $("reminderList").replaceChildren(...data.reminders.map((r) => {
    const li = el("li");
    const text = el("span", "reminder");
    if (r.name) text.append(el("strong", "", r.name + " "));
    if (r.url) { const a = el("a", "", r.url.replace(/^https?:\/\//, "")); a.href = r.url; a.target = "_blank"; a.rel = "noopener"; text.append(a, " "); }
    if (r.note) text.append(el("span", "muted", r.note));
    li.append(text, removeButton(r.id));
    return li;
  }));
  $("reminderNone").hidden = data.reminders.length > 0;
}

function removeButton(id, question) {
  const b = el("button", "", "Remove");
  b.type = "button";
  b.onclick = async () => {
    if (question && !confirm(question)) return;
    try { await send(`/api/sources/${id}`, "DELETE"); await loadSources(); if (id.startsWith("source:")) load(); }
    catch (error) { say(error.message); }
  };
  return b;
}

async function checkPage(event) {
  event.preventDefault();
  const url = $("checkUrl").value.trim();
  $("checkButton").disabled = true;
  $("checkResult").hidden = true;
  say("Checking…");
  try {
    const found = await send("/api/sources/check", "POST", { url });
    sourcesState.checked = found;
    $("checkResult").hidden = false;
    $("checkSummary").textContent = found.ok
      ? `Found ${found.count} upcoming event${found.count === 1 ? "" : "s"}. For example:`
      : `Can't add this automatically: ${found.reason}.`;
    $("checkSample").replaceChildren(...(found.sample || []).map((x) =>
      el("li", "", `${x.title} · ${new Date(x.start).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: TZ })}`)));
    $("checkAddFields").hidden = !found.ok;
    $("checkNoteLabel").hidden = found.ok;
    $("saveReminder").textContent = found.ok ? "Save as a reminder instead" : "Save as a reminder";
    $("addSource").hidden = !found.ok;
    $("addName").value = found.name || "";
    $("addVenue").value = found.name || "";
    $("checkNote").value = found.ok ? "" : found.reason;
    say("");
  } catch (error) { say(error.message); }
  $("checkButton").disabled = false;
}

async function addChecked() {
  const found = sourcesState.checked;
  say("Adding and collecting its events…");
  try {
    const data = await send("/api/sources", "POST", {
      type: found.type, url: found.url, name: $("addName").value, venue: $("addVenue").value, category: $("addCategory").value,
    });
    say(data.error ? `Added, but the first collection failed (${data.error}); it'll retry tomorrow morning.`
      : `Added. ${data.collected} event${data.collected === 1 ? " is" : "s are"} now in your list.`);
    $("checkResult").hidden = true; $("checkUrl").value = "";
    await loadSources(); load();
  } catch (error) { say(error.message); }
}

async function saveReminder(body) {
  try {
    await send("/api/reminders", "POST", body);
    say("Saved as a reminder.");
    await loadSources();
    return true;
  } catch (error) { say(error.message); return false; }
}

async function addWeekly(event) {
  event.preventDefault();
  say("Adding…");
  try {
    const data = await send("/api/sources", "POST", {
      type: "weekly", name: $("wkName").value, weekday: $("wkDay").value, time: $("wkTime").value,
      venue: $("wkVenue").value, url: $("wkUrl").value, category: $("wkCategory").value,
    });
    say(`Added. The next ${data.collected} dates are in your list.`);
    $("weeklyForm").reset();
    await loadSources(); load();
  } catch (error) { say(error.message); }
}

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
    state.categoryInfo = data.categories || {};
    applySettings(data);
    findSeries();
    // Everything from the very first collection isn't "new"; only later arrivals are.
    state.sourceStarted = data.source_started || {};
    $("who").textContent = data.user;
    buildChips(); buildAreas();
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

// Google's sign-in lasts an hour; it's swapped once for our own 30-day login.
function saveToken(token, expires) {
  state.token = token;
  try {
    if (token) localStorage.setItem("session", JSON.stringify({ token, expires }));
    else localStorage.removeItem("session");
  } catch (_) {}
}

function storedToken() {
  try {
    const saved = JSON.parse(localStorage.getItem("session") || "null");
    if (saved && saved.expires * 1000 > Date.now() + 60e3) return saved.token;
  } catch (_) {}
  return null;
}

async function exchange(googleToken) {
  const response = await fetch("/api/session", { method: "POST", headers: { Authorization: `Bearer ${googleToken}` } });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Sign-in didn't work.");
  saveToken(data.session, data.expires);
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
      callback: async (answer) => {
        try { await exchange(answer.credential); $("signin").hidden = true; load(); }
        catch (error) { setStatus(error.message); }
      },
    });
    google.accounts.id.renderButton($("gbutton"), { theme: "outline", size: "large", shape: "pill" });
    if (!state.token) { $("signin").hidden = false; setStatus(""); google.accounts.id.prompt(); }
  };
  document.head.append(script);
}

// ------------------------------------------------------------- display

function setStatus(text) { $("status").textContent = text; $("status").hidden = !text; }

const colorOf = (key) => state.categoryInfo[key]?.color || "#8a8f98";

// Chips in config order, colored like the rows, so they double as the key.
function buildChips() {
  const present = new Set(state.events.map((e) => e.category));
  const order = Object.keys(state.categoryInfo).filter((k) => present.has(k));
  for (const e of state.events) if (!order.includes(e.category)) order.push(e.category);
  const label = (key) => state.categoryInfo[key]?.name || state.events.find((e) => e.category === key).category_name;
  $("chips").replaceChildren(...order.map((key) => {
    const chip = document.createElement("button");
    chip.style.setProperty("--cat", colorOf(key));
    chip.append(el("span", "dot"), label(key));
    chip.classList.toggle("on", state.categories.has(key));
    chip.onclick = () => {
      state.categories.has(key) ? state.categories.delete(key) : state.categories.add(key);
      chip.classList.toggle("on");
      render();
    };
    return chip;
  }));
}

// ------------------------------------------------------- repeating events

const venueName = (e) => e.venue.split(",")[0].trim();
const seriesKey = (e) => `${e.title.trim()}|${venueName(e)}`;
const DAY = 86400e3;

// Same title at the same venue more than once is a series. Weekly if every
// date is the same weekday and time, a whole number of weeks apart.
function findSeries() {
  const groups = new Map();
  for (const e of state.events) {
    const key = seriesKey(e);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(e);
  }
  state.series = new Map();
  for (const [key, list] of groups) {
    if (list.length < 2) continue;
    list.sort((a, b) => a.start.localeCompare(b.start));
    const days = list.map((e) => Date.parse(firstDay(e) + "T12:00:00Z"));
    const sameTime = list.every((e) => timeText(e) === timeText(list[0]));
    const gaps = days.slice(1).map((d, i) => Math.round((d - days[i]) / DAY));
    const weekly = sameTime && gaps.every((g) => g > 0 && g % 7 === 0);
    const weekday = new Date(days[0]).toLocaleDateString("en-US", { weekday: "long", timeZone: "UTC" });
    const label = weekly ? (gaps.every((g) => g === 7) ? `Every ${weekday}` : `${weekday}s`) : `${list.length} dates`;
    state.series.set(key, { label, count: list.length, weekly });
  }
}

// ------------------------------------------------------ date, time, area

const minutesFormat = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "numeric", minute: "numeric", hourCycle: "h23" });
function startMinutes(e) {
  const parts = Object.fromEntries(minutesFormat.formatToParts(new Date(e.start)).map((p) => [p.type, p.value]));
  return Number(parts.hour) * 60 + Number(parts.minute);
}

// Days an event is on, within [from, to] (multi-day runs count on each day).
function daysOn(e, from, to) {
  const days = [];
  let d = firstDay(e) > from ? firstDay(e) : from;
  const end = lastDay(e) < to ? lastDay(e) : to;
  for (let i = 0; d <= end && i < 400; i++, d = addDays(d, 1)) days.push(d);
  return days;
}

function dateMatches(e) {
  if (!state.date) return true;
  const t = today();
  let from = t, to = addDays(t, 400), days = null;
  switch (state.date) {
    case "today": to = t; break;
    case "tomorrow": from = to = addDays(t, 1); break;
    case "7": to = addDays(t, 6); break;
    case "30": to = addDays(t, 29); break;
    case "weeknights": days = [1, 2, 3, 4]; break;
    case "weekends": days = [5, 6, 0]; break;
    case "custom":
      from = state.dateFrom || "0000-00-00"; to = state.dateTo || "9999-12-31";
      break;
  }
  const on = daysOn(e, from, to);
  return days ? on.some((d) => days.includes(weekday(d))) : on.length > 0;
}

// Events without a known time (all-day, multi-day runs) don't match a time filter.
function timeMatches(e) {
  if (!state.time) return true;
  if (e.all_day) return false;
  const [lo, hi] = state.time === "custom" ? [state.timeFrom, state.timeTo] : state.time.split("-").map(Number);
  const m = startMinutes(e);
  return state.time === "custom" ? m >= lo && m <= hi : m >= lo && m < hi;
}

const areaText = (e) => [e.neighborhood, e.city].filter(Boolean).join(", ");

function areaMatches(e) {
  if (!state.area) return true;
  const [kind, city, name] = state.area.split("|");
  return e.city === city && (kind === "city" || e.neighborhood === name);
}

// Cities with the most events first; neighborhoods listed under their city.
function buildAreas() {
  const cities = new Map();
  for (const e of state.events) {
    if (!e.city) continue;
    const c = cities.get(e.city) || { count: 0, hoods: new Map() };
    c.count++;
    if (e.neighborhood) c.hoods.set(e.neighborhood, (c.hoods.get(e.neighborhood) || 0) + 1);
    cities.set(e.city, c);
  }
  const option = (value, text) => { const o = document.createElement("option"); o.value = value; o.textContent = text; return o; };
  const list = [option("", "Any area")];
  const towns = [];
  for (const [city, c] of [...cities].sort((a, b) => b[1].count - a[1].count)) {
    if (!c.hoods.size) { towns.push(option(`city|${city}`, city)); continue; }
    const group = document.createElement("optgroup");
    group.label = city;
    group.append(option(`city|${city}`, `All of ${city}`),
      ...[...c.hoods.keys()].sort().map((name) => option(`hood|${city}|${name}`, name)));
    list.push(group);
  }
  if (towns.length) {
    const group = document.createElement("optgroup");
    group.label = "Other towns";
    group.append(...towns);
    list.push(group);
  }
  $("areaFilter").replaceChildren(...list);
  $("areaFilter").value = state.area;
  if ($("areaFilter").value !== state.area) state.area = "";
}

function isHidden(e) {
  const flag = state.flags[e.id] || {};
  return Boolean(flag.hide) || state.hiddenVenues.has(venueName(e)) || state.hiddenSeries.has(seriesKey(e));
}

function visible() {
  const t = today(), now = Date.now();
  const words = state.search.toLowerCase().split(/\s+/).filter(Boolean);
  const [wkStart, wkEnd] = weekendRange();
  const source = state.view === "history" ? state.history : state.events;
  const shown = source.filter((e) => {
    const flag = state.flags[e.id] || {};
    if (state.view !== "history") {
      if (isHidden(e) && !state.showHidden && state.view !== "venues") return false;
      if (!e.all_day && new Date(e.start).getTime() < now - 30 * 60e3) return false;
    }
    if (state.categories.size && !state.categories.has(e.category)) return false;
    if (state.maxMiles && !(distance(e) <= state.maxMiles)) return false;
    if (!dateMatches(e) || !timeMatches(e) || !areaMatches(e)) return false;
    if (words.length) {
      const text = `${e.title} ${e.venue} ${areaText(e)} ${e.category_name} ${e.details || ""}`.toLowerCase();
      if (!words.every((w) => text.includes(w))) return false;
    }
    switch (state.view) {
      case "weekend": return firstDay(e) <= wkEnd && lastDay(e) >= wkStart;
      case "new": return isNew(e);
      case "starred": return flag.star || flag.going;
      case "favorites": return isFavorite(e);
      case "foryou": return state.reasons.has(e.id);
      default: return true;
    }
  });
  if (!state.nextOnly || state.view === "history" || state.view === "venues") return shown;
  // Only the next date of each series (dates you starred or are going to still show).
  const seen = new Set();
  return shown.filter((e) => {
    const flag = state.flags[e.id] || {};
    const key = seriesKey(e);
    if (flag.star || flag.going || !state.series.has(key)) return true;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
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
  const hidden = state.view !== "history" && isHidden(e);
  const r = el("div", "row" + (hidden ? " hidden-event" : "") + (flag.going ? " is-going" : ""));
  r.style.setProperty("--cat", colorOf(e.category));

  const when = el("div", "time", timeText(e));
  const far = distance(e);
  if (far !== null) when.append(el("span", "time-away", milesText(far)));
  r.append(when, el("div", "cat-col", "")); // the category column on wider screens
  r.lastChild.append(el("span", "tag", e.category_name));

  const what = el("div", "what");
  const title = el("a", "title", e.title);
  title.href = e.url; title.target = "_blank"; title.rel = "noopener";
  const sub = el("div", "sub");
  sub.append(el("span", "tag", e.category_name), el("span", "venue", e.venue.split(",")[0]));
  if (areaText(e)) sub.append(el("span", "area", areaText(e)));
  const away = distance(e);
  if (away !== null) {
    sub.append(el("span", "away", milesText(away)));
    if (walkText(away)) sub.append(el("span", "away walk", walkText(away)));
  }
  const series = state.view !== "history" && state.series.get(seriesKey(e));
  if (series) {
    const badge = el("span", "repeat", "↻");
    badge.title = series.label;
    badge.append(el("span", "repeat-text", ` ${series.label}`));
    sub.append(badge);
  }
  if (flag.going) sub.append(el("span", "badge going-badge", "✓ going"));
  const fav = favoriteWhy(e);
  if (fav) sub.append(el("span", "badge fav-badge", fav === "series" ? "♥ favorite series" : "♥ favorite"));
  if (isNew(e)) sub.append(el("span", "badge", "new"));
  if (e.status === "gone") sub.append(el("span", "badge", "no longer listed"));
  what.append(title, sub);
  if (state.view === "foryou" && state.reasons.get(e.id)) what.append(el("div", "reason", state.reasons.get(e.id)));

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
  if (away !== null && walkText(away)) panel.append(el("div", "", `${milesText(away)} from home, ${walkText(away)}`));
  if (e.details) panel.append(el("div", "details", e.details));
  const buttons = el("div", "buttons");
  if (state.view !== "history") {
    const going = el("button", flag.going ? "on" : "", flag.going ? "✓ Going" : "Going?");
    going.onclick = () => setFlag(e.id, { going: !flag.going });
    buttons.append(going, favMenu(e, series), hideMenu(e, flag, series));
  }
  const ics = el("button", "", "Download .ics");
  ics.onclick = () => downloadIcs(e);
  const link = el("a", "", "Event page ↗");
  link.href = e.url; link.target = "_blank"; link.rel = "noopener";
  const route = el("a", "", "Directions ↗");
  route.href = directionsLink(e); route.target = "_blank"; route.rel = "noopener";
  route.title = state.home ? "Transit directions from home" : "Directions (set a home address to start from home)";
  buttons.append(route, ics, link);
  panel.append(buttons);
  more.onclick = () => {
    panel.hidden = !panel.hidden;
    panel.hidden ? state.open.delete(e.id) : state.open.add(e.id);
  };

  r.append(what, acts, panel);
  return r;
}

// "♡ Favorite ▾": the series and/or the venue.
function favMenu(e, series) {
  const venue = venueName(e), key = seriesKey(e);
  const seriesOn = state.favSeries.has(key), venueOn = state.favVenues.has(venue);
  const { menu, choice } = dropdown(seriesOn || venueOn ? "♥ Favorite ▾" : "♡ Favorite ▾", seriesOn || venueOn);
  if (series) choice(seriesOn ? "Unfavorite this series" : `Favorite this series (${series.label.toLowerCase()})`,
    () => toggleFavorite("series", key));
  else choice(seriesOn ? "Unfavorite this show" : "Favorite this show (and any future dates)", () => toggleFavorite("series", key));
  choice(venueOn ? `Unfavorite ${venue}` : `Favorite everything at ${venue}`, () => toggleFavorite("venue", venue));
  return menu;
}

// A small button-and-list menu (shares the Hide menu's look).
function dropdown(text, on) {
  const menu = el("div", "hide-menu" + (on ? " on" : ""));
  const toggle = el("button", "menu-toggle", text);
  toggle.type = "button";
  toggle.setAttribute("aria-haspopup", "menu");
  toggle.setAttribute("aria-expanded", "false");
  const list = el("div", "menu-list");
  list.setAttribute("role", "menu");
  list.hidden = true;
  const setOpen = (open) => { list.hidden = !open; toggle.setAttribute("aria-expanded", String(open)); };
  toggle.onclick = () => setOpen(list.hidden);
  menu.close = () => setOpen(false);
  const choice = (label, act) => {
    const b = el("button", "", label);
    b.type = "button";
    b.setAttribute("role", "menuitem");
    b.onclick = () => { setOpen(false); act(); };
    list.append(b);
  };
  menu.append(toggle, list);
  return { menu, choice };
}

// One "Hide ▾" menu for the three ways to hide; each turns into "Unhide …" once used.
function hideMenu(e, flag, series) {
  const venue = venueName(e), key = seriesKey(e);
  const seriesOff = state.hiddenSeries.has(key), venueOff = state.hiddenVenues.has(venue);
  const anyOff = flag.hide || seriesOff || venueOff;
  const menu = el("div", "hide-menu" + (anyOff ? " on" : ""));
  const toggle = el("button", "menu-toggle", anyOff ? "Hidden ▾" : "Hide ▾");
  toggle.type = "button";
  toggle.setAttribute("aria-haspopup", "menu");
  toggle.setAttribute("aria-expanded", "false");
  const list = el("div", "menu-list");
  list.setAttribute("role", "menu");
  list.hidden = true;
  const setOpen = (open) => { list.hidden = !open; toggle.setAttribute("aria-expanded", String(open)); };
  toggle.onclick = () => setOpen(list.hidden);
  menu.close = () => setOpen(false);
  const choice = (text, act) => {
    const b = el("button", "", text);
    b.type = "button";
    b.setAttribute("role", "menuitem");
    b.onclick = () => { setOpen(false); act(); };
    list.append(b);
  };
  choice(flag.hide ? "Unhide this event" : "Hide this event", () => setFlag(e.id, { hide: !flag.hide }));
  if (series) choice(seriesOff ? "Unhide this series" : `Hide this series (${series.label.toLowerCase()})`,
    () => toggleHidden("series", key));
  choice(venueOff ? `Unhide all from ${venue}` : `Hide all from ${venue}`, () => toggleHidden("venue", venue));
  menu.append(toggle, list);
  return menu;
}

// Close an open Hide menu when tapping elsewhere.
document.addEventListener("click", (event) => {
  for (const m of document.querySelectorAll(".hide-menu")) if (!m.contains(event.target)) m.close();
});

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

// ---------------------------------------------------------- suggestions

const PLAIN = new Set(("the a an and at with w vs live music night show presents present tour trivia comedy " +
  "comedian special edition tickets party jazz band open mic karaoke dance the of in on for from " +
  "brewing brewery company bar pub tavern restaurant kitchen club cafe lounge hall theatre theater boston " +
  "cambridge somerville").split(" "));
// Words that say who or what it is: not filler, not the venue's own name.
const keyWords = (e) => {
  const venue = new Set(venueName(e).toLowerCase().match(/[a-z0-9']+/g) || []);
  return (e.title.toLowerCase().match(/[a-z0-9']{4,}/g) || []).filter((w) => !PLAIN.has(w) && !venue.has(w));
};

// Score upcoming events against what you've starred and gone to.
function suggest() {
  state.reasons = new Map();
  const liked = [];
  for (const [id, flag] of Object.entries(state.flags)) {
    if (!(flag.star || flag.going)) continue;
    const e = state.events.find((x) => x.id === id) || (flag.event && { id, ...flag.event });
    if (e) liked.push(e);
  }
  const likedIds = new Set(liked.map((e) => e.id));
  // Favorite series count like a star on one of their dates.
  for (const key of state.favSeries) {
    const e = state.events.find((x) => seriesKey(x) === key);
    if (e && !liked.some((x) => seriesKey(x) === key)) liked.push(e);
  }
  const bySeries = new Map(liked.map((e) => [seriesKey(e), e]));
  const byVenue = new Map();
  const byCategory = new Map();
  for (const e of liked) {
    byVenue.set(venueName(e), (byVenue.get(venueName(e)) || 0) + 1);
    byCategory.set(e.category_name, (byCategory.get(e.category_name) || 0) + 1);
  }
  // A shared word only counts if few different shows use it (a name, not "secret").
  const spread = new Map();
  for (const key of new Set(state.events.map(seriesKey))) {
    const e = state.events.find((x) => seriesKey(x) === key);
    for (const w of new Set(keyWords(e))) spread.set(w, (spread.get(w) || 0) + 1);
  }
  const rare = (w) => (spread.get(w) || 0) <= 3;
  const likedWords = liked.map((e) => [e, new Set(keyWords(e).filter(rare))]);
  // What you've hidden (events and series; whole venues are simply left out).
  const hiddenOnes = [];
  for (const [id, flag] of Object.entries(state.flags)) {
    const e = flag.hide && state.events.find((x) => x.id === id);
    if (e) hiddenOnes.push(e);
  }
  for (const key of state.hiddenSeries) {
    const e = state.events.find((x) => seriesKey(x) === key);
    if (e) hiddenOnes.push(e);
  }
  // Performers at favorite venues: a name that also turns up somewhere else.
  const favVenueWords = state.events.filter((e) => state.favVenues.has(venueName(e)))
    .map((e) => [e, new Set(keyWords(e).filter(rare))]).filter(([, set]) => set.size);
  const hiddenWords = hiddenOnes.map((e) => new Set(keyWords(e).filter(rare)));
  const hiddenCategory = new Map();
  for (const e of hiddenOnes) hiddenCategory.set(e.category_name, (hiddenCategory.get(e.category_name) || 0) + 1);
  const alike = (words, set) => {
    const shared = words.filter((w) => set.has(w)).length;
    return shared >= 2 || (shared > 0 && (shared === words.length || shared === set.size));
  };
  for (const e of state.events) {
    const flag = state.flags[e.id] || {};
    // Favorites have their own tab; For you is for finding other things.
    if (likedIds.has(e.id) || flag.star || flag.going || isHidden(e) || isFavorite(e)) continue;
    let score = 0;
    const why = [];
    const same = bySeries.get(seriesKey(e));
    const words = [...new Set(keyWords(e).filter(rare))];
    if (same) { score += 5; why.push(`Another date of ${same.title}`); }
    else {
      // Alike: two uncommon words in common (a full name), or one title's key words all in the other.
      const like = words.length && likedWords.find(([, set]) => alike(words, set));
      if (like) { score += 4; why.push(`Like ${like[0].title}`); }
    }
    const visits = byVenue.get(venueName(e)) || 0;
    // One star at a big club isn't a taste for the club; two or more is.
    if (visits >= 2 && !same) { score += 3; why.push(`At ${venueName(e)}, where you've starred ${visits} shows`); }
    else if (visits === 1 && !same) score += 1;
    const regular = !same && words.length && favVenueWords.find(([, set]) => alike(words, set));
    if (regular) { score += 3; why.push(`${regular[0].title} at ${venueName(regular[0])}, a favorite venue`); }
    score += 2 * (byCategory.get(e.category_name) || 0) / (liked.length || 1);
    // Pushed down: like something you hid, or a category you hide a lot.
    if (words.length && hiddenWords.some((set) => alike(words, set))) score -= 4;
    score -= Math.min(2, (hiddenCategory.get(e.category_name) || 0) / 3);
    const away = distance(e);
    if (away !== null && away <= 1.5) score += 1;
    if (score >= 3 && why.length) state.reasons.set(e.id, why.slice(0, 2).join(" · "));
  }
}

// ------------------------------------------------------------ venues index

// Every venue, by event type, with a coverage grid (type x city) to spot gaps.
function renderVenues(items) {
  const order = Object.keys(state.categoryInfo);
  for (const e of items) if (!order.includes(e.category)) order.push(e.category);
  const label = (key) => state.categoryInfo[key]?.name || items.find((e) => e.category === key)?.category_name || key;
  const byCat = new Map(order.map((k) => [k, new Map()]));
  for (const e of items) {
    const name = venueName(e);
    const venues = byCat.get(e.category);
    const v = venues.get(name) || { name, events: [], sources: new Set(), city: e.city, hood: e.neighborhood };
    v.events.push(e); v.sources.add(e.source);
    v.city ||= e.city; v.hood ||= e.neighborhood;
    venues.set(name, v);
  }
  const cityCount = new Map();
  for (const e of items) if (e.city) cityCount.set(e.city, (cityCount.get(e.city) || 0) + 1);
  const cities = [...cityCount.keys()].sort((a, b) => cityCount.get(b) - cityCount.get(a)).slice(0, 6);
  const other = (city) => !cities.includes(city);

  const grid = el("table", "coverage");
  const head = el("tr", "");
  head.append(el("th", "", "Venues"), ...cities.map((c) => el("th", "", c)), el("th", "", "Other"), el("th", "", "Total"));
  grid.append(head);
  for (const key of order) {
    const venues = [...byCat.get(key).values()];
    const tr = el("tr", "");
    tr.style.setProperty("--cat", colorOf(key));
    const name = el("th", "cov-cat", label(key));
    tr.append(name);
    for (const col of [...cities, null]) {
      const n = venues.filter((v) => (col ? v.city === col : other(v.city))).length;
      tr.append(el("td", n ? "" : "gap", n ? String(n) : "–"));
    }
    tr.append(el("td", "total", String(venues.length)));
    grid.append(tr);
  }
  const intro = el("section", "venues-intro");
  intro.append(el("p", "venues-note", "Venues with upcoming events, by type. Empty cells are possible gaps; filters above still apply. Pick a venue to see its events."),
    grid);

  const sections = order.filter((k) => byCat.get(k).size).map((key) => {
    const venues = [...byCat.get(key).values()].sort((a, b) => b.events.length - a.events.length || a.name.localeCompare(b.name));
    const section = el("section", "venue-group");
    section.style.setProperty("--cat", colorOf(key));
    const h = el("h2", "venue-head");
    h.append(el("span", "tag", label(key)), el("span", "venue-count", `${venues.length} venue${venues.length === 1 ? "" : "s"}`));
    const list = el("div", "venue-list");
    for (const v of venues) {
      const next = v.events.map(firstDay).sort()[0];
      const item = el("div", "venue-item" + (state.hiddenVenues.has(v.name) ? " hidden-event" : ""));
      item.setAttribute("role", "button"); item.tabIndex = 0;
      item.onkeydown = (event) => { if (event.key === "Enter") showVenue(v.name); };
      const main = el("span", "venue-main");
      const on = state.favVenues.has(v.name);
      const heart = el("button", "icon fav-toggle" + (on ? " on" : ""), on ? "♥" : "♡");
      heart.type = "button";
      heart.title = on ? `Unfavorite ${v.name}` : `Favorite ${v.name}`;
      heart.setAttribute("aria-label", heart.title);
      heart.onclick = (event) => { event.stopPropagation(); toggleFavorite("venue", v.name); };
      main.append(heart, el("span", "venue-name", v.name), el("span", "venue-area", [v.hood, v.city].filter(Boolean).join(", ")));
      const facts = el("span", "venue-facts",
        `${v.events.length} event${v.events.length === 1 ? "" : "s"} · next ${shortDay(next)}`);
      const series = new Set(v.events.map(seriesKey).filter((k) => state.series.get(k)?.weekly));
      if (series.size) facts.append(el("span", "repeat", " ↻ weekly"));
      if (state.hiddenVenues.has(v.name)) facts.append(el("span", "badge", "hidden"));
      item.append(main, facts, el("span", "venue-source", [...v.sources].join(", ")));
      item.onclick = () => showVenue(v.name);
      list.append(item);
    }
    section.append(h, list);
    return section;
  });
  $("list").replaceChildren(intro, ...sections);
  setStatus(items.length ? "" : "No venues match these filters.");
}

function shortDay(day) {
  return new Date(day + "T12:00:00").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

function showVenue(name) {
  state.search = name;
  $("search").value = name;
  state.view = "upcoming";
  for (const b of $("views").children) b.classList.toggle("on", b.dataset.view === "upcoming");
  render();
  window.scrollTo(0, 0);
}

function render() {
  if (state.view === "foryou") suggest();
  const items = visible();
  if (state.view === "venues") { renderVenues(items); return; }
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
  const empty = {
    new: "Nothing new this week.", starred: "No starred events yet.", history: "Nothing marked as going yet.",
    foryou: "Star or favorite a few things (or mark them going) and suggestions will show up here.",
    favorites: "No favorites yet. Use ⋯ → Favorite on an event, or ♡ next to a venue in the Venues tab.",
  };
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
$("nextOnly").checked = state.nextOnly;
$("nextOnly").onchange = (event) => {
  state.nextOnly = event.target.checked;
  localStorage.setItem("nextOnly", state.nextOnly ? "1" : "0");
  render();
};
$("distance").onchange = (event) => { state.maxMiles = Number(event.target.value) || 0; render(); };
$("dateFilter").onchange = (event) => {
  state.date = event.target.value;
  $("dateRange").hidden = state.date !== "custom";
  if (state.date === "custom" && !$("dateFrom").value) {
    $("dateFrom").value = state.dateFrom = today();
    $("dateTo").value = state.dateTo = addDays(today(), 6);
  }
  render();
};
$("dateFrom").onchange = (event) => { state.dateFrom = event.target.value; render(); };
$("dateTo").onchange = (event) => { state.dateTo = event.target.value; render(); };
$("timeFilter").onchange = (event) => {
  state.time = event.target.value;
  $("timeRange").hidden = state.time !== "custom";
  render();
};
const clock = (value) => { const [h, m] = value.split(":").map(Number); return h * 60 + m; };
$("timeFrom").onchange = (event) => { if (event.target.value) { state.timeFrom = clock(event.target.value); render(); } };
$("timeTo").onchange = (event) => { if (event.target.value) { state.timeTo = clock(event.target.value); render(); } };
$("areaFilter").onchange = (event) => { state.area = event.target.value; render(); };
async function savePrefs(change, message) {
  try {
    applySettings(await send("/api/profile", "PUT", change));
    $("settingsMessage").textContent = message || "Saved.";
  } catch (error) { $("settingsMessage").textContent = error.message; }
}
$("prefEmails").onchange = (event) => savePrefs({ emails: event.target.checked });
$("feedCopy").onclick = async () => {
  try { await navigator.clipboard.writeText(location.origin + state.feed); $("settingsMessage").textContent = "Link copied."; }
  catch (_) { prompt("Copy this link:", location.origin + state.feed); }
};
$("feedReset").onclick = () => {
  if (confirm("Make a new link? The old one stops working, so calendars using it need the new one.")) {
    savePrefs({ new_feed_link: true }, "New link made. Subscribe again with it.");
  }
};
$("signOut").onclick = () => {
  saveToken(null);
  window.google?.accounts?.id?.disableAutoSelect();
  location.reload();
};

async function loadHealth() {
  try {
    const { sources } = await send("/api/health", "GET");
    $("healthList").replaceChildren(...sources.map((src) => {
      const li = el("li", "health-" + src.status.replace(" ", "-"));
      const last = src.last_ok ? new Date(src.last_ok).toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "never";
      const left = el("span", "");
      left.append(el("strong", "", src.name), el("span", "muted",
        src.status === "ok" ? ` · ${src.count} events · ${last}${src.count ? "" : " (none right now)"}` : ` · ${src.status}${src.problem ? ": " + src.problem : ""}`));
      li.append(left);
      return li;
    }));
  } catch (error) { $("healthList").replaceChildren(el("li", "", error.message)); }
}

$("homeButton").onclick = () => {
  $("settingsMessage").textContent = "";
  loadHealth();
  $("homeInput").value = state.home ? state.home.address : "";
  $("homeMessage").textContent = state.home ? `Found as: ${state.home.matched}` : "";
  $("homeClear").hidden = !state.home;
  $("homeDialog").showModal();
};
$("homeForm").onsubmit = (event) => { event.preventDefault(); const a = $("homeInput").value.trim(); if (a) saveHome(a); };
$("homeClear").onclick = () => saveHome("");
$("homeCancel").onclick = () => $("homeDialog").close();
$("openSources").onclick = async () => {
  $("homeDialog").close();
  say("");
  $("sourcesDialog").showModal();
  try { await loadSources(); } catch (error) { say(error.message); }
};
$("sourcesDone").onclick = () => $("sourcesDialog").close();
$("checkForm").onsubmit = checkPage;
$("addSource").onclick = addChecked;
$("saveReminder").onclick = async () => {
  const found = sourcesState.checked || {};
  if (await saveReminder({ name: $("addName").value || found.name || "", url: found.url || $("checkUrl").value, note: $("checkNote").value })) {
    $("checkResult").hidden = true; $("checkUrl").value = "";
  }
};
$("weeklyForm").onsubmit = addWeekly;
$("reminderForm").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("reminderText").value.trim();
  if (text && await saveReminder({ note: text })) $("reminderText").value = "";
};
$("search").oninput = (event) => { state.search = event.target.value; render(); };
$("showHidden").onchange = (event) => { state.showHidden = event.target.checked; render(); };

trackHeader();
(async function start() {
  state.token = storedToken();
  const config = await (await fetch("/api/config")).json();
  state.dev = config.dev;
  $("signOut").hidden = config.dev;
  if (config.dev) { $("who").textContent = "local test mode"; return load(); }
  loadGoogle(config.client_id);
  if (state.token) load();
})();
