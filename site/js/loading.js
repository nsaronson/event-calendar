"use strict";
// Dates, calendar export, getting events and saving marks, and signing in.

// ---------------------------------------------------------------- dates

// Made once: making a formatter is slow, and every redraw asks for thousands of days.
const dayFormat = new Intl.DateTimeFormat("en-US", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit", weekday: "short" });
const parts = (date) => Object.fromEntries(dayFormat.formatToParts(date).map((p) => [p.type, p.value]));
const localDay = (date) => { const p = parts(date); return `${p.year}-${p.month}-${p.day}`; };
const today = () => localDay(new Date());
const addDays = (day, n) => {
  const d = new Date(day + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};
const weekday = (day) => new Date(day + "T12:00:00Z").getUTCDay(); // 0 = Sunday

const startDays = new Map(); // worked out once per start time: it's slow on a phone, and asked thousands of times
function firstDay(e) {
  if (e.all_day) return e.start.slice(0, 10);
  let day = startDays.get(e.start);
  if (!day) startDays.set(e.start, day = localDay(new Date(e.start)));
  return day;
}
function lastDay(e) { return e.all_day && e.end ? e.end.slice(0, 10) : firstDay(e); }
function onDay(e, day) { return firstDay(e) <= day && day <= lastDay(e); }

function weekendRange() {
  const t = today(), w = weekday(t);
  if (w === 5 || w === 6 || w === 0) return [t, addDays(t, w === 0 ? 0 : 7 - w)];
  const friday = addDays(t, 5 - w);
  return [friday, addDays(friday, 2)];
}

// A date with neither a time nor a last day: the source doesn't know when it starts.
const dayText = (e) => (e.end ? "All day" : "Check time");
const clockFormat = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: TZ }); // making one each time is slow
const timeText = (e) => e.all_day
  ? (e.end ? `Runs to ${new Date(e.end + "T12:00:00Z").toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })}` : dayText(e))
  : clockFormat.format(new Date(e.start));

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
    details: [e.about, e.details, e.url].filter(Boolean).join("\n"), location: e.venue, ctz: TZ,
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
    `LOCATION:${esc(e.venue)}`, `DESCRIPTION:${esc([e.about, e.details, e.url].filter(Boolean).join("\n"))}`,
    `URL:${e.url}`, "END:VEVENT", "END:VCALENDAR",
  ].join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/calendar" }));
  link.download = e.title.replace(/[^\w]+/g, "-").slice(0, 60) + ".ics";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

// --------------------------------------------------------------- API

// The events and settings were asked for at the top of index.html, before this file
// arrived. Each is used once, and what's personal only by whoever was signed in then;
// null if not, or if it failed.
async function askedEarly(path) {
  const { [path]: answer, token } = window.early || {};
  if (!answer) return null;
  delete window.early[path];
  return path !== "/api/mine" || token === state.token ? answer : null;
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json" };
  if (state.token && !path.startsWith("/api/public/")) headers.Authorization = `Bearer ${state.token}`;
  const response = (!options.method && await askedEarly(path)) || await fetch(path, { ...options, headers });
  if (response.status === 401) { signOut(); throw new Error("Please sign in again."); }
  if (!response.ok) throw new Error(`Something went wrong (${response.status}).`);
  return response.json();
}

// Everyone gets the same list. Signed in, what's yours is added to it; otherwise the
// personal features are hidden (.mine-only in venues.css, and signedIn() where things are drawn).
const signedIn = () => Boolean(state.token || state.dev);
const SHARED = "/api/public/events";
// The list was made earlier, so some of it may have ended. Same rule as is_upcoming in events.py.
const stillOn = (e) => (e.all_day ? lastDay(e) >= today() : new Date(e.start).getTime() > Date.now());
const byStart = (a, b) => (a.start < b.start ? -1 : a.start > b.start ? 1 : 0); // those at the same time stay in the order they came
async function everything(mine) {
  if (!mine) {
    const list = await api(SHARED);
    return { ...list, events: list.events.filter(stillOn) };
  }
  try {
    let [list, own] = await Promise.all([api(SHARED), api("/api/mine")]);
    // CloudFront or the browser may have kept an older list than the one there is now.
    if (list.version !== own.version) list = await api(`${SHARED}/${own.version}`);
    const events = list.events.filter(stillOn);
    // Ones their venue stopped listing, that you'd marked. Unless listed again since.
    const listed = new Set(own.unlisted.length ? events.map((e) => e.id) : []);
    return { ...list, ...own, events: [...events, ...own.unlisted.filter((e) => !listed.has(e.id))].sort(byStart) };
  } catch (error) {
    if (!signedIn()) throw error; // the sign-in had run out
    return api("/api/events"); // both in one, made from scratch
  }
}
let loads = 0;
async function load() {
  const turn = ++loads, mine = signedIn();
  setStatus("Loading…");
  try {
    const data = await everything(mine);
    if (turn !== loads) return; // signed in or out meanwhile; the newer load wins
    document.body.classList.toggle("guest", !mine);
    document.body.classList.toggle("admin", Boolean(data.admin));
    state.handKeys = new Set(data.hand || []);
    state.onceKeys = new Set(data.once || []);
    showAskCount(data.ask || 0);
    state.lists = data.lists || [];
    if (!mine && !["all", "venues", "suggest", "lists"].includes(state.tab)) await setTab("all");
    state.events = data.events; state.flags = data.flags || {};
    state.categoryInfo = data.categories || {};
    applySettings(data);
    findSeries();
    state.taste = tasteFor(tasteSignals()); // kept until the next visit, so a thumb never moves anything
    choice.days.clear();
    // Everything from the very first collection isn't "new"; only later arrivals are.
    state.sourceStarted = data.source_started || {};
    $("who").textContent = data.user || "";
    $("accountButton").textContent = (data.user || "?").slice(0, 1).toUpperCase();
    pruneAreas();
    render();
    await openPlace();
    if (mine) finishAsked();
    openShared();
    if (greet && !document.querySelector("dialog[open]")) showWelcome();
    greet = false;
  } catch (error) { if (turn === loads) setStatus(error.message); }
}

// Star, Going or Hide on some events: shown at once, undone where it can't be
// saved. The page is redrawn once for all of them, not once each.
const setFlag = (id, change) => setFlags([id], change);
async function setFlags(ids, change) {
  if (!ids.length) return;
  const saves = ids.map((id) => {
    const before = state.flags[id];
    // keeping it unhides it
    const mine = (change.star || change.going) && before?.hide ? { ...change, hide: false } : change;
    state.flags[id] = { ...(before || {}), ...mine };
    return { id, before, mine };
  });
  render();
  let problem = "";
  await Promise.all(saves.map(async ({ id, before, mine }) => {
    try {
      const data = await api(`/api/flags/${id}`, { method: "PUT", body: JSON.stringify(mine) });
      state.flags[id] = data.flag;
      if ("going" in mine) state.historyLoaded = false;
    } catch (error) {
      state.flags[id] = before;
      problem = error.message;
    }
  }));
  if (problem) { render(); setStatus(problem); }
}

// Hide one row (all its times that day) from the list, by × or by swiping. For
// something that repeats, the message also offers to hide every date; for a
// film, to hide it altogether. On the third day of the same show, that's the question.
const hideOffers = new Map(); // by show, how many days were hidden when this visit last asked
function hideRow(group) {
  const e = group[0], key = seriesKey(e), film = e.category === "film", ids = group.map((x) => x.id).filter((id) => !state.flags[id]?.hide);
  const back = () => setFlags(ids, { hide: false });
  const byKeyboard = document.activeElement?.matches("button:focus-visible");
  setFlags(ids, { hide: true });
  const show = tasteKey(e), asked = hideOffers.get(show) || 0;
  const days = daysToOffer(state.events.filter(sameShow(group)).map((x) => ({
    day: firstDay(x), now: ids.includes(x.id), hidden: Boolean(state.flags[x.id]?.hide) && !isKept(x),
    left: !isHidden(x) && !isKept(x) && x.status !== "gone" && !isOver(x),
  })), asked);
  const repeats = (state.series.get(key)?.count || 1) > group.length;
  const everyDate = days || ((film || repeats) && !hiddenWith(e)) ? () => {
    back();
    toggleHidden(film ? "film" : "series", film ? filmName(group) : key);
  } : null;
  const allWords = film ? "Hide at all theaters" : undefined;
  if (!days) { toast(e.title, back, undefined, everyDate, allWords); return; }
  hideOffers.set(show, days);
  toast("", () => { hideOffers.set(show, asked); back(); },
    `That's ${days} days of ${film ? filmParts(e.title).name : e.title.trim()} hidden. ${film ? "Hide it everywhere?" : "Hide the rest too?"}`,
    everyDate, allWords, undefined, true);
  // The row and its button are gone: Tab goes on to the answers. Not onto one, so a second Enter can't pick it.
  if (byKeyboard) $("toast").focus({ preventScroll: true });
}

// Whether something is the same show as a row's: the same film at any theater, or the same title and venue.
function sameShow(group) {
  const e = group[0], key = seriesKey(e);
  return e.category === "film" ? (x) => x.category === "film" && filmKey(x) === filmKey(e) && !group.some((y) => isRemake(x, y)) : (x) => seriesKey(x) === key;
}
const isOver = (e) => !e.all_day && new Date(e.start).getTime() < Date.now() - 30 * 60e3;

// Every time of a show that day that could be hidden; for a film, at any theater.
function sameDay(e) {
  const same = sameShow([e]);
  return state.events.filter((x) => firstDay(x) === firstDay(e) && same(x) && !isHidden(x) && !isKept(x) && !isOver(x));
}

// Undo Hide on a row's events. If something else hides them too, say so.
function unhideRow(group) {
  const ids = group.map((x) => x.id).filter((id) => state.flags[id]?.hide);
  setFlags(ids, { hide: false });
  const still = hiddenWith(group[0]);
  toast("", () => setFlags(ids, { hide: true }), still ? `Still off your lists: ${still.toLowerCase()}` : `Unhidden: ${group[0].title}`);
}

// Swipe a row left to hide it. Up and down still scrolls (touch-action in
// list.css), and the screen's edges are left to the browser's own Back swipe.
function swipeToHide(r, group) {
  let from = null, moved = 0, swiping = false;
  const label = el("span", "swipe-hide", "Hide");
  label.setAttribute("aria-hidden", "true");
  r.classList.add("can-swipe");
  r.append(label);
  const far = () => Math.min(130, r.offsetWidth * 0.33);
  const settle = () => {
    from = null; swiping = false;
    r.classList.remove("swiping", "far");
    r.style.translate = "";
  };
  r.addEventListener("pointerdown", (event) => {
    moved = 0;
    if (event.pointerType !== "touch" || !event.isPrimary || event.clientX < 24 || event.clientX > innerWidth - 24) return;
    from = { x: event.clientX, y: event.clientY };
  });
  r.addEventListener("pointermove", (event) => {
    if (!from || !event.isPrimary) return;
    const x = event.clientX - from.x, y = event.clientY - from.y;
    if (!swiping) {
      if (Math.abs(x) < 10 && Math.abs(y) < 10) return;
      if (x > 0 || Math.abs(y) > Math.abs(x)) { from = null; return; }
      swiping = true;
      r.setPointerCapture(event.pointerId);
      r.classList.add("swiping");
    }
    moved = Math.max(0, -x);
    r.style.translate = `${-moved}px`;
    r.classList.toggle("far", moved >= far());
  });
  r.addEventListener("pointercancel", settle);
  r.addEventListener("pointerup", () => {
    const hide = swiping && moved >= far();
    settle();
    if (hide) hideRow(group);
  });
  // A swipe isn't a tap.
  r.addEventListener("click", (event) => { if (moved) { moved = 0; event.stopPropagation(); event.preventDefault(); } }, true);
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

// Back to what anyone can see.
function signOut() {
  saveToken(null);
  Object.assign(state, { history: [], historyLoaded: false, showHidden: false, maxMiles: 0 });
  for (const kept of Object.values(tabFilters)) Object.assign(kept, { showHidden: false, maxMiles: 0 });
  $("detail").close();
  load();
}

let googleReady = false;
function googleButton(box) {
  if (googleReady) google.accounts.id.renderButton(box, { theme: "outline", size: "large", shape: "pill" });
  return box;
}
function signinMessage(text) { listNews(text); $("signinMessage").textContent = text; $("signinMessage").hidden = !text; }

function loadGoogle(clientId) {
  const script = document.createElement("script");
  script.src = "https://accounts.google.com/gsi/client";
  script.async = true;
  script.onload = () => {
    google.accounts.id.initialize({
      client_id: clientId, 
      callback: async (answer) => {
        signinMessage("");
        try { await exchange(answer.credential); closeMenus(); load(); }
        catch (error) { signinMessage(error.message); }
      },
    });
    googleReady = true;
    googleButton($("gbutton"));
    if (state.tab === "lists") redrawLists();
  };
  document.head.append(script);
}
