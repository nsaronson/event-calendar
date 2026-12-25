"use strict";
// Go Do Smth: browse events, keep stars/hides/going, add events to your calendar.

const TZ = "America/New_York";
// New: found in the past week, but not in the batch that came when its source was added.
const isNew = (e) => Boolean(e.first_seen) && e.first_seen >= addDays(today(), -7)
  && e.first_seen > (state.sourceStarted[e.source] || "");
// Names that differ only in capitals, accents, punctuation or spacing are the
// same venue or show ("Trivia Night!" = "trivia night"). Same rule as name_key
// in social_calendar/flags.py.
const nameKeys = new Map(); // worked out once per name
function nameKey(name) {
  let key = nameKeys.get(name);
  if (key === undefined) {
    key = name.normalize("NFKD").toLowerCase().replace(/&/g, "and").replace(/[^\p{L}\p{N}|]/gu, "") || name.trim().toLowerCase();
    nameKeys.set(name, key);
  }
  return key;
}
class NameSet {
  constructor(names = []) { this.names = new Map(); for (const n of names) this.add(n); }
  has(name) { return this.names.has(nameKey(name)); }
  add(name) { if (!this.has(name)) this.names.set(nameKey(name), name); }
  delete(name) { this.names.delete(nameKey(name)); }
  [Symbol.iterator]() { return this.names.values(); }
}
// The Time slider runs from 8 AM to midnight, in minutes.
const DAY_START = 480, DAY_END = 1440;
const FILTERS = "filters-2"; // where this tab keeps its filters (see rememberFilters)
const state = {
  lists: [], sourceStarted: {}, token: null, open: new Set(), events: [], flags: {}, history: [],
  tab: "all", display: "list", search: "", venue: "", // venue: one picked under Somewhere, or from its link
  categories: new Set(), notCategories: new Set(), showHidden: false,
  expanded: new Set(), detail: null, historyLoaded: false, mineShowsPast: false,
  home: null, maxMiles: 0,
  date: "upcoming", dateFrom: "", dateTo: "", timeFrom: DAY_START, timeTo: DAY_END, // All opens on the next 14 days
  openFolds: new Set(), closedParts: new Set(), closedDays: new Set(), closedBlocks: new Set(), longWeek: false, laterWeekly: false,
  areas: new Set(), notAreas: new Set(), // "city|Cambridge" or "hood|Cambridge|Inman Square"
  coverageOpen: false, // Somewhere's table of venues by type and area
  venuesBy: localStorage.getItem("venuesBy") === "area" ? "area" : "type", openCities: new Set(),
  venuesSort: localStorage.getItem("venuesSort") || "most", // or "name", "next", "fav"
  prefs: "venues", venueSearch: "", venueType: "", venueArea: "", // the Somewhere tab, apart from the filters
  hiddenVenues: new NameSet(), hiddenSeries: new NameSet(), hiddenFilms: new NameSet(), series: new Map(), dates: new Map(), films: new Map(),
  favVenues: new NameSet(), favSeries: new NameSet(), favOnly: new NameSet(), // favOnly: categories shown only from favorites
  moreOf: new NameSet(), lessOf: new NameSet(), // categories each day opens with more of, or less; never in both
  hiddenSearch: "", openHidden: new Set(), // days whose Hidden part is open
  taste: tasteFor([]), categoryInfo: {}, reasons: new Map(), feed: "", emails: true, dev: false,
  nextOnly: localStorage.getItem("nextOnly") !== "0", // on unless you turned it off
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

const milesText = (d) => `${d < 10 ? d.toFixed(1) : Math.round(d)} mi`;

function directionsLink(e) {
  const query = { api: "1", destination: e.venue, travelmode: "transit" };
  if (state.home) query.origin = state.home.address;
  return "https://www.google.com/maps/dir/?" + new URLSearchParams(query);
}

function showHome() {
  if (!state.home) state.maxMiles = 0;
}

let lastSaved = {}; // the settings as the server last sent them
function applySettings(data) {
  lastSaved = data;
  state.home = data.home || null;
  if (data.feed) state.feed = data.feed;
  if ("emails" in data) state.emails = data.emails;
  $("prefEmails").checked = state.emails;
  $("emailPrefs").hidden = !data.can_email;
  const feedUrl = location.origin + state.feed;
  $("feedGoogle").href = "https://calendar.google.com/calendar/r?cid=" + encodeURIComponent(feedUrl.replace(/^https?:/, "webcal:"));
  state.hiddenVenues = new NameSet(data.hidden_venues);
  state.hiddenSeries = new NameSet(data.hidden_series);
  state.hiddenFilms = new NameSet(data.hidden_films);
  state.favVenues = new NameSet(data.fav_venues);
  state.favSeries = new NameSet(data.fav_series);
  state.favOnly = new NameSet(data.fav_only);
  state.moreOf = new NameSet(data.more_of);
  state.lessOf = new NameSet(data.less_of);
  showHome();
}

// Favorite or hide a whole venue, series or film. Only the one change is sent, so
// another open tab can't undo it. Saves go one after another; the server's
// answer is shown once the last one is in.
let saving = Promise.resolve(), savesLeft = 0;
function toggleName(field, listName, name) {
  const removing = state[field].has(name);
  removing ? state[field].delete(name) : state[field].add(name);
  return saveChange({ [removing ? "remove" : "add"]: { [listName]: name } },
    () => { removing ? state[field].add(name) : state[field].delete(name); });
}
function saveChange(change, putBack) {
  renderInPlace();
  savesLeft++;
  saving = saving.then(async () => {
    let problem = "", settings = null;
    try {
      settings = await send("/api/profile", "PUT", change);
      lastSaved = settings;
    } catch (error) {
      problem = error.message;
      putBack();
    }
    savesLeft--;
    if (settings && !savesLeft) applySettings(settings);
    renderInPlace();
    if (problem) { toast(); setStatus(`Not saved: ${problem}`); }
  });
  return saving;
}
const HIDDEN = { venue: ["hiddenVenues", "hidden_venues"], series: ["hiddenSeries", "hidden_series"], film: ["hiddenFilms", "hidden_films"] };
function toggleHidden(kind, name, quiet = false) {
  const [field, listName] = HIDDEN[kind];
  const hiding = !state[field].has(name);
  toggleName(field, listName, name);
  if (quiet) { toast(); return; }
  toast("", () => { if (state[field].has(name) === hiding) toggleHidden(kind, name, true); }, `${hiding ? "Hidden" : "Unhidden"}: ${name.split("|")[0]}${kind === "film" ? ", at all theaters" : ""}`);
}
// "Only from favorites" for a category: everything else in it is hidden.
function toggleFavOnly(key, quiet = false) {
  const on = !state.favOnly.has(key);
  toggleName("favOnly", "fav_only", key);
  if (quiet) { toast(); return; }
  toast("", () => { if (state.favOnly.has(key) === on) toggleFavOnly(key, true); }, `${categoryName(key)}: ${on ? "only from your favorites" : "shown from everywhere"}`);
}

// More or Less of a category, or Balanced (neither): how much of it each day opens with.
const balanceOf = (key) => (state.moreOf.has(key) ? "more" : state.lessOf.has(key) ? "less" : "balanced");
function showBalance(key, to) {
  state.moreOf.delete(key); state.lessOf.delete(key);
  if (to !== "balanced") state[`${to}Of`].add(key);
}
function setBalance(key, to, quiet = false) {
  const from = balanceOf(key);
  if (to === from) return;
  showBalance(key, to);
  // The server takes it out of the other list in the same save. If this can't be
  // saved, go back to what is: an earlier choice may not have been saved either.
  const has = (names) => new NameSet(names).has(key);
  saveChange(to === "balanced" ? { remove: { more_of: key, less_of: key } } : { add: { [`${to}_of`]: key } },
    () => showBalance(key, has(lastSaved.more_of) ? "more" : has(lastSaved.less_of) ? "less" : "balanced"));
  if (quiet) { toast(); return; }
  toast("", () => { if (balanceOf(key) === to) setBalance(key, from, true); },
    to === "balanced" ? `${categoryName(key)} is back to balanced` : `Each day opens with ${to} ${categoryName(key)}`);
}
// Less, Balanced, More.
function balanceChoice(key) {
  const box = el("div", "mini-seg balance-seg");
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", `How much ${categoryName(key)} each day opens with`);
  box.append(...["Less", "Balanced", "More"].map((word) => {
    const to = word.toLowerCase(), on = balanceOf(key) === to, b = el("button", on ? "on" : "", word);
    b.type = "button";
    b.dataset.balance = `${key}|${to}`;
    b.setAttribute("aria-pressed", String(on));
    b.onclick = () => setBalance(key, to);
    return b;
  }));
  return box;
}
// Drawing the page again replaces these buttons, so the keyboard goes back to the
// same one; or, once its line under Somewhere is gone, to that section's heading.
function renderInPlace() {
  const at = document.activeElement?.dataset.balance;
  render();
  if (at) (document.querySelector(`[data-balance="${CSS.escape(at)}"]`) || document.querySelector('[data-balance="head"]'))?.focus({ preventScroll: true });
}

// "Hidden: …" with Undo, for a few seconds, and maybe one more button. With no name, it goes away.
// An `offer` asks something: its other button is the main one, and it stays longer, as long as
// you're pointing at it or have tabbed into it.
let toastTimer = 0;
const tell = (text) => toast("", null, text); // the same box, for anything else
function toast(name, undo, text = name && `Hidden: ${name}`, everyDate = null, allWords = "Hide every date", undoWords = "Undo", offer = false) {
  const box = $("toast");
  clearTimeout(toastTimer);
  box.hidden = !text;
  if (!text) return;
  box.classList.toggle("offer", offer);
  $("toastText").textContent = text;
  $("toastUndo").hidden = !undo;
  $("toastUndo").textContent = undoWords;
  $("toastUndo").onclick = () => { toast(); undo(); };
  $("toastAll").hidden = !everyDate;
  $("toastAll").textContent = allWords;
  $("toastAll").onclick = () => { toast(); everyDate(); };
  // While details are open, only what's inside them can be seen and tapped.
  ($("detail").open ? $("detail") : document.body).append(box);
  const leave = () => { if (offer && box.matches(":hover, :focus-within")) toastTimer = setTimeout(leave, 3000); else toast(); };
  toastTimer = setTimeout(leave, offer ? 20000 : 8000);
}
const toggleFavorite = (kind, name) =>
  (kind === "venue" ? toggleName("favVenues", "fav_venues", name) : toggleName("favSeries", "fav_series", name));

// Favorites: only the venues and series you favorited yourself.
function favoriteWhy(e) {
  if (state.favSeries.has(seriesKey(e))) return "series";
  if (state.favVenues.has(venueName(e))) return "venue";
  return "";
}
const isFavorite = (e) => Boolean(favoriteWhy(e));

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

const sourcesState = { checked: null, categories: [], hand: null, once: [], inbox: [] };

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
  sourcesState.hand = data.hand;
  sourcesState.once = data.once;
  sourcesState.inbox = data.inbox || [];
  showInbox();
  showHand();
  for (const select of document.querySelectorAll(".category-select")) {
    const keep = select.value;
    select.replaceChildren(...[...new Set(data.categories.map((c) => c.group))].map((name) => {
      const group = el("optgroup");
      group.label = name;
      group.append(...data.categories.filter((c) => c.group === name).map((c) => { const o = el("option", "", c.name); o.value = c.key; return o; }));
      return group;
    }));
    select.value = keep || (data.categories.some((c) => c.key === "other") ? "other" : data.categories[0]?.key);
  }
  dash.added = data.sources;
  if (dash.sources.length) showHealth();
  $("reminderCount").textContent = data.reminders.length || "";
  // Ones waiting on you come first.
  const needsYou = (r) => /needs you/i.test(r.note || "");
  $("reminderList").replaceChildren(...[...data.reminders].sort((a, b) => needsYou(b) - needsYou(a)).map((r) => {
    const li = el("li"), text = el("div", "dash-main");
    const title = el("strong", "", r.name || (r.url ? "" : r.note));
    if (needsYou(r)) title.append(el("span", "dash-tag", "Needs you"));
    if (title.childNodes.length) text.append(title);
    if (r.note && r.name) text.append(el("span", "muted", r.note));
    else if (r.note && r.url) text.append(el("span", "muted", r.note));
    if (/^https?:/.test(r.url)) {
      const a = el("a", "", r.url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""));
      a.href = r.url; a.target = "_blank"; a.rel = "noopener";
      text.append(a);
    }
    li.append(text, removeButton(r.id));
    return li;
  }));
  $("reminderNone").hidden = data.reminders.length > 0;
}

function removeButton(id, question) {
  const b = el("button", "dash-remove", "Remove");
  b.type = "button";
  b.onclick = async () => {
    if (question && !confirm(question)) return;
    try { await send(`/api/sources/${id}`, "DELETE"); await loadSources(); if (id.startsWith("source:")) await Promise.all([load(), loadAdmin()]); }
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
      ? `Found ${found.count} upcoming event${found.count === 1 ? "" : "s"}${found.via ? ` ${found.via}` : ""}. For example:`
      : `Can't add this automatically: ${found.reason}.`;
    $("checkSample").replaceChildren(...(found.sample || []).map((x) =>
      el("li", "", `${x.title} · ${new Date(x.start).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: TZ })}`)));
    $("checkWarning").textContent = found.warning || "";
    $("checkWarning").hidden = !found.warning;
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
      url: found.url, name: $("addName").value, venue: $("addVenue").value, category: $("addCategory").value,
    });
    say(data.error ? `Added, but the first collection failed (${data.error}); it'll retry tomorrow morning.`
      : data.later ? "Added. The site is slow to read, so its events will appear after tomorrow morning's update."
      : `Added. ${data.collected} event${data.collected === 1 ? " is" : "s are"} now in your list.`);
    $("checkResult").hidden = true; $("checkUrl").value = "";
    await Promise.all([loadSources(), load()]); await loadAdmin();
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

// Weekly events typed in by hand, here or in config.toml (owner only).
const DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const capital = (word) => word[0].toUpperCase() + word.slice(1);
const clockText = (clock) => new Date(`2000-01-01T${clock}`).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
const hand = { key: "", skips: [], before: "" };

function handWhen(h) {
  const nth = ["", "First ", "Second ", "Third ", "Fourth "][h.week_of_month || 0];
  return DAY_NAMES.filter((d) => d in h.days).map((d) =>
    `${nth}${nth ? capital(d) : `${capital(d)}s`}${h.days[d] ? ` ${clockText(h.days[d])}` : ""}`).join(", ");
}

function handRow(h) {
  const untimed = Object.values(h.days).some((clock) => !clock);
  return { name: h.title, category: h.category, undoWord: h.off ? "Put back" : "Edit",
    undo: h.off ? () => putBack(h) : () => openHand(h),
    open: h.off ? null : () => openHand(h),
    facts: [handWhen(h), h.venue.split(",")[0], untimed && !h.off ? "No time set, so it isn't shown" : "",
      h.until && h.until < today() ? `Ended ${shortDate(h.until)}` : "", h.edited && h.built_in ? "Edited" : ""].filter(Boolean).join(" · ") };
}

function handLists() {
  const add = el("button", "small-button", "+ Add an event");
  add.type = "button";
  add.onclick = openPost;
  const line = el("p", "hand-add");
  line.append(add);
  const all = sourcesState.hand;
  if (!all) return [line, el("p", "block-empty", "Loading…")];
  const off = all.filter((h) => h.off);
  return [
    el("p", "dash-lead", "Events entered by hand. They don't update themselves, so correct them here when something changes."),
    line,
    choiceList("One-time events", "None coming up. Paste a post or fill one in with Add an event.", sourcesState.once.filter((o) => o.date >= today()).map((o) => ({
      name: o.title, category: o.category, undoWord: "Edit", undo: () => openOnce(o), open: () => openOnce(o),
      facts: [`${shortDay(o.date)}, ${clockText(o.time)}`, o.venue.split(",")[0]].join(" · ") })), "hand|once"),
    choiceList("Weekly events", "None yet.", all.filter((h) => !h.off).map(handRow), "hand|events"),
    ...(off.length ? [choiceList("Removed", "", off.map(handRow), "hand|removed")] : []),
  ];
}

function dayRow(day, clock) {
  const row = el("div", "hand-day"), pick = el("select"), time = el("input"), drop = el("button", "", "×");
  pick.append(...DAY_NAMES.map((d) => { const o = el("option", "", capital(d)); o.value = d; return o; }));
  pick.value = day; pick.setAttribute("aria-label", "Day");
  time.type = "time"; time.value = clock; time.setAttribute("aria-label", "Start time");
  drop.type = "button"; drop.setAttribute("aria-label", "Remove this day");
  drop.onclick = () => { row.remove(); showDayButtons(); };
  row.append(pick, time, drop);
  return row;
}
function showDayButtons() {
  const rows = [...$("hdDays").children];
  for (const row of rows) row.querySelector("button").hidden = rows.length < 2;
  $("hdAddDay").hidden = rows.length > 6;
}
function showSkips() {
  $("hdSkips").replaceChildren(...hand.skips.map((day) => {
    const b = el("button", "", `${shortDay(day)} ×`);
    b.type = "button";
    b.setAttribute("aria-label", `${shortDay(day)}: it is happening after all`);
    b.onclick = () => { hand.skips = hand.skips.filter((d) => d !== day); showSkips(); };
    return b;
  }));
}

function handValues() {
  return { type: "weekly", name: $("hdName").value.trim(), venue: $("hdVenue").value.trim(), url: $("hdUrl").value.trim(),
    category: $("hdCategory").value, details: $("hdDetails").value.trim(),
    week_of_month: $("hdWeeks").value, from: $("hdFrom").value, until: $("hdUntil").value, skip_dates: hand.skips,
    days: Object.fromEntries([...$("hdDays").children].map((row) => [row.querySelector("select").value, row.querySelector("input").value])) };
}
const handChanged = () => JSON.stringify(handValues()) !== hand.before;

// The form for one of them, or to add another, perhaps already filled in.
function openHand(existing, draft) {
  const h = existing || draft;
  if (!draft) post.drafts = [];
  hand.key = existing ? existing.key : "";
  hand.skips = [...((h && h.skip_dates) || [])];
  $("handTitle").textContent = existing ? "Edit weekly event" : "Add a weekly event";
  $("hdName").value = h ? h.title : "";
  $("hdDays").replaceChildren(...(h ? DAY_NAMES.filter((d) => d in h.days).map((d) => dayRow(d, h.days[d])) : [dayRow("monday", "")]));
  $("hdWeeks").value = (h && h.week_of_month) || "";
  $("hdVenue").value = h ? h.venue : "";
  $("hdUrl").value = h ? h.url : "";
  $("hdCategory").value = h ? h.category : "other";
  $("hdDetails").value = (h && h.details) || "";
  $("hdFrom").value = (h && h.from) || "";
  $("hdUntil").value = (h && h.until) || "";
  $("hdSkip").value = "";
  $("handSave").textContent = existing ? "Save" : "Add";
  $("handReset").hidden = !(h && h.edited && h.built_in);
  $("handRemove").hidden = !existing;
  $("handMessage").textContent = "";
  showDayButtons(); showSkips();
  hand.before = draft ? "" : JSON.stringify(handValues());
  $("handDialog").showModal();
}

// ------------------------------------------------ one-time events and posts

const post = { drafts: [], at: 0, id: "", handle: "", before: "", added: 0 };

function openPost() {
  $("postForm").reset();
  $("postMessage").textContent = "";
  $("postDialog").showModal();
  $("postText").focus();
}

// The iPhone shortcut opens the site as /#post=<the words in a screenshot>. What
// follows # never leaves the browser; it's kept in this tab until you're signed in.
function takeShared() {
  if (!location.hash.startsWith("#post=")) return false;
  let text = location.hash.slice(6);
  try { text = decodeURIComponent(text); } catch { /* it wasn't encoded */ }
  sessionStorage.setItem("shared", text.trim().slice(0, 6000) || " ");
  history.replaceState(null, "", location.pathname + location.search);
  return true;
}
function openShared() {
  const text = sessionStorage.getItem("shared");
  if (text === null) return;
  if (!signedIn()) {
    $("signinMessage").textContent = "Sign in to add the event from your screenshot.";
    $("signinMessage").hidden = false;
    if ($("signinButton").getAttribute("aria-expanded") !== "true") $("signinButton").click();
    return;
  }
  sessionStorage.removeItem("shared");
  if (!document.body.classList.contains("admin")) return;
  openPost();
  $("postText").value = text.trim();
  if (text.trim()) $("postForm").requestSubmit();
  else $("postMessage").textContent = "No words were found in that picture. Type or paste them here.";
}

async function readPost(event) {
  event.preventDefault();
  const text = $("postText").value.trim();
  if (!text) { $("postMessage").textContent = "Paste the post's text first."; return; }
  $("postRead").disabled = true;
  $("postMessage").textContent = "Reading…";
  try {
    const [{ drafts }] = await Promise.all([send("/api/posts", "POST", { text }), loadSources()]);
    const link = $("postUrl").value.trim();
    startDrafts(drafts.map((d) => ({ ...d, url: link || d.url })));
  } catch (error) { $("postMessage").textContent = error.message; }
  $("postRead").disabled = false;
}

// Go through what was found, one form at a time.
function startDrafts(drafts) {
  Object.assign(post, { drafts, at: 0, added: 0 });
  $("postDialog").close();
  showDraft();
}
function showDraft() {
  const d = post.drafts[post.at];
  if (!d) {
    if (post.added) finishAdding(`Added ${countText(post.added, "event")}`);
    return;
  }
  // A night that repeats goes to the weekly form, filled in the same way.
  if (d.weekly) {
    openHand(null, { title: d.title, days: { [d.weekly]: d.time }, venue: d.venue, url: d.url, category: d.category, details: d.details });
    $("handTitle").textContent = post.drafts.length > 1 ? `Weekly event (${post.at + 1} of ${post.drafts.length})` : "Add a weekly event";
    $("handMessage").textContent = ["The post says this happens every week.", ...d.check].join(" ");
    return;
  }
  openOnce(null, d);
}
const nextDraft = () => { post.at += 1; showDraft(); };

async function finishAdding(words) {
  const inDash = $("adminDialog").open;
  await Promise.all([loadSources(), load()]);
  if (inDash) await loadAdmin();
  (inDash ? say : tell)(words);
}

function onceValues() {
  return { title: $("onName").value.trim(), date: $("onDate").value, time: $("onTime").value, end: $("onEnd").value, venue: $("onVenue").value.trim(),
    category: $("onCategory").value, url: $("onUrl").value.trim(), details: $("onDetails").value.trim() };
}
const onceChanged = () => JSON.stringify(onceValues()) !== post.before;

// The form: an event already added (to edit), or a draft to check.
function openOnce(item, draft) {
  const x = item || draft || {}, many = !item && post.drafts.length > 1;
  Object.assign(post, { id: item ? item.id : "", handle: x.handle || "" });
  if (!draft) post.drafts = [];
  $("onceTitle").textContent = item ? "Edit event" : draft ? "Check the details" : "Add a one-time event";
  $("onceStep").textContent = many ? `${post.at + 1} of ${post.drafts.length}` : "";
  for (const [id, key] of [["onName", "title"], ["onDate", "date"], ["onTime", "time"], ["onEnd", "end"], ["onVenue", "venue"], ["onUrl", "url"], ["onDetails", "details"]]) $(id).value = x[key] || "";
  $("onCategory").value = x.category || "other";
  $("onDate").min = today();
  $("onceCheck").replaceChildren(...(x.check || []).map((line) => el("li", "", line)));
  $("onceCheck").hidden = !(x.check || []).length;
  const names = new Map();
  for (const e of state.events) if ((names.get(venueName(e)) || "").length < e.venue.length) names.set(venueName(e), e.venue);
  $("venueNames").replaceChildren(...[...names.values()].sort().map((v) => { const o = el("option"); o.value = v; return o; }));
  $("onceSave").textContent = item ? "Save" : many && post.at < post.drafts.length - 1 ? "Add and next" : "Add";
  $("onceSkip").hidden = !many;
  $("onceRemove").hidden = !item;
  $("onceMessage").textContent = "";
  showSame();
  post.before = draft ? "" : JSON.stringify(onceValues()); // a draft isn't saved yet, so always worth keeping
  if (!$("onceDialog").open) $("onceDialog").showModal();
  $("onceForm").parentElement.scrollTop = 0;
}

// What's already listed there that day, in case this is the same thing.
function showSame() {
  const { venue, date } = onceValues(), name = nameKey(venue.split(",")[0]);
  const mine = sourcesState.once.find((o) => o.id === post.id)?.event;
  const there = name && date ? state.events.filter((e) => e.id !== mine && e.status !== "gone" && firstDay(e) === date && nameKey(venueName(e)) === name) : [];
  $("onceSame").hidden = !there.length;
  $("onceSame").textContent = there.length ? `Already listed there that day: ${there.slice(0, 4).map((e) => `${e.title}${e.all_day ? "" : ` (${timeText(e)})`}`).join(", ")}.` : "";
}

async function saveOnce(path, method, body, words) {
  const buttons = $("onceForm").querySelectorAll(".buttons button");
  for (const b of buttons) b.disabled = true;
  $("onceMessage").textContent = "Saving…";
  try {
    const data = await send(path, method, body);
    if (data.error) throw new Error(`Saved, but it isn't showing yet (${data.error}).`);
    if (post.drafts.length) {
      post.added += 1;
      if (post.at >= post.drafts.length - 1 || post.drafts[post.at + 1].weekly) $("onceDialog").close();
      nextDraft();
    } else { $("onceDialog").close(); await finishAdding(words); }
  } catch (error) { $("onceMessage").textContent = error.message; }
  for (const b of buttons) b.disabled = false;
}

async function editByEvent(id) {
  try {
    await loadSources();
    const item = sourcesState.once.find((o) => o.event === id);
    if (item) { $("detail").close(); openOnce(item); }
  } catch (error) { setStatus(error.message); }
}

async function editByKey(key) {
  try {
    await loadSources();
    const h = sourcesState.hand.find((x) => x.key === key);
    if (h) { $("detail").close(); openHand(h); }
  } catch (error) { setStatus(error.message); }
}

// Save, remove or reset; then show the lists as they are now.
async function changeHand(path, method, body, done) {
  const buttons = $("handForm").querySelectorAll(".buttons button");
  for (const b of buttons) b.disabled = true;
  $("handMessage").textContent = "Saving…";
  try {
    const data = await send(path, method, body);
    $("handDialog").close();
    if (post.drafts.length > 1) { post.added += 1; nextDraft(); for (const b of buttons) b.disabled = false; return; }
    const inDash = $("adminDialog").open, words = inDash ? say : tell;
    await Promise.all([loadSources(), load()]);
    if (inDash) { await loadAdmin(); }
    words(data.error ? `Saved, but its dates couldn't be updated (${data.error}). The next daily update will try again.` : done(data));
  } catch (error) {
    if ($("handDialog").open) $("handMessage").textContent = error.message; else ($("adminDialog").open ? say : tell)(error.message);
  }
  for (const b of buttons) b.disabled = false;
}
const datesNow = (data) => (data.collected ? `${countText(data.collected, "date")} coming up` : "no dates coming up");
const putBack = (h) => changeHand(`/api/hand/${h.key}`, "PUT", { ...h, name: h.title }, (data) => `${h.title} is back: ${datesNow(data)}`);

function saveHand(event) {
  event.preventDefault();
  const values = handValues(), rows = $("hdDays").children.length;
  if (Object.keys(values.days).length < rows) { $("handMessage").textContent = "The same day is listed twice."; return; }
  if (Object.values(values.days).some((clock) => !clock)
    && !confirm("Without a start time it won't be shown on the site. Save it anyway?")) return;
  if (hand.key) changeHand(`/api/hand/${hand.key}`, "PUT", values, (data) => `Saved: ${datesNow(data)}`);
  else changeHand("/api/sources", "POST", values, (data) => `Added: ${datesNow(data)}`);
}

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
// personal features are hidden (.mine-only in style.css, and signedIn() where things are drawn).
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
// style.css), and the screen's edges are left to the browser's own Back swipe.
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

// ------------------------------------------------------- repeating events

const venueName = (e) => e.venue.split(",")[0].trim();
const seriesKey = (e) => `${e.title.trim()}|${venueName(e)}`;
const DAY = 86400e3;

// Theaters write the same film differently: "The Debut (2026)", "Dune: Part Three in 70mm".
const filmTitles = new Map(); // worked out once per title
function filmParts(title) {
  let parts = filmTitles.get(title);
  if (!parts) {
    const [, plain, format = ""] = title.trim().match(/^(.*?)(?:\s+(?:in|on)\s+(\d+\s?mm|IMAX|3-?D))?$/i);
    const [, name, year = ""] = plain.match(/^(.*?)(?:\s+\((\d{4})\))?$/);
    filmTitles.set(title, parts = { name, year, format });
  }
  return parts;
}

const filmKey = (e) => filmParts(e.title).name.toLowerCase().replace(/’/g, "'");
// Two years given: a remake, not the same film.
const isRemake = (a, b) => { const x = filmParts(a.title).year, y = filmParts(b.title).year; return Boolean(x && y && x !== y); };
const isChain = (e) => venueName(e).startsWith("AMC ");
// A big release is a film AMC has on any date, whatever you've hidden; the rest are independent
// or classic. No theater says which, but this divides what they list well.
const isBigRelease = (e) => filmListings(e).some(isChain);
// Every theater's listing of a film: one event for each, on any date.
const filmListings = (e) => (state.films.get(filmKey(e)) || []).filter((x) => !isRemake(e, x));
// What a film is saved as when it's hidden: its name, with the year if a theater gives one.
function filmName(group) {
  const year = group.map((e) => filmParts(e.title).year).find(Boolean);
  return filmParts(group[0].title).name + (year ? ` (${year})` : "");
}
// The hidden film an event is a showing of, as it was saved: any theater, date or
// format, but not a remake.
function hiddenFilm(e) {
  if (e.category !== "film") return undefined;
  const { name, year } = filmParts(e.title), key = nameKey(name);
  for (const saved of state.hiddenFilms) {
    const film = filmParts(saved);
    if (nameKey(film.name) === key && (!year || !film.year || year === film.year)) return saved;
  }
  return undefined;
}
// Whether the list has one row for a film at several theaters.
const joinsFilms = () => state.tab === "all" && nearDates();

// Every time of a row's show that day, for its details: the filters choose which
// rows are listed, not which times you can pick once you've opened one.
function allTimes(group) {
  const e = group[0];
  if (e.all_day) return group;
  const keys = new Set(group.map(seriesKey)), film = joinsFilms() && e.category === "film";
  return state.events.filter((x) => group.includes(x) || (!x.all_day && firstDay(x) === firstDay(e)
    && (keys.has(seriesKey(x)) || (film && x.category === "film" && filmKey(x) === filmKey(e) && !group.some((y) => isRemake(x, y))))
    && x.status !== "gone" && !isHidden(x) && new Date(x.start).getTime() >= Date.now() - 30 * 60e3))
    .sort((a, b) => a.start.localeCompare(b.start));
}
// A row's details, starting on the first time it shows.
function openRow(group) {
  const all = allTimes(group);
  openDetail(all.map((x) => x.id), all.indexOf(group[0]));
}

// A film's times that day as one line per theater (and per format, like 70mm),
// earliest first. Just one line for anything that isn't a shared film row.
function theaterLines(group) {
  if (group[0].category !== "film" || group.every((e) => seriesKey(e) === seriesKey(group[0]))) return [group];
  const lines = new Map();
  for (const e of group) {
    const key = seriesKey(e);
    if (!lines.has(key)) lines.set(key, []);
    lines.get(key).push(e);
  }
  // By time, though a row leads with the showing that was picked.
  return [...lines.values()].map((line) => line.sort((a, b) => startMinutes(a) - startMinutes(b)));
}

// "Coolidge Corner Theatre, 70mm"
const theaterName = (e) => [venueName(e), filmParts(e.title).format].filter(Boolean).join(", ");

// Same title at the same venue more than once is a series. Weekly if every
// date is the same weekday and time, a whole number of weeks apart.
function findSeries() {
  const groups = new Map();
  for (const e of state.events) {
    const key = seriesKey(e);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(e);
  }
  state.series = new Map(); state.dates = new Map(); state.films = new Map();
  for (const [key, list] of groups) {
    state.dates.set(key, [...new Set(list.map(firstDay))].sort());
    if (list[0].category === "film") {
      const film = filmKey(list[0]);
      if (!state.films.has(film)) state.films.set(film, []);
      state.films.get(film).push(list[0]);
    }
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

const EVENING = 17 * 60; // 5 PM
// The row at the top of All is the only place to choose dates. Its own choices,
// then the ones under Pick dates; each says how it reads after a count.
const RANGES = { upcoming: "in the next 14 days", tonight: "tonight", weekend: "this weekend", later: "after the next 14 days" };
const PICKED = { tonight: ["Tonight"], weekend: ["This weekend"], later: ["After two weeks"], today: ["Today", "today"], tomorrow: ["Tomorrow", "tomorrow"], 30: ["Next 30 days", "in the next 30 days"],
  weeknights: ["Weeknights", "on weeknights"], weekends: ["Fri–Sun", "on Fridays to Sundays"], "": ["Any date", "on any date"] };
function pickedDates() {
  const { dateFrom: from, dateTo: to } = state;
  if (state.date !== "custom") return PICKED[state.date] || null;
  if (from && to) return from === to ? [shortDate(from), `on ${shortDate(from)}`] : [`${shortDate(from)}–${from.slice(0, 7) === to.slice(0, 7) ? Number(to.slice(8)) : shortDate(to)}`, `from ${shortDate(from)} to ${shortDate(to)}`];
  return from ? [`From ${shortDate(from)}`, `from ${shortDate(from)}`] : to ? [`Until ${shortDate(to)}`, `until ${shortDate(to)}`] : PICKED[""];
}
const dateWords = () => RANGES[state.date] || pickedDates()[1];
// Up to two weeks: short enough to show every day in full.
const nearDates = () => ["upcoming", "tonight", "weekend", "today", "tomorrow"].includes(state.date)
  || (state.date === "custom" && Boolean(state.dateTo) && state.dateTo <= addDays(state.dateFrom > today() ? state.dateFrom : today(), 13));

function dateMatches(e) {
  if (!state.date) return true;
  const t = today();
  let from = t, to = addDays(t, 400), days = null;
  switch (state.date) {
    case "tonight": if (!e.all_day && startMinutes(e) < EVENING) return false; to = t; break;
    case "upcoming": to = addDays(t, 13); break;
    case "later": return firstDay(e) >= addDays(t, 14);
    case "today": to = t; break;
    case "tomorrow": from = to = addDays(t, 1); break;
    case "30": to = addDays(t, 29); break;
    case "weeknights": days = [1, 2, 3, 4]; break;
    case "weekends": days = [5, 6, 0]; break;
    case "weekend": [from, to] = weekendRange(); break;
    case "custom":
      from = state.dateFrom || "0000-00-00"; to = state.dateTo || "9999-12-31";
      break;
  }
  const on = daysOn(e, from, to);
  return days ? on.some((d) => days.includes(weekday(d))) : on.length > 0;
}

// The Time slider's choice in words, or null for any time. A handle at its end of the bar is no limit.
function timeWords() {
  const { timeFrom: from, timeTo: to } = state;
  const say = (m) => (m === 720 ? "noon" : `${Math.floor(m / 60) % 12 || 12}${m % 60 ? ":" + String(m % 60).padStart(2, "0") : ""} ${m < 720 ? "AM" : "PM"}`);
  if (from === DAY_START && to === DAY_END) return null;
  if (to === DAY_END) return `From ${say(from)}`;
  if (from === DAY_START) return `Until ${say(to)}`;
  const [a, b] = [say(from), say(to)];
  return `${a.slice(-3) === b.slice(-3) ? a.slice(0, -3) : a}–${b}`;
}

// Events without a known time (all-day, multi-day runs) don't match a time filter.
function timeMatches(e) {
  if (!timeWords()) return true;
  if (e.all_day) return false;
  const m = startMinutes(e);
  return (state.timeFrom === DAY_START || m >= state.timeFrom) && (state.timeTo === DAY_END || m <= state.timeTo);
}

const areaText = (e) => [e.neighborhood, e.city].filter(Boolean).join(", ");

const cityKey = (city) => `city|${city}`;
const hoodKey = (city, hood) => `hood|${city}|${hood}`;

// The closest rule wins: a neighborhood's own, then its city's. So Cambridge
// included with Inman Square excluded is all of Cambridge but Inman Square.
function areaMatches(e) {
  for (const key of [hoodKey(e.city, e.neighborhood), cityKey(e.city)]) {
    if (state.notAreas.has(key)) return false;
    if (state.areas.has(key)) return true;
  }
  return !state.areas.size;
}
const areaName = (key) => { const [kind, city, name] = key.split("|"); return kind === "city" ? city : name; };

// Cities with the most events first, each with its neighborhoods.
function cityList() {
  const cities = new Map();
  for (const e of state.events) {
    if (!e.city) continue;
    const c = cities.get(e.city) || { city: e.city, total: 0, hoods: new Set() };
    c.total++;
    if (e.neighborhood) c.hoods.add(e.neighborhood);
    cities.set(e.city, c);
  }
  return [...cities.values()].sort((a, b) => b.total - a.total || a.city.localeCompare(b.city));
}

// Forget picked areas that no longer have events.
function pruneAreas() {
  const known = new Set(cityList().flatMap((c) => [cityKey(c.city), ...[...c.hoods].map((h) => hoodKey(c.city, h))]));
  for (const set of [state.areas, state.notAreas]) for (const key of [...set]) if (!known.has(key)) set.delete(key);
}

// The Where menu: cities, with their neighborhoods a tap away.
function buildAreas() {
  const counts = new Map();
  const add = (key) => counts.set(key, (counts.get(key) || 0) + 1);
  for (const e of state.events) {
    if (!e.city || !passesFilters(e, { anyArea: true })) continue;
    add(cityKey(e.city));
    if (e.neighborhood) add(hoodKey(e.city, e.neighborhood));
  }
  const row = (key, name, extra) => pickRow({ key, name, count: counts.get(key) || 0,
    on: state.areas.has(key), off: state.notAreas.has(key), ...extra });
  const restShown = !state.areas.size && state.notAreas.size > 0; // all but a few: tick the rest
  redrawPicks($("areaFilter"), cityList().flatMap(({ city, hoods }) => {
    const key = cityKey(city), rows = [row(key, city, { within: restShown })];
    if (!hoods.size) return rows;
    const names = [...hoods].sort();
    const picked = names.some((h) => state.areas.has(hoodKey(city, h)) || state.notAreas.has(hoodKey(city, h)));
    const open = state.openCities.has(city) || picked;
    rows.push(insideToggle(city, open, picked, countText(names.length, "neighborhood"), `${city} neighborhoods`));
    if (open) {
      const box = el("div", "hoods");
      box.append(...names.map((h) => row(hoodKey(city, h), h, { within: restShown || state.areas.has(key), gone: state.notAreas.has(key) })));
      rows.push(box);
    }
    return rows;
  }));
  $("areaSummary").textContent = pickSentence(areaWords());
}

// Include or exclude an area. Choosing a whole city replaces choices inside it,
// except that including it keeps the neighborhoods you've excluded.
function pickArea(key, act) {
  const [kind, city] = key.split("|");
  const inside = (k) => k.startsWith(`hood|${city}|`);
  const drop = (set) => { for (const k of [...set]) if (inside(k)) set.delete(k); };
  pick(state.areas, state.notAreas, key, act);
  if (kind === "city") {
    if (state.areas.has(key)) drop(state.areas);
    if (state.notAreas.has(key)) { drop(state.areas); drop(state.notAreas); }
  } else if (state.areas.has(key)) { // narrowing down from the whole city
    state.areas.delete(cityKey(city)); state.notAreas.delete(cityKey(city));
  }
}

// Starred or Going: never hidden, even along with its venue, series or film.
const isKept = (e) => Boolean(state.flags[e.id]?.star || state.flags[e.id]?.going);
function isHidden(e) {
  if (isKept(e)) return false;
  const flag = state.flags[e.id] || {};
  return Boolean(flag.hide) || Boolean(hiddenWith(e));
}
// What hides an event besides its own Hide, in words; "" if nothing does.
function hiddenWith(e) {
  if (isKept(e)) return "";
  if (state.hiddenVenues.has(venueName(e))) return "Venue hidden";
  if (hiddenFilm(e)) return "Film hidden";
  if (state.hiddenSeries.has(seriesKey(e))) return "Every date hidden";
  return state.favOnly.has(e.category) && !isFavorite(e) ? `${categoryName(e.category)} only from favorites` : "";
}

// ------------------------------------------------------------- display

function setStatus(text) { $("status").textContent = text; $("status").hidden = !text; }

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// One small line drawing per category; a new category gets the sparkle until it has its own.
const GLYPHS = {
  music: "M3.3 15a2.2 2.2 0 1 0 4.4 0a2.2 2.2 0 1 0 -4.4 0M11.8 13a2.2 2.2 0 1 0 4.4 0a2.2 2.2 0 1 0 -4.4 0M7.7 15V5l8.5-2v10",
  comedy: "M7.5 5a2.5 2.5 0 0 1 5 0v4.500a2.500 2.500 0 0 1-5 0zM4.500 9.500a5.500 5.500 0 0 0 11 0M10 15v3",
  theater: "M4 4c4 1.500 8 1.500 12 0v6c0 4-3 7-6 7s-6-3-6-7zM7 8.500h1.500M11.500 8.500H13M7.500 12c1.500 1.500 3.500 1.500 5 0",
  film: "M3 5h14v10H3zM7 5v10M13 5v10M3 10h4M13 10h4",
  sports: "M3 10a7 7 0 1 0 14 0a7 7 0 1 0 -14 0M3 10h14M10 3v14M5.500 4.700c2.500 3 2.500 7.600 0 10.600M14.500 4.700c-2.500 3-2.500 7.600 0 10.600",
  trivia: "M2.8 10a7.2 7.2 0 1 0 14.4 0a7.2 7.2 0 1 0 -14.4 0M7.800 8.200a2.200 2.200 0 1 1 3.300 1.900c-.8.450-1.100.900-1.100 1.600M10 14.200v.05",
  games: "M6.500 3.500h7a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3h-7a3 3 0 0 1-3-3v-7a3 3 0 0 1 3-3zM7 7v.05M13 7v.05M10 10v.05M7 13v.05M13 13v.05",
  community: "M4.4 7a2.6 2.6 0 1 0 5.2 0a2.6 2.6 0 1 0 -5.2 0M2.500 16c.3-3 2-4.500 4.500-4.500s4.200 1.500 4.500 4.500M12 8a2 2 0 1 0 4 0a2 2 0 1 0 -4 0M13.500 12.200c2.300-.2 3.800 1.100 4 3.300",
  // Two lines that aren't a category: every week, and time not listed.
  weekly: "M4 9.500a6 6 0 0 1 11-3M15.500 3v3.500H12M16 10.500a6 6 0 0 1-11 3M4.500 17v-3.500H8",
  time: "M2.8 10a7.2 7.2 0 1 0 14.4 0a7.2 7.2 0 1 0 -14.4 0M10 6v4.200l2.700 1.800",
  other: "M10 3l1.800 5.200L17 10l-5.200 1.800L10 17l-1.800-5.200L3 10l5.200-1.800z",
};
function glyph(key) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS(svg.namespaceURI, "path");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("class", "glyph");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", GLYPHS[key] || GLYPHS.other);
  svg.append(path);
  return svg;
}
function tagOf(key, name = categoryName(key), kind = "tag") {
  const tag = el("span", kind);
  tag.append(glyph(key), el("span", "", name));
  return tag;
}
const colorOf = (key) => state.categoryInfo[key]?.color || "#8a8f98";
// Play, Listen, Watch or Explore's own color, from any category in it.
const groupColorOf = (key) => state.categoryInfo[key]?.group_color || colorOf(key);

const categoryName = (key) => state.categoryInfo[key]?.name || state.events.find((e) => e.category === key)?.category_name || key;

// ---------------------------------------------- include or exclude (menus)

// One option in the Category and Where menus. Its name includes it (or puts
// it back if it's excluded); the button at the end excludes it.
function pickRow({ key, name, count, on, off, color, within, gone, some, glyphFor }) {
  const row = el("div", "pick" + (on ? " on" : "") + (off || gone ? " off" : "") + (within && !off ? " within" : ""));
  if (color) row.style.setProperty("--cat", color);
  const main = el("button", "pick-main");
  main.type = "button";
  main.dataset.key = key; main.dataset.act = "include";
  main.setAttribute("aria-pressed", String(on));
  main.setAttribute("aria-label", `${off ? `Put back ${name}` : `Only ${name}`}, ${countText(count, "event")}`);
  main.append(el("span", "pick-box", off || gone ? "✕" : on || within ? "✓" : some ? "–" : ""), ...(glyphFor ? [glyph(glyphFor)] : []), el("span", "pick-name", name),
    el("span", "pick-count", count.toLocaleString("en-US")));
  const not = el("button", "pick-not", off ? "Excluded" : "Exclude");
  not.type = "button";
  not.dataset.key = key; not.dataset.act = "exclude";
  not.setAttribute("aria-pressed", String(off));
  not.setAttribute("aria-label", `Exclude ${name}`);
  not.disabled = Boolean(gone); // its whole city is excluded already
  row.append(main, not);
  return row;
}

// Redraw a menu's options, keeping the keyboard focus where it was.
// "4 neighborhoods" under a city, "2 categories" under a group.
function insideToggle(key, open, locked, words, label) {
  const b = el("button", "hood-toggle", words);
  b.type = "button";
  b.dataset.city = key;
  b.disabled = locked; // stays open while something in it is picked
  b.setAttribute("aria-expanded", String(open));
  b.setAttribute("aria-label", label);
  return b;
}
function redrawPicks(box, rows) {
  const from = box.contains(document.activeElement) ? { ...document.activeElement.dataset } : null;
  box.replaceChildren(...rows);
  if (!from) return;
  const match = from.city ? `[data-city="${CSS.escape(from.city)}"]` : `[data-key="${CSS.escape(from.key || "")}"][data-act="${from.act}"]`;
  box.querySelector(match)?.focus({ preventScroll: true });
}

function pick(included, excluded, key, act) {
  if (act === "exclude") {
    included.delete(key);
    excluded.has(key) ? excluded.delete(key) : excluded.add(key);
  } else if (excluded.has(key)) excluded.delete(key);
  else included.has(key) ? included.delete(key) : included.add(key);
}

// A heading picks or clears everything under it.
function pickGroup(keys, act) {
  const { categories, notCategories } = state;
  const wasOn = keys.every((k) => categories.has(k)), wasOff = keys.every((k) => notCategories.has(k));
  for (const k of keys) { categories.delete(k); notCategories.delete(k); }
  if (act === "exclude" ? !wasOff : !wasOn && !wasOff) for (const k of keys) (act === "exclude" ? notCategories : categories).add(k);
}

const listWords = (names, most = 2) => names.slice(0, most).join(", ") + (names.length > most ? ` +${names.length - most}` : "");

// What's picked, as {only: [...], not: [...]}. Once something is included, only
// exclusions that take something away from it are worth mentioning.
// Listen, Watch, Play, Explore: each with its categories.
const groupOf = (key) => state.categoryInfo[key]?.group || "";
function categoryGroups() {
  const keys = Object.keys(state.categoryInfo), groups = new Map();
  for (const e of state.events) if (!keys.includes(e.category)) keys.push(e.category);
  for (const key of keys) groups.set(groupOf(key), [...(groups.get(groupOf(key)) || []), key]);
  return groups;
}
// A whole group goes by its own name.
const groupedNames = (picked) => [...categoryGroups()].flatMap(([name, keys]) =>
  name && keys.every((k) => picked.has(k)) ? [name] : keys.filter((k) => picked.has(k)).map(categoryName));
const categoryWords = () => state.categories.size
  ? { only: groupedNames(state.categories), not: [] }
  : { only: [], not: groupedNames(state.notCategories) };
const areaWords = () => ({
  only: [...state.areas].map(areaName),
  not: [...state.notAreas].filter((k) => !state.areas.size || state.areas.has(cityKey(k.split("|")[1]))).map(areaName),
});
function pickWords({ only, not }, most) {
  if (only.length) return listWords(only, most) + (not.length ? ` but not ${listWords(not, most)}` : "");
  return not.length ? `All but ${listWords(not, most)}` : null;
}
const pickSentence = (words) => {
  const text = pickWords(words, 99);
  return !text ? "Showing everything" : words.only.length ? `Showing ${words.not.length ? "" : "only "}${text}` : `Showing a${text.slice(1)}`;
};

// The Category menu: every category, with how many events the other filters leave it.
function buildCategories() {
  const counts = new Map();
  for (const e of state.events) {
    if (passesFilters(e, { anyCategory: true })) counts.set(e.category, (counts.get(e.category) || 0) + 1);
  }
  const within = !state.categories.size && state.notCategories.size > 0;
  redrawPicks($("categoryList"), [...categoryGroups()].flatMap(([name, keys]) => {
    const box = el("div", "hoods");
    box.append(...keys.map((key) => pickRow({ key, name: categoryName(key), color: colorOf(key),
      count: counts.get(key) || 0, on: state.categories.has(key), off: state.notCategories.has(key), within, glyphFor: key })));
    if (!name) return [box];
    const head = pickRow({ key: `group|${name}`, name, color: groupColorOf(keys[0]), count: keys.reduce((n, k) => n + (counts.get(k) || 0), 0),
      on: keys.every((k) => state.categories.has(k)), off: keys.every((k) => state.notCategories.has(k)),
      within: within && !keys.some((k) => state.notCategories.has(k)), some: keys.some((k) => state.categories.has(k) || state.notCategories.has(k)) });
    head.classList.add("pick-group");
    // Open when only part of it is picked, so that part can be seen.
    const all = keys.every((k) => state.categories.has(k)) || keys.every((k) => state.notCategories.has(k));
    const part = !all && keys.some((k) => state.categories.has(k) || state.notCategories.has(k));
    const open = part || state.openCities.has(`group|${name}`);
    const toggle = insideToggle(`group|${name}`, open, part, `${keys.length} categor${keys.length === 1 ? "y" : "ies"}`, `${name} categories`);
    return open ? [head, toggle, box] : [head, toggle];
  }));
  $("categorySummary").textContent = pickSentence(categoryWords());
}

// ------------------------------------------------------------- filtering

// Everything except which tab you're on.
function passesFilters(e, { history = false, anyCategory = false, anyArea = false, anyDate = false, evenHidden = false } = {}) {
  // First, as it's quickest: search.js works out what matches once per search.
  // One venue is exactly that venue; its name is in the search box.
  const found = state.venue ? null : searchEvents(history ? state.history : state.events, state.search);
  if (state.venue ? nameKey(venueName(e)) !== nameKey(state.venue) : found && !found.events.has(e)) return false;
  const now = Date.now();
  if (!history) {
    if (!evenHidden && isHidden(e) && !state.showHidden) return false;
    if (!e.all_day && new Date(e.start).getTime() < now - 30 * 60e3) return false;
    if ((!anyDate && !dateMatches(e)) || !timeMatches(e)) return false;
  }
  if (!anyCategory && (state.categories.size ? !state.categories.has(e.category) : state.notCategories.has(e.category))) return false;
  if (state.maxMiles && !(distance(e) <= state.maxMiles)) return false;
  if (!anyArea && !areaMatches(e)) return false;
  return true;
}

// Repeating events: only their first day, unless expanded (or you starred/are going to a date).
// Returns the kept events and, per series, how many later dates were folded away.
function collapse(items) {
  const more = new Map();
  if (!state.nextOnly) return { items, more };
  const firstOf = new Map();
  const kept = [];
  for (const e of items) {
    const key = seriesKey(e);
    const flag = state.flags[e.id] || {};
    if (!state.series.has(key) || state.expanded.has(key) || flag.star || flag.going) { kept.push(e); continue; }
    if (!firstOf.has(key)) firstOf.set(key, firstDay(e));
    if (firstDay(e) === firstOf.get(key)) kept.push(e);
    else more.set(key, (more.get(key) || 0) + 1);
  }
  return { items: kept, more };
}

// What each filter button says: its current value, or null when it's off.
function filterValues() {
  const where = [pickWords(areaWords()), state.maxMiles ? `within ${state.maxMiles} mi` : null].filter(Boolean).join(", ");
  return { Category: pickWords(categoryWords()), Time: timeWords(), Where: where || null };
}

function showFilterBar() {
  const off = { Category: "All", Time: "Any time", Where: "Anywhere" };
  const values = filterValues();
  for (const [name, value] of Object.entries(values)) {
    $(`val${name}`).textContent = value || off[name];
    $(`val${name}`).title = value || "";
    $(`val${name}`).parentElement.classList.toggle("on", Boolean(value));
  }
  // A date from Pick dates counts too: clearing goes back to Upcoming.
  $("clearFilters").hidden = !(state.search || Object.values(values).some(Boolean) || (state.tab === "all" && !(state.date in RANGES)));
  $("shareView").hidden = !(state.tab === "all" && filterAddress());
  if (!$("popCategory").hidden) buildCategories();
  if (!$("popWhere").hidden) buildAreas();
}

const noFilters = () => ({ search: "", venue: "", categories: new Set(), notCategories: new Set(), date: "", dateFrom: "", dateTo: "", timeFrom: DAY_START, timeTo: DAY_END,
  areas: new Set(), notAreas: new Set(), maxMiles: 0, showHidden: false });

// All starts on Upcoming; the other tabs have no date choice and show any date.
const startFilters = (tab) => ({ ...noFilters(), date: tab === "all" ? "upcoming" : "" });

// Each tab keeps its own search and filters.
const tabFilters = {};
function swapFilters(from, to) {
  tabFilters[from] = Object.fromEntries(Object.keys(noFilters()).map((k) => [k, state[k]]));
  Object.assign(state, tabFilters[to] || startFilters(to));
  syncFilters();
}

function clearFilters() {
  Object.assign(state, startFilters(state.tab));
  syncFilters();
  render();
}

// --------------------------------------------------------------- rows

const shortDate = (day) => new Date(day + "T12:00:00Z").toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

// The time column: a clock time, or for multi-day runs "Runs / to Mar 21".
function whenCell(group) {
  const cell = el("div", "time");
  const e = group[0];
  if (e.all_day) {
    const started = firstDay(e) <= today();
    if (e.end && e.end.slice(0, 10) !== firstDay(e)) {
      cell.append(el("span", "", started ? "Running" : "Opens"), el("span", "small", `to ${shortDate(e.end.slice(0, 10))}`));
    } else if (e.end) cell.append(el("span", "", "All day"));
    else cell.append(el("span", "", "Check"), el("span", "small", "time")); // too wide for one line on a phone
    return cell;
  }
  // Up to three times stack. With more, or a film at several theaters (its lines
  // have every time): the first, then "+3 more".
  const short = group.length > 3 || theaterLines(group).length > 1;
  // A row can lead with a later time (see leadFirst); the ones before it are in gray.
  for (const x of short ? group.slice(0, 1) : group) cell.append(el("span", startMinutes(x) < startMinutes(e) ? "small" : "", timeText(x)));
  if (short) {
    cell.append(el("span", "small", `+${group.length - 1} more`));
    cell.title = group.map(timeText).join(", ");
  }
  return cell;
}

// "11 AM, 1:30, 4, 7:15 PM": short, with AM or PM once for each run of times.
function timeList(group) {
  const times = group.map((x) => timeText(x).replace(":00", "").split(/\s/));
  return times.map(([clock, half], i) => (times[i + 1]?.[1] === half ? clock : `${clock}\u00a0${half}`)).join(", ");
}

// Whether a row can be hidden with one click or swipe: never what you saved or are going to.
const canTidy = (group) => signedIn() && state.tab !== "mine" && !addingTo() && !group.every(isHidden) && !group.some(isKept);

// The buttons of a row, here for every kind of row: thumbs up and down, or Add, while adding to
// a list. With `choose`, which showing to save is chosen in its details.
function rowButtons(group, { choose = false, name = group[0].title } = {}) {
  const adding = addingTo();
  if (adding) return [addRow(adding, group)];
  const icon = (kind, sign, title, act) => {
    const b = button(`icon ${kind}`, sign, (event) => { event.stopPropagation(); act(); });
    b.title = title;
    b.setAttribute("aria-label", `${title}: ${name}`);
    return b;
  };
  const saved = group.filter((x) => state.flags[x.id]?.star);
  if (state.tab === "mine" && saved.length) return [icon("star on", "★", "Unsave", () => setSaved(saved, false))];
  if (group.every(isHidden)) return [icon("hide-row", "↺", "Unhide", () => {
    if (group.some((x) => state.flags[x.id]?.hide)) unhideRow(group);
    else openRow(group); // hidden with its venue, series or film: undo it there
  })];
  // Just tidying up, which says nothing about taste. Shown when you point at the row; on phones, swipe.
  const tidy = canTidy(group) ? [icon("tidy", "✕", "Hide for the day", () => hideRow(group))] : [];
  return [...tidy, ...thumbs(group, icon, choose)];
}

// Thumbs up: more like it. Thumbs down: less. Each shapes the picks from your next visit, and
// the message offers the second step: Save it too, or Hide it too. A lit one offers them again.
const THUMB = "M3.500 9h3v8h-3zM6.500 9.500 10 3c1.300 0 2.100 1 1.800 2.300L11.200 8h4.100c1.100 0 1.800 1 1.500 2l-1.700 5.600c-.3.900-1 1.400-1.900 1.400H6.500";
function thumbs(group, icon, choose = false) {
  return ["like", "dislike"].map((kind) => {
    const on = group.some((x) => state.flags[x.id]?.[kind]);
    const b = icon(`thumb ${kind}${on ? " on" : ""}`, "", kind === "like" ? "Like" : "Not for me", () => pressThumb(group, kind, choose));
    b.setAttribute("aria-pressed", String(on));
    b.innerHTML = `<svg viewBox="0 0 20 20" aria-hidden="true"><path d="${THUMB}"/></svg>`;
    return b;
  });
}
function pressThumb(group, kind, choose) {
  const other = kind === "like" ? "dislike" : "like";
  const marked = (which) => group.filter((x) => state.flags[x.id]?.[which]).map((x) => x.id);
  const on = marked(kind), before = marked(other);
  if (!on.length) setFlags([...new Set([group[0].id, ...before])], { [kind]: true, [other]: false });
  const undo = () => (on.length ? setFlags(on, { [kind]: false })
    : before.length ? setFlags(before, { [other]: true, [kind]: false }).then(() => setFlags(marked(kind), { [kind]: false })) : setFlags(marked(kind), { [kind]: false }));
  const saved = group.filter((x) => state.flags[x.id]?.star);
  const second = kind === "dislike" ? (group.some(isKept) || group.every(isHidden) ? null : ["Hide it too", () => hideRow(group)])
    : saved.length ? ["Unsave", () => setSaved(saved, false)]
      : endOf(group[0]) < new Date() ? null : ["Save it too", () => (choose ? openRow(group) : setSaved([group[0]], true))];
  toast("", undo, `${kind === "like" ? "More" : "Less"} like this from your next visit`, second && second[1], second ? second[0] : undefined, on.length ? (kind === "like" ? "Remove like" : "Remove") : "Undo");
}
// Saved: kept in Saved and the calendar feed, never hidden, with an email if it changes.
function setSaved(group, on) {
  const ids = group.map((x) => x.id);
  setFlags(ids, { star: on });
  toast("", () => setFlags(ids, { star: !on }), `${on ? "Saved" : "No longer saved"}: ${group[0].title}`);
}

// What likes and dislikes are about. A film is the same one at any theater. Saving something or
// going to it counts as a like, unless you've said it's not for you.
const tasteKey = (e) => (e.category === "film" ? `film|${filmKey(e)}` : seriesKey(e));
function tasteSignals(only = false) {
  const listed = new Map(state.events.map((e) => [e.id, e]));
  return Object.entries(state.flags).flatMap(([id, flag]) => {
    const dir = flag?.dislike ? -1 : flag?.like || (!only && (flag?.star || flag?.going)) ? 1 : 0, e = listed.get(id) || flag?.about;
    return dir && e?.title && e.venue ? [{ id, dir, e, show: tasteKey(e), venue: venueName(e), category: e.category }] : [];
  });
}

// `brief`: a film at several theaters says how many; the movies list has the rest.
function row(group, more, { brief = false } = {}) {
  const e = group[0], lines = theaterLines(group), shared = lines.length > 1;
  const flags = group.map((x) => state.flags[x.id] || {});
  const going = flags.some((f) => f.going);
  const undoing = state.tab === "venues"; // Somewhere → Hidden: nothing dimmed, and Unhide in words
  const hidden = state.tab !== "mine" && !undoing && group.every(isHidden);
  const r = el("div", "row" + (hidden ? " hidden-event" : "") + (going ? " is-going" : ""));
  r.style.setProperty("--cat", colorOf(e.category));
  r.tabIndex = 0;
  r.setAttribute("role", "button");
  r.setAttribute("aria-label", shared
    ? `${filmParts(e.title).name}, ${lines.map((line) => `${theaterName(line[0])}: ${line.map(timeText).join(" and ")}`).join("; ")}`
    : `${e.title}, ${venueName(e)}, ${group.map(timeText).join(" and ")}`);
  r.onclick = () => openRow(group);
  r.onkeydown = (event) => { if (event.target === r && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); r.onclick(); } };

  const cat = el("div", "cat-col");
  cat.append(tagOf(e.category, e.category_name));

  const what = el("div", "what");
  what.append(el("div", "title", shared ? filmParts(e.title).name : e.title));
  const sub = el("div", "sub");
  // "The Lilypad · Inman Square · 0.8 mi" as one line that shortens with "…".
  const away = distance(e);
  const place = el("span", "venue", venueName(e));
  const where = [e.neighborhood || e.city, away !== null ? milesText(away) : ""].filter(Boolean);
  if (where.length) {
    const extra = el("span", "place-extra", ` · ${where[0]}`);
    // Wider screens have room for the city too.
    if (e.neighborhood && e.city) extra.append(el("span", "wide-place", `, ${e.city}`));
    if (where[1]) extra.append(` · ${where[1]}`);
    place.append(extra);
  }
  sub.append(tagOf(e.category, e.category_name, "cat-word"));
  if (!shared) sub.append(place);
  const key = seriesKey(e);
  const series = !state.mineShowsPast && !shared ? state.series.get(key) : null;
  // No "2 dates" when both are the times already in this row.
  if (series && series.count > group.length) sub.append(el("span", "repeat", `↻ ${series.label}`));
  const folded = more?.get(key);
  if (folded || (more && state.expanded.has(key))) {
    sub.classList.add("has-more");
    const open = state.expanded.has(key);
    const toggle = el("button", "more-dates", open ? "↻ fewer" : `↻ +${folded}`);
    if (!open) toggle.append(el("span", "more-word", " more"));
    toggle.setAttribute("aria-label", open ? "Show only the next date" : `Show ${folded} more date${folded === 1 ? "" : "s"}`);
    toggle.type = "button";
    toggle.onclick = (event) => {
      event.stopPropagation();
      state.expanded.has(key) ? state.expanded.delete(key) : state.expanded.add(key);
      render();
    };
    sub.append(toggle);
  }
  if (going) sub.append(el("span", "badge going-badge", "✓ Going"));
  if (state.tab !== "mine" && flags.some((f) => f.star)) sub.append(el("span", "badge saved-badge", "★ Saved"));
  if (group.some(isFavorite)) sub.append(el("span", "badge fav-badge", "♥"));
  if (group.every(isNew) && state.tab !== "foryou") sub.append(el("span", "badge new-badge", "New"));
  if ((hidden || undoing) && hiddenWith(e)) sub.append(el("span", "badge why-hidden", hiddenWith(e)));
  if (e.status === "gone") sub.append(el("span", "badge", "no longer listed"));
  what.append(sub);
  if (shared && brief) what.append(el("div", "showing-place", countText(new Set(group.map(venueName)).size, "theater")));
  else if (shared) {
    const list = el("div", "showings");
    for (const line of lines) {
      const at = el("div", "showing"), miles = distance(line[0]);
      at.append(el("span", "showing-times", timeList(line)),
        el("span", "showing-place", theaterName(line[0]) + (miles !== null ? ` · ${milesText(miles)}` : "")));
      list.append(at);
    }
    what.append(list);
  }
  if (showsAbout(e) && !hidden) what.append(el("div", "about-line", e.about));
  const reason = state.tab === "foryou" && group.map((x) => state.reasons.get(x.id)).find(Boolean);
  if (reason) what.append(el("div", "reason", reason));

  const buttons = el("div", "row-buttons mine-only");
  r.append(whenCell(group), cat, what, buttons);
  if (undoing) {
    const unhide = el("button", "venue-action", "Unhide");
    unhide.type = "button";
    unhide.setAttribute("aria-label", `Unhide ${e.title}`);
    unhide.onclick = (event) => {
      event.stopPropagation();
      unhideRow(group);
    };
    buttons.append(unhide);
    return r;
  }
  buttons.append(...rowButtons(group, { choose: shared })); // which theater? Choose in its details
  if (canTidy(group)) swipeToHide(r, group);
  return r;
}

// One section per day; a show with several times that day is one row with the times stacked.
function dayHeading(day) {
  const long = new Date(day + "T12:00:00Z").toLocaleDateString("en-US", {
    weekday: "long", month: "short", day: "numeric", timeZone: "UTC",
    ...(day.slice(0, 4) !== today().slice(0, 4) ? { year: "numeric" } : {}),
  });
  if (day === today()) return ["Today", long];
  if (day === addDays(today(), 1)) return ["Tomorrow", long];
  return ["", long];
}

// Weekly, or a standing music or community night on several days a week.
function isWeekly(e) {
  const s = state.series.get(seriesKey(e));
  return Boolean(s && ((s.weekly && s.count >= 3) || (["music", "community"].includes(e.category) && s.count >= 8)));
}
const pickedOut = (e) => Boolean(state.flags[e.id]?.star || state.flags[e.id]?.going || isFavorite(e));
// Under Later and on the map, weekly events wait until they're asked for: never ones
// you've picked out, or Goofs.
function regular(e) {
  if (pickedOut(e) || e.source === "goofs") return "";
  if (e.category === "film") return "film";
  return e.category === "trivia" || isWeekly(e) ? "weekly" : "";
}

// Rows in the main list with a line on what the event is: one-off shows only.
const showsAbout = (e) => Boolean(e.about) && state.tab === "all" && !["film", "trivia"].includes(e.category) && !isWeekly(e);

// A day's shows from first to last, then those with no time.
const inTimeOrder = (groups) => groups.map((group) => [group[0].all_day ? Infinity : startMinutes(group[0]), group])
  .sort((a, b) => a[0] - b[0] || 0).map(([, group]) => group);

// What day.js and picks.js go by, for one time of a show.
function showing(e, day) {
  const taste = state.taste({ show: tasteKey(e), venue: venueName(e), category: e.category });
  const film = e.category === "film", dates = state.dates.get(seriesKey(e)) || [day];
  return {
    event: e, category: e.category, title: e.title, venue: venueName(e), minutes: e.all_day ? null : startMinutes(e), dates: dates.length,
    // Only a stage show's dates are a run: elsewhere the last one listed is just the last one listed so far.
    edge: e.category === "theater" ? edgeOf(dates, day, today()) : "",
    screens: film ? new Set(filmListings(e).map(venueName)).size : 0, chain: isChain(e), big: film && isBigRelease(e),
    weekly: e.category === "trivia" || (!["comedy", "film"].includes(e.category) && isWeekly(e)), // who's on differs, and films have their own line
    library: ["cambridge-library", "somerville-library"].includes(e.source),
    pinned: pickedOut(e) || (e.source === "goofs" && !taste.disliked), ...taste,
  };
}

// Which events each day opens with. Chosen once and kept while the page is open, so
// starring something never moves it or anything else; other filters choose again.
const choice = { key: "", days: new Map() };
function planOf(day, shows) {
  const { date, dateFrom, dateTo, timeFrom, timeTo, maxMiles } = state;
  const more = new Set(state.moreOf || []), less = new Set(state.lessOf || []); // plain Sets, which picks.js asks for
  const key = JSON.stringify([date, dateFrom, dateTo, timeFrom, timeTo, maxMiles, ...[state.areas, state.notAreas, state.notCategories, more, less].map((set) => [...set].sort())]);
  if (key !== choice.key) { choice.key = key; choice.days.clear(); }
  const showings = (group) => group.map((e) => showing(e, day));
  let plan = choice.days.get(day);
  if (!plan) {
    // "Show hidden" is on: those are listed too, but take nobody's place.
    const able = new Map([...shows].filter(([, group]) => !group.every(isHidden)).map(([id, group]) => [id, showings(group)]));
    plan = planDay(able, { weekday: weekday(day), more, less, savedVenues: new Set(state.favVenues) });
    choice.days.set(day, plan);
  }
  // Unhidden since: folded, not put in among what's been chosen.
  for (const [id, group] of shows) if (!plan.has(id)) plan.set(id, { row: showRow(showings(group), weekday(day)), part: "" });
  return plan;
}

// A show's times, starting with the one its row stands for: on a weeknight, 7 PM before the 2 PM matinee.
function leadFirst(group, lead) {
  const first = group.includes(lead) ? lead : group.find((e) => seriesKey(e) === seriesKey(lead)) || group[0]; // that one is hidden, or over
  return [first, ...group.filter((e) => e !== first).sort((a, b) => a.all_day - b.all_day || (a.all_day ? 0 : startMinutes(a) - startMinutes(b)))];
}

// A day in Do Smth: trivia and what's on every week in a line each, a few picked events in
// time order, then a line for each kind of everything else. `shows` is from groupByDay.
function pickedDay(day, shows) {
  const parts = new Map(), folds = new Map(), films = [];
  for (const [id, { row: facts, part }] of planOf(day, shows)) {
    if (!shows.has(id)) continue; // hidden, or over
    const into = part ? parts : folds, name = part || foldOf(facts);
    if (!into.has(name)) into.set(name, []);
    into.get(name).push({ id, facts, group: shows.get(id) });
    if (part && facts.category === "film") films.push(into.get(name).at(-1));
  }
  // The movies list every film that day, with the picked ones too, unless they're all of them.
  if (folds.has("film")) folds.get("film").push(...films);
  for (const list of folds.values()) list.sort((a, b) => byMinutes(a.facts, b.facts));
  const order = [...Object.keys(state.categoryInfo).filter((key) => key !== "film"), "film", "time"];
  const kinds = [...folds.keys()].filter((key) => !["trivia", "weekly"].includes(key)).sort((a, b) => order.indexOf(a) - order.indexOf(b));
  const lines = (keys) => keys.filter((key) => folds.has(key)).map((key) => foldLine(day, key, folds.get(key)));
  const content = [];
  if (folds.has("trivia") || folds.has("weekly")) {
    const box = el("section", "day-part");
    box.append(...lines(["trivia", "weekly"]));
    content.push(box);
  }
  for (const [name, list] of parts) {
    const box = el("section", "day-part"), weeknight = weekday(day) >= 1 && weekday(day) <= 4;
    const body = el("div");
    body.append(...list.map(({ facts, group }) => row(leadFirst(group, facts.event), undefined, { brief: folds.has("film") })));
    box.append(partHead(`${day}|${name}`, name === "Evening" && weeknight && day === today() ? "Tonight" : name, list.length, body), body);
    content.push(box);
  }
  if (kinds.length) {
    const box = el("section", "day-part"), body = el("div");
    body.append(...lines(kinds));
    if (parts.size) box.append(partHead(`${day}|rest`, "Everything else", 0, body));
    box.append(body);
    content.push(box);
  }
  return content;
}

// "▾ Evening": tap to fold that part of the day away.
function partHead(id, name, count, body) {
  const head = el("h4", "part-head"), b = el("button", "part-fold");
  b.type = "button";
  b.append(el("span", "part-name", name));
  if (count) b.append(el("span", "part-count", String(count)));
  const show = () => { body.hidden = state.closedParts.has(id); b.setAttribute("aria-expanded", String(!body.hidden)); };
  b.onclick = () => { state.closedParts.has(id) ? state.closedParts.delete(id) : state.closedParts.add(id); show(); };
  show();
  head.append(b);
  return head;
}

// One closed line of a day: what it is, a few words on what's in it, and how many. What's
// inside isn't made until it's opened, and opens below, so the line stays where it was.
function foldLine(day, key, list) {
  const rows = () => list.map(({ facts, group }) => row(leadFirst(group, facts.event)));
  const titles = () => {
    // The rarer ones say more about the day than whatever is on first.
    const weekend = isWeekend(weekday(day)), rare = new Map(list.map((x) => [x, rarity(x.facts, weekend)]));
    return someNames([...list].sort((a, b) => rare.get(b) - rare.get(a)).map((x) => x.facts.title));
  };
  const small = (e) => timeText(e).replace(" ", "\u00a0"); // so a time isn't split over two lines
  switch (key) {
    case "trivia": {
      const order = triviaOrder(list.map((x) => ({ ...x, ...x.facts, miles: distance(x.facts.event) })));
      const words = listWords(order.map((x) => `${x.venue} ${small(x.event)}`));
      return foldButton({ id: `${day}|trivia`, name: "Trivia", key, words, count: list.length }, () => triviaRows(`${day}|trivia|all`, order));
    }
    case "weekly": {
      const first = list.map((x) => (x.facts.minutes === null ? "" : `${small(x.facts.event)} `) + x.facts.title);
      return foldButton({ id: `${day}|weekly`, name: "Every week", key, words: someNames(first, 2), count: list.length }, rows);
    }
    case "film": {
      const films = list.map(({ id, facts, group }) => ({ id, group, pinned: facts.pinned, liked: facts.liked, disliked: facts.disliked, name: filmParts(facts.title).name, theaters: new Set(group.map(venueName)).size, big: group.some(isBigRelease) })).sort(filmOrder);
      const small = films.filter((x) => !x.big), big = films.filter((x) => x.big);
      return foldButton({ id: `${day}|film`, name: "At the movies", key, words: someNames([...small, ...big].map((x) => x.name)), count: films.length },
        () => [["Independent and classic", small], ["Big releases", big]].filter(([, some]) => some.length)
          .flatMap(([name, some]) => [el("h6", "film-kind", name), ...some.map((film) => filmLine(day, film))]));
    }
    case "time": return foldButton({ id: `${day}|time`, name: "Time not listed", key, words: titles(), count: list.length }, rows);
    default: {
      const name = key === "other" ? "Other things" : (state.lessOf?.has(key) ? categoryName(key) : `More ${categoryName(key).toLowerCase()}`);
      return foldButton({ id: `${day}|${key}`, name, key, words: titles(), count: list.length }, rows);
    }
  }
}

// The button of a line that opens; `state.openFolds` remembers which are, by `id`.
function foldButton({ id, name, key, words, count, level = "h5", kind = "tuck" }, fill) {
  const box = el("div", kind), head = el(level, `${kind}-head`), b = el("button", `${kind}-line`), body = el("div", `${kind}-body`);
  if (key) box.style.setProperty("--cat", state.categoryInfo[key] ? colorOf(key) : "var(--muted)");
  b.type = "button";
  if (key) b.append(glyph(key));
  const about = el("span", `${kind}-words`, words);
  b.append(el("span", `${kind}-name`, name), about);
  if (count) b.append(el("span", "part-count", String(count)));
  const show = () => {
    const open = state.openFolds.has(id);
    if (open && !body.firstChild) body.append(...fill());
    body.hidden = !open;
    b.setAttribute("aria-expanded", String(open));
  };
  b.onclick = () => { state.openFolds.has(id) ? state.openFolds.delete(id) : state.openFolds.add(id); show(); };
  show();
  head.append(b);
  box.append(head, body);
  return box;
}

// A film in the movies, with its thumbs. At one theater, where and when are right there; at
// more, open it for each theater's times.
function filmLine(day, { id, group, name, theaters }) {
  const inOrder = [...group].sort((a, b) => a.all_day - b.all_day || startMinutes(a) - startMinutes(b)), lines = new Map();
  for (const e of inOrder) lines.set(seriesKey(e), [...(lines.get(seriesKey(e)) || []), e]);
  if (lines.size === 1) {
    const box = smallRow(inOrder, name, "", timeList(inOrder), { at: theaterName(inOrder[0]) });
    box.classList.add("film-one");
    return box;
  }
  const [first, last] = [inOrder[0], inOrder.at(-1)].map(timeText);
  const box = foldButton({ id: `${day}|${id}`, name, words: `${countText(theaters, "theater")} · ${first === last ? first : `${first} to ${last}`}`, level: "div", kind: "film" }, () =>
    [...lines.values()].map((line) => smallRow(line, theaterName(line[0]), "", timeList(line), { buttons: Boolean(addingTo()) })));
  if (!addingTo()) {
    const buttons = el("div", "row-buttons mine-only");
    buttons.append(...rowButtons(group, { choose: true, name }));
    box.firstChild.append(buttons);
    if (canTidy(group)) swipeToHide(box, group);
  }
  return box;
}

// The first few trivia nights, and a button for the rest.
const TRIVIA_FIRST = 5;
function triviaRows(id, order) {
  const box = el("div");
  const fill = () => {
    const few = order.length > TRIVIA_FIRST + 2, all = !few || state.openFolds.has(id); // no "Show all" for one or two more
    const rows = (all ? order : order.slice(0, TRIVIA_FIRST)).map(({ event, group }) => triviaRow(leadFirst(group, event)));
    box.replaceChildren(...rows);
    if (!few) return;
    const b = button("tuck-more", all ? "Show fewer" : `Show all ${order.length}`, () => {
      all ? state.openFolds.delete(id) : state.openFolds.add(id);
      fill();
      const to = all ? box.lastChild : box.children[TRIVIA_FIRST].firstChild; // the button again, or the first new one
      // Shorter now: if the button went off the top, bring its line back.
      if (all) { const line = box.closest(".tuck"), above = line.getBoundingClientRect().top - pinnedTo(line); if (above < 0) window.scrollBy({ top: above, behavior: "instant" }); }
      to.focus({ preventScroll: true });
    });
    b.setAttribute("aria-expanded", String(all));
    box.append(b);
  };
  fill();
  return [box];
}
// How far down the screen the pinned header and day name reach.
const pinnedTo = (node) => $("top").offsetHeight + (node.closest(".day")?.querySelector(".day-head").offsetHeight || 0);
const triviaRow = (group) => smallRow(group, venueName(group[0]), triviaKind(group[0].title), "", { time: timeText(group[0]) });

// A short row inside a line: the time if they're in time order, where, and
// its buttons. The rest is in its details.
function smallRow(group, name, what, times, { time = "", at = "", buttons: withButtons = true } = {}) {
  const e = group[0], box = el("div", "small-row" + (group.every(isHidden) ? " hidden-event" : "")), b = el("button", "small-main"), about = el("span", "small-what");
  const away = distance(e), area = e.neighborhood || e.city, place = [at, name.includes(area) || at.includes(area) ? "" : area, away !== null ? milesText(away) : ""].filter(Boolean).join(" · ");
  b.type = "button";
  b.onclick = () => openRow(group);
  if (time) b.append(el("span", "small-time", time));
  about.append(el("strong", "", name));
  if (what) about.append(` ${what}`);
  if (place) about.append(" ", el("span", "small-place", place));
  if (group.some((x) => state.flags[x.id]?.going)) about.append(" ", el("span", "badge going-badge", "✓ Going"));
  if (group.some((x) => state.flags[x.id]?.star)) about.append(" ", el("span", "badge saved-badge", "★ Saved"));
  if (group.some(isFavorite)) about.append(" ", el("span", "badge fav-badge", "♥"));
  if (times) about.append(el("span", "small-times", times));
  b.append(about);
  box.append(b);
  if (!withButtons) return box;
  const buttons = el("div", "row-buttons mine-only");
  buttons.append(...rowButtons(group, { choose: group.length > 1, name: at ? name : `${filmParts(e.title).name}, ${name}` }));
  box.append(buttons);
  if (canTidy(group)) swipeToHide(box, group);
  return box;
}

// "▾ Tomorrow Monday, Dec 21 · 45": tap to fold the whole day away.
function dayFold(section, body, key, day, label, count) {
  const b = el("button", "day-fold");
  b.type = "button";
  b.append(...label, el("span", "day-count", String(count)));
  const show = () => {
    body.hidden = state.closedDays.has(key);
    section.classList.toggle("is-closed", body.hidden);
    b.setAttribute("aria-expanded", String(!body.hidden));
  };
  b.onclick = () => {
    body.hidden ? state.closedDays.delete(key) : state.closedDays.add(key);
    show();
    // Folded from partway down the day: stay at its heading, not in a later day.
    const above = section.getBoundingClientRect().top - $("top").offsetHeight;
    if (above < 0) window.scrollBy({ top: above, behavior: "instant" });
  };
  show();
  return b;
}

// The end of a day's card: what you've hidden that day, closed until you open
// it. Its rows aren't made until then.
function hiddenPart(day, groups) {
  const part = el("section", "day-part day-hidden"), body = el("div");
  const head = el("h4", "part-head"), b = el("button", "part-fold");
  b.type = "button";
  b.append(el("span", "part-name", "Hidden"), el("span", "part-count", String(groups.length)));
  const show = () => {
    const open = state.openHidden.has(day);
    if (open && !body.firstChild) body.append(...inTimeOrder(groups).map((group) => row(group)));
    body.hidden = !open;
    b.setAttribute("aria-expanded", String(open));
  };
  b.onclick = () => { state.openHidden.has(day) ? state.openHidden.delete(day) : state.openHidden.add(day); show(); };
  show();
  head.append(b);
  part.append(head, body);
  return part;
}

// Day → the rows it has, each a list of the same show's times. With joinFilms, a film
// playing at several theaters is one row.
function groupByDay(items, joinFilms = false) {
  const t = today();
  const byDay = new Map();
  for (const e of items) {
    const day = state.tab === "mine" && state.mineShowsPast ? firstDay(e) : (firstDay(e) < t ? t : firstDay(e));
    if (!byDay.has(day)) byDay.set(day, new Map());
    const groups = byDay.get(day);
    let key = e.all_day ? e.id : seriesKey(e);
    if (joinFilms && e.category === "film" && !e.all_day) {
      key = `film|${filmKey(e)}`;
      if (groups.get(key)?.some((x) => isRemake(e, x))) key += `|${filmParts(e.title).year}`;
    }
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(e);
  }
  return byDay;
}

function days(items, { more, reverse = false, anchor = false, fold = false, cards = "", hidden = [], joinFilms = false } = {}) {
  const t = today(), byDay = groupByDay(items, joinFilms), hiddenByDay = groupByDay(hidden);
  const order = [...new Set([...byDay.keys(), ...hiddenByDay.keys()])].sort();
  if (reverse) order.reverse();
  return order.map((day) => {
    const section = el("section", "day");
    if (anchor) section.dataset.day = day;
    const head = el("h3", "day-head" + (day === t ? " is-today" : ""));
    const [name, long] = dayHeading(day), label = [];
    if (name) label.push(el("span", "day-name", name));
    label.push(el("span", "day-long", long));
    const shows = byDay.get(day) || new Map(), groups = [...shows.values()], body = el("div", "day-body");
    body.append(...(fold ? pickedDay(day, shows) : (anchor ? inTimeOrder(groups) : groups).map((group) => row(group, more))));
    if (hiddenByDay.has(day)) body.append(hiddenPart(day, [...hiddenByDay.get(day).values()]));
    if (anchor || cards) head.append(dayFold(section, body, `${cards}${day}`, day, label, groups.length));
    else head.append(...label);
    section.append(head, body);
    return section;
  });
}

function block(title, note, items, options = {}) {
  const wrap = el("section", "block");
  const head = el("h2", "block-head", options.cards && items.length ? undefined : title);
  if (items.length && !options.cards) head.append(el("span", "block-count", String(items.length)));
  wrap.append(head);
  if (!items.length) { wrap.append(el("p", "block-empty", note)); return wrap; }
  const { items: kept, more } = options.collapse ? collapse(items) : { items, more: new Map() };
  const inside = days(kept, { more, reverse: options.reverse, cards: options.cards ? `${title}|` : "" });
  if (!options.cards) { wrap.append(...inside); return wrap; }
  // On Saved, the heading folds the whole block, as on Sources.
  const body = el("div"), b = el("button", "block-fold");
  b.type = "button";
  b.append(el("span", "", title), el("span", "block-count", String(items.length)));
  const show = () => { body.hidden = state.closedBlocks.has(title); b.setAttribute("aria-expanded", String(!body.hidden)); };
  b.onclick = () => { body.hidden ? state.closedBlocks.delete(title) : state.closedBlocks.add(title); show(); };
  show();
  head.append(b);
  body.append(...inside);
  wrap.append(body);
  return wrap;
}

// ------------------------------------------------------------- details

function eventById(id) {
  return state.events.find((x) => x.id === id) || state.history.find((x) => x.id === id);
}

function openDetail(ids, index) {
  state.detail = { ids, index };
  renderDetail();
  if (!$("detail").open) $("detail").showModal();
  $("detailBody").querySelector(".detail-title")?.focus();
}

// A phone's own share sheet, or else the link is copied.
async function shareLink(b, title, url) {
  if (navigator.share && matchMedia("(pointer: coarse)").matches) { try { await navigator.share({ title, url }); } catch { /* closed */ } return; }
  await copyFrom(b, url, "Link copied");
}

function renderDetail() {
  if (!state.detail) return;
  const { ids, index } = state.detail;
  const e = eventById(ids[index]);
  if (!e) { $("detail").close(); return; }
  const flag = state.flags[e.id] || {};
  const past = !e.all_day && new Date(e.start).getTime() < Date.now() - 30 * 60e3;
  const body = $("detailBody");
  body.style.setProperty("--cat", colorOf(e.category));

  const top = el("div", "sheet-head");
  const tag = tagPicker(e);
  const close = el("button", "close", "✕");
  close.type = "button"; close.setAttribute("aria-label", "Close");
  close.onclick = () => $("detail").close();
  top.append(tag, close);
  if (state.detail.tagged) tag.after(el("span", "tag-saved", state.detail.tagged));

  const title = el("h2", "detail-title", e.title);
  title.tabIndex = -1; // focused on open, instead of the ✕ button
  const when = el("p", "detail-when");
  const [name, long] = dayHeading(firstDay(e));
  if (e.all_day) {
    when.textContent = e.end && e.end.slice(0, 10) !== firstDay(e)
      ? `${shortDate(firstDay(e))} – ${shortDate(e.end.slice(0, 10))} · times on the event page`
      : `${name || long} · ${e.end ? "all day" : "check the time with the venue"}`;
  } else when.textContent = `${name ? name + ", " : ""}${long} · ${timeText(e)}`;

  const parts = [top, title, when];
  if (ids.length > 1) {
    // One set of times, or one for each theater.
    const lines = theaterLines(ids.map(eventById).filter(Boolean));
    for (const line of lines) {
      const times = el("div", "time-choices");
      if (lines.length > 1) times.append(el("span", "time-place", theaterName(line[0])));
      for (const x of line) {
        const b = el("button", x === e ? "on" : "", timeText(x));
        b.type = "button";
        b.setAttribute("aria-pressed", String(x === e));
        b.onclick = () => { state.detail.index = ids.indexOf(x.id); renderDetail(); };
        times.append(b);
      }
      parts.push(times);
    }
  }

  const where = el("div", "detail-where");
  where.append(el("strong", "", venueName(e)));
  const address = e.venue.split(",").slice(1).join(",").trim();
  if (address) where.append(el("span", "", address));
  const facts = [areaText(e)];
  const away = distance(e);
  if (away !== null) facts.push(`${milesText(away)} from home`);
  where.append(el("span", "muted", facts.filter(Boolean).join(" · ")));
  parts.push(where);

  const series = state.series.get(seriesKey(e));
  const notes = [];
  if (series) notes.push(`↻ ${series.label}`);
  if (isFavorite(e)) notes.push(favoriteWhy(e) === "series" ? "♥ Favorite series" : "♥ Favorite venue");
  if (state.reasons.get(e.id)) notes.push(state.reasons.get(e.id));
  if (isNew(e)) notes.push("New this week");
  if (e.status === "gone") notes.push("No longer listed by the venue");
  if (notes.length) parts.push(el("p", "detail-notes", notes.join(" · ")));
  if (e.about) parts.push(el("p", "detail-about", e.about));
  if (e.details) parts.push(el("p", "detail-text", e.details));

  const main = el("div", "detail-actions"), adding = addingTo();
  if (adding && e.status !== "gone") {
    const there = dateOn(adding, e);
    main.append(button("action add-here" + (there ? " on" : ""), there ? `✓ On ${adding.title}` : `+ Add to ${adding.title}`, () => putOnList(adding, e)));
    if (canAddEvery(adding, e)) main.append(button("action add-here", "+ Add every date", () => addEvery(adding.id, e)));
  }
  if (e.url) { // one-time events may not have one
    const link = el("a", "action primary event-page", "Event page ↗");
    link.href = e.url; link.target = "_blank"; link.rel = "noopener";
    main.append(link);
  }
  if (!past) {
    const going = el("button", "action" + (flag.going ? " on" : ""), flag.going ? "✓ Going" : "Going");
    going.type = "button";
    going.onclick = () => setFlag(e.id, { going: !flag.going });
    const star = el("button", "action" + (flag.star ? " on" : ""), flag.star ? "★ Saved" : "☆ Save");
    star.type = "button";
    star.onclick = () => setFlag(e.id, { star: !flag.star });
    if (signedIn()) main.append(going, star);
  }
  if (signedIn()) {
    main.append(...thumbs([e], (kind, sign, title, act) => {
      const b = button(`action ${kind}`, sign, act);
      b.title = title;
      b.setAttribute("aria-label", title);
      return b;
    }));
  }
  const cal = dropdown("Add to calendar", false, "action");
  cal.choice("Google Calendar", () => window.open(googleLink(e), "_blank", "noopener"));
  cal.choice("Apple / Outlook (.ics file)", () => downloadIcs(e));
  const route = el("a", "action", "Directions");
  route.href = directionsLink(e); route.target = "_blank"; route.rel = "noopener";
  main.append(cal.menu, route);
  parts.push(main);

  const more = el("div", "detail-more"), share = el("button", "small-button", "Share");
  share.type = "button";
  share.onclick = () => shareLink(share, e.title, eventLink(e.id));
  if (signedIn()) more.append(favMenu(e, series), listMenu(e), hideMenu(e, flag, series));
  else more.append(button("small-button", "Add to list", () => { listsPage.asked = e.id; openList(""); }));
  if (state.onceKeys?.has(e.id)) {
    const change = el("button", "small-button", "Edit");
    change.type = "button";
    change.onclick = () => editByEvent(e.id);
    more.append(change);
  }
  if (state.handKeys?.has(e.source)) {
    const change = el("button", "small-button", "Edit");
    change.type = "button";
    change.onclick = () => editByKey(e.source);
    more.append(change);
  }
  more.append(share);
  parts.push(more);
  syncSoon();
  const dates = datesSection(e);
  if (dates) parts.push(dates);
  body.replaceChildren(...parts);
}

// Every upcoming date of a repeating event, with what's different about each.
// Picking one shows its full details above, to star it, go, or add it.
const DATES_SHOWN = 8;
function datesSection(current) {
  const key = seriesKey(current);
  const all = state.events.filter((x) => seriesKey(x) === key && (x.id === current.id
    || (!(state.flags[x.id] || {}).hide && (x.all_day || new Date(x.start).getTime() >= Date.now() - 30 * 60e3))));
  const byDay = new Map();
  for (const x of all.sort((a, b) => a.start.localeCompare(b.start))) {
    if (!byDay.has(firstDay(x))) byDay.set(firstDay(x), []);
    byDay.get(firstDay(x)).push(x);
  }
  if (byDay.size < 2) return null;

  const varies = (of) => new Set(all.map(of)).size > 1;
  const showDetails = varies((x) => x.details || ""), showAbout = varies((x) => x.about || "");
  const extra = (x) => {
    const details = showDetails ? x.details || "" : "";
    return [details, showAbout ? x.about : "", x.status === "gone" ? "No longer listed" : ""].filter(Boolean).join(" · ");
  };

  const section = el("section", "dates");
  section.append(el("h3", "", `All dates (${byDay.size})`));
  const list = el("ul", "date-list");
  const days = [...byDay];
  const at = days.findIndex(([day]) => day === firstDay(current));
  const limit = state.detail.allDates ? days.length : Math.max(DATES_SHOWN, at + 1);
  const year = today().slice(0, 4);
  for (const [day, showings] of days.slice(0, limit)) {
    const li = el("li", day === firstDay(current) ? "on" : "");
    const times = el("span", "date-times");
    for (const x of showings) {
      const flag = state.flags[x.id] || {};
      const text = x.all_day ? (x.end && x.end.slice(0, 10) !== day ? `to ${shortDate(x.end.slice(0, 10))}` : dayText(x)) : timeText(x);
      const b = el("button", x.id === current.id ? "on" : "", `${flag.going ? "✓ " : flag.star ? "★ " : ""}${text}`);
      b.type = "button";
      b.setAttribute("aria-label", `${shortDay(day)}, ${text}${flag.going ? ", going" : flag.star ? ", saved" : ""}`);
      if (x.id === current.id) b.setAttribute("aria-current", "date");
      b.onclick = () => {
        state.detail = { ...state.detail, ids: showings.map((y) => y.id), index: showings.indexOf(x), tagged: "" };
        renderDetail();
        $("detail").scrollTop = 0; $("detailBody").scrollTop = 0;
        $("detailBody").querySelector(".detail-title").focus({ preventScroll: true });
      };
      times.append(b);
    }
    li.append(el("span", "date-day", shortDay(day) + (day.slice(0, 4) === year ? "" : `, ${day.slice(0, 4)}`)), times);
    const notes = [...new Set(showings.map(extra).filter(Boolean))];
    // Showings that differ within a day say which time each note is about.
    const lines = notes.length > 1 ? showings.filter(extra).map((x) => `${timeText(x)}: ${extra(x)}`) : notes;
    for (const line of lines) li.append(el("span", "date-note", line));
    list.append(li);
  }
  section.append(list);
  if (limit < days.length) {
    const b = el("button", "small-button", `Show all ${days.length} dates`);
    b.type = "button";
    b.onclick = () => { state.detail.allDates = true; renderDetail(); };
    section.append(b);
  }
  return section;
}

// "♡ Favorite": the series and/or the venue.
function favMenu(e, series) {
  const venue = venueName(e), key = seriesKey(e);
  const seriesOn = state.favSeries.has(key), venueOn = state.favVenues.has(venue);
  const { menu, choice } = dropdown(seriesOn || venueOn ? "♥ Favorite" : "♡ Favorite", seriesOn || venueOn);
  choice(seriesOn ? "Unfavorite this show" : series ? `Favorite this show (${series.label.toLowerCase()})` : "Favorite this show (and future dates)",
    () => toggleFavorite("series", key));
  choice(venueOn ? `Unfavorite ${venue}` : `Favorite everything at ${venue}`, () => toggleFavorite("venue", venue));
  return menu;
}

function hideMenu(e, flag, series) {
  const venue = venueName(e), key = seriesKey(e);
  const seriesOff = state.hiddenSeries.has(key), venueOff = state.hiddenVenues.has(venue);
  const { menu, choice } = dropdown(isHidden(e) ? "Hidden" : "Hide", isHidden(e));
  if (!isKept(e)) choice(flag.hide ? "Unhide this event" : "Hide this event", () => {
    if (flag.hide) unhideRow([e]);
    else hideRow([e]);
  });
  const that = sameDay(e);
  if (that.length > 1) choice(`Hide on ${shortDay(firstDay(e))} (all ${that.length} times)`, () => hideRow(that));
  if (e.category === "film") {
    const saved = hiddenFilm(e);
    choice(saved ? "Unhide this film" : "Hide at all theaters", () => toggleHidden("film", saved || filmName([e])));
  }
  if (series) choice(seriesOff ? "Unhide this series" : `Hide this series (${series.label.toLowerCase()})`, () => toggleHidden("series", key));
  choice(venueOff ? `Unhide all from ${venue}` : `Hide all from ${venue}`, () => toggleHidden("venue", venue));
  const kind = categoryName(e.category);
  choice(state.favOnly.has(e.category) ? `Show ${kind} from everywhere` : `Only show ${kind} from my favorites`, () => toggleFavOnly(e.category));
  return menu;
}

// A small button-and-list menu.
function dropdown(text, on, buttonClass = "small-button") {
  const menu = el("div", "hide-menu" + (on ? " on" : ""));
  const toggle = el("button", `menu-toggle opens-menu ${buttonClass}`, text);
  toggle.type = "button";
  toggle.setAttribute("aria-haspopup", "menu");
  toggle.setAttribute("aria-expanded", "false");
  const list = el("div", "menu-list");
  list.setAttribute("role", "menu");
  list.hidden = true;
  const setOpen = (open) => {
    list.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open && list.getBoundingClientRect().right > innerWidth - 8) list.classList.add("right"); // keep it on the screen
  };
  toggle.onclick = (event) => { event.stopPropagation(); closeMenus(menu); setOpen(list.hidden); };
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

// The category in an event's details. The owner can tap it to correct it, for
// every date of that show; events added by hand have it in their Edit form.
function tagPicker(e) {
  const words = (key, name) => [groupOf(key), name].filter(Boolean).join(" › ");
  const tag = tagOf(e.category, words(e.category, e.category_name));
  if (!document.body.classList.contains("admin") || state.handKeys?.has(e.source) || state.onceKeys?.has(e.id)) return tag;
  const select = el("select");
  select.setAttribute("aria-label", "Category: change it if it's wrong");
  const option = (value, name) => { const o = el("option", "", name); o.value = value; return o; };
  for (const [name, keys] of categoryGroups()) {
    const group = el("optgroup");
    group.label = name || "Other";
    group.append(...keys.filter((k) => state.categoryInfo[k]).map((k) => option(k, categoryName(k))));
    select.append(group);
  }
  if (e.auto_category) select.append(option("", `Automatic (${categoryName(e.auto_category)})`));
  select.value = e.category;
  select.onchange = async () => {
    select.disabled = true;
    try {
      const { ids } = await send("/api/tag", "POST", { id: e.id, category: select.value });
      const shown = state.events.filter((x) => ids.includes(x.id));
      for (const x of shown) {
        const automatic = x.auto_category || x.category;
        x.category = select.value || automatic;
        x.category_name = categoryName(x.category);
        x.auto_category = select.value ? automatic : null;
      }
      forgetSearch(state.events);
      state.detail.tagged = shown.length > 1 ? `Saved for ${shown.length === 2 ? "both" : `all ${shown.length}`} dates` : "Saved";
      render();
    } catch (error) { state.detail.tagged = error.message; }
    renderDetail();
    $("detailBody").querySelector(".tag select")?.focus({ preventScroll: true });
  };
  tag.classList.add("can-change");
  tag.append(select);
  return tag;
}

function closeMenus(except) {
  for (const m of document.querySelectorAll(".hide-menu")) if (m !== except && m.close) m.close();
}
document.addEventListener("click", (event) => {
  for (const m of document.querySelectorAll(".hide-menu")) if (!m.contains(event.target) && m.close) m.close();
});

// ------------------------------------------------------------- week strip

function buildWeek() {
  const show = state.tab === "all" && state.display === "list" && !["tonight", "today", "tomorrow", "weekend", "later", "custom"].includes(state.date);
  $("week").hidden = !show;
  if (!show) return;
  const present = new Set([...document.querySelectorAll("#list .day[data-day]")].map((s) => s.dataset.day));
  const t = today();
  const buttons = [];
  for (let i = 0; i < (state.longWeek ? 14 : 7); i++) {
    const day = addDays(t, i);
    const d = new Date(day + "T12:00:00Z");
    const b = el("button", "wk" + (present.has(day) ? "" : " empty"));
    b.type = "button";
    b.dataset.day = day;
    b.append(el("span", "wk-name", i === 0 ? "Today" : d.toLocaleDateString("en-US", { weekday: "short", timeZone: "UTC" })),
      el("span", "wk-num", String(d.getUTCDate())));
    b.setAttribute("aria-label", d.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" }));
    b.onclick = () => jumpTo(day);
    buttons.push(b);
  }
  // "Later ›": first the second week, then everything after it.
  const later = el("button", "wk wk-later", "Later ›");
  later.type = "button";
  later.setAttribute("aria-label", state.longWeek ? "Events after two weeks" : "Show the second week");
  later.onclick = () => {
    if (state.longWeek) { setRange("later"); return; }
    state.longWeek = true;
    buildWeek();
    jumpTo(addDays(today(), 7));
  };
  buttons.push(later);
  $("week").replaceChildren(...buttons);
  markWeek();
}

function jumpTo(day) {
  const sections = [...document.querySelectorAll("#list .day[data-day]")];
  const target = sections.find((s) => s.dataset.day >= day);
  if (!target) return;
  if (target.classList.contains("is-closed")) target.querySelector(".day-fold").click();
  window.scrollTo({ top: target.getBoundingClientRect().top + window.scrollY - $("top").offsetHeight + 1, behavior: "smooth" });
}

// Highlight the day at the top of the list as you scroll.
function markWeek() {
  if (state.tab !== "all" || state.display !== "list") return;
  const line = $("top").getBoundingClientRect().bottom + 4;
  const sections = document.querySelectorAll("#list .day[data-day]");
  let current = sections[0]?.dataset.day || today(); // not today once today is over
  for (const s of sections) {
    if (s.getBoundingClientRect().top <= line) current = s.dataset.day; else break;
  }
  if (!state.longWeek && current > addDays(today(), 6)) { state.longWeek = true; buildWeek(); return; } // scrolled into the second week
  for (const b of $("week").children) b.classList.toggle("on", b.dataset.day === current);
  const on = $("week").querySelector(".on");
  if (on) {
    const strip = $("week");
    const left = on.offsetLeft - strip.offsetLeft;
    const nextWeek = [...strip.children].indexOf(on) >= 7 && strip.scrollLeft < strip.children[7].offsetLeft - strip.offsetLeft - 9; // show the second week whole
    if (nextWeek || left < strip.scrollLeft || left + on.offsetWidth > strip.scrollLeft + strip.clientWidth) {
      strip.scrollTo({ left: left - 8, behavior: "smooth" });
    }
  }
}
let scrollQueued = false;
window.addEventListener("scroll", () => {
  if (scrollQueued) return;
  scrollQueued = true;
  requestAnimationFrame(() => { scrollQueued = false; markWeek(); });
}, { passive: true });

// --------------------------------------------------------------- render

function shortDay(day) {
  return new Date(day + "T12:00:00Z").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
}

// From Somewhere: All, showing just that venue (or show), hidden or not.
// That tab's own search and choices stay put.
const allHiddenAt = (name) => state.hiddenVenues.has(name) || state.events.filter((e) => nameKey(venueName(e)) === nameKey(name)).every(isHidden);
function showVenue(name, { venue = name, showHidden = allHiddenAt(name), city = "" } = {}) {
  if (state.tab !== "all") swapFilters(state.tab, "all");
  state.tab = "all";
  state.display = "list";
  Object.assign(state, noFilters(), { search: name, venue, showHidden, areas: new Set(city ? [cityKey(city)] : []) });
  syncFilters();
  setTab("all");
  window.scrollTo(0, 0);
}
// The city of a row under Somewhere, if another city has a venue by the same name.
function cityApart(v) {
  const cities = new Set(v.events.map((e) => e.city));
  return cities.size === 1 && v.city && state.events.some((e) => e.city && e.city !== v.city && nameKey(venueName(e)) === nameKey(v.name)) ? v.city : "";
}

const countText = (n, what) => `${n.toLocaleString("en-US")} ${what}${n === 1 ? "" : "s"}`;

function note(text, button, act) {
  const p = el("p", "range-note", text + " ");
  const b = el("button", "clear-link", button);
  b.type = "button";
  b.onclick = act;
  p.append(b);
  return p;
}
function setRange(date) {
  state.date = date;
  filtersChanged();
  window.scrollTo(0, 0);
}

// Why nothing matches on the chosen dates, and the way out; null if no date would help.
function missNote() {
  if (state.date === "tonight" && state.timeTo < EVENING) {
    return note("Tonight starts at 5 PM, so nothing is on at the time you picked.", "Show all of today", () => setRange("today"));
  }
  const others = state.events.filter((e) => passesFilters(e, { anyDate: true })).length;
  if (others && state.date === "tonight") return note("Nothing tonight.", "See what's next", () => setRange("upcoming"));
  return others ? note(`Nothing ${dateWords()}, but ${countText(others, "event")} on other dates.`, "Show all dates", () => setRange("")) : null;
}

function clearSearch() {
  Object.assign(state, { search: "", venue: "" });
  filtersChanged();
  $("search").focus({ preventScroll: true });
}

// Nothing on any date: what's in the way, and the way out.
function nothingNote() {
  const { search, venue } = state;
  const found = venue ? state.events.filter((e) => nameKey(venueName(e)) === nameKey(venue)) : searchEvents(state.events, search) && [...searchEvents(state.events, search).events];
  const what = venue ? `at ${venue}` : `that matches “${search.trim()}”`;
  const again = (more) => { Object.assign(state, startFilters(state.tab), { search, venue }, more); filtersChanged(); };
  if (!found) return note("Nothing matches these filters on any date.", "Clear filters", clearFilters);
  if (!found.length) {
    return venue ? note(`Nothing is listed ${what} right now.`, "See all venues", () => { state.prefs = "venues"; setTab("venues"); window.scrollTo(0, 0); })
      : note(`Nothing matches “${search.trim()}” on any date.`, "Clear search", clearSearch);
  }
  if (!state.showHidden && found.every(isHidden)) return note(`Everything ${what} is hidden.`, "Show it anyway", () => again({ date: "", showHidden: true }));
  if (!Object.values(filterValues()).some(Boolean)) return note(`Nothing ${what} is still to come.`, "Clear search", clearSearch);
  return note(`Nothing ${what} fits these filters, on any date.`, "Clear the filters, keep the search", () => again(venue ? { date: "" } : {}));
}

// "Showing results for karaoke", under the count, when what was typed is misspelled.
function showSpelling() {
  const lists = state.tab === "all" ? [state.events] : state.tab === "mine" ? [state.events, state.history] : [];
  const instead = !state.venue && lists.map((events) => searchEvents(events, state.search)?.instead).find(Boolean);
  $("searchNote").hidden = !instead;
  $("searchNote").textContent = instead ? `Showing results for ${instead}` : "";
}

// The All tab. Near dates: each day starts with a few picked events. Later: one-off
// shows first, then runs, with weekly events left out until asked for.
function allContent(shown) {
  if (state.date === "later") {
    const oneOff = [], runs = [], weekly = [];
    for (const e of shown) {
      const s = state.series.get(seriesKey(e));
      if (!state.search && regular(e) === "weekly") weekly.push(e);
      else (!s || s.count <= 3 ? oneOff : runs).push(e);
    }
    const content = [];
    if (oneOff.length) content.push(block("One-off shows", "", oneOff));
    if (runs.length) content.push(block("Runs and repeating shows", "", runs, { collapse: true }));
    if (weekly.length && state.laterWeekly) content.push(block("Weekly events", "", weekly, { collapse: true }));
    if (weekly.length) {
      content.push(note(`${countText(weekly.length, "weekly date")} ${state.laterWeekly ? "shown" : "left out"}.`,
        state.laterWeekly ? "Leave them out" : "Show them", () => { state.laterWeekly = !state.laterWeekly; render(); }));
    }
    return content;
  }
  // Asking for something in particular (a search, a category) unfolds it.
  const { items, more } = nearDates() ? { items: shown } : collapse(shown);
  const hidden = signedIn() && !state.showHidden ? state.events.filter((e) => isHidden(e) && passesFilters(e, { evenHidden: true })) : [];
  const content = days(items, { more, hidden, anchor: true, joinFilms: joinsFilms(), fold: nearDates() && !state.search && !state.categories.size });
  if (state.date === "upcoming" && shown.length && !state.events.some((e) => firstDay(e) <= today() && !isHidden(e) && e.status !== "gone")) {
    content.unshift(el("p", "today-over", `${new Date().getHours() >= 17 ? "Nothing left tonight" : "Nothing listed today"}. Here's what's next.`));
  }
  if (state.date) {
    if (!shown.length && missNote()) return [missNote(), ...content];
    const others = state.events.filter((e) => passesFilters(e, { anyDate: true })).length - shown.length;
    const narrowed = state.search || Object.values(filterValues()).some(Boolean);
    if (others > 0) {
      const what = `${countText(others, "more event")}${narrowed ? " like this" : ""} on other dates.`;
      content.push(!narrowed && state.date === "upcoming" ? note(what, "See later events", () => setRange("later"))
        : note(what, "Show all dates", () => setRange("")));
    }
  }
  return content;
}

// Drawing the list again replaces its buttons, so the keyboard goes back to the same place
// in the same day: rows stay where they are, or the next one has moved up.
function keepFocus(list, draw) {
  const at = document.activeElement, day = list.contains(at) && at.closest(".day[data-day]")?.dataset.day;
  const inDay = () => [...(list.querySelector(`.day[data-day="${day}"]`)?.querySelectorAll("button, [tabindex]") || [])].filter((x) => !x.closest("[hidden]"));
  const place = day ? inDay().indexOf(at) : -1;
  draw();
  if (place < 0) return;
  const now = inDay();
  now[Math.min(place, now.length - 1)]?.focus({ preventScroll: true });
}

function render() {
  rememberFilters();
  clearTimeout(address.later);
  address.later = setTimeout(stampFilters, 400); // once typing pauses
  showFilterBar();
  // Near dates show everything on each day, so there's nothing to fold by series.
  $("repeats").hidden = state.tab !== "all" || state.display === "map" || nearDates();
  $("ranges").hidden = state.tab !== "all";
  const picked = state.date !== "upcoming";
  for (const b of $("ranges").querySelectorAll(":scope > button")) {
    const on = b.id === "pickDates" ? picked : b.dataset.v === state.date;
    b.classList.toggle("on", on);
    b.setAttribute(b.id === "pickDates" ? "aria-current" : "aria-pressed", String(on));
  }
  $("pickedDates").textContent = picked ? pickedDates()[0] : "Pick dates";
  $("pickDates").setAttribute("aria-label", picked ? `Dates: ${pickedDates()[0]}. Pick dates` : "Pick dates");
  for (const b of $("repeats").querySelectorAll("button")) {
    const on = (b.dataset.v === "next") === state.nextOnly;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  }
  $("display").hidden = state.tab !== "all";
  for (const b of $("display").querySelectorAll("button")) {
    const on = b.dataset.v === state.display;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  }
  const asMap = state.tab === "all" && state.display === "map";
  $("mapView").hidden = !asMap;
  // Sources has its own search and choices, so the shared ones go.
  const prefs = state.tab === "venues", suggesting = state.tab === "suggest";
  const listing = state.tab === "lists";
  if (!listing) { listsPage.drawn = ""; document.title = PAGE_TITLE; }
  $("finder").hidden = prefs || suggesting || listing;
  showSaved();
  $("listsView").hidden = !listing;
  $("suggestView").hidden = !suggesting;
  $("list").hidden = suggesting || listing;
  $("prefs").hidden = !prefs;
  $("hiddenShown").hidden = !state.showHidden || prefs;
  showSpelling();
  const list = $("list");
  if (suggesting) {
    $("count").textContent = "";
    $("clearFilters").hidden = $("hiddenShown").hidden = true;
    setStatus("");
    showSuggest();
    buildWeek();
    return;
  }
  if (listing) {
    list.replaceChildren();
    renderLists();
    buildWeek();
    if ($("detail").open) renderDetail();
    return;
  }
  if (state.tab === "venues") {
    $("count").textContent = "";
    $("clearFilters").hidden = true;
    renderPrefs();
    buildWeek();
    if ($("detail").open) renderDetail();
    return;
  }
  const shown = state.events.filter((e) => passesFilters(e));
  if (asMap) {
    list.replaceChildren();
    buildWeek();
    setStatus("");
    if (window.drawMap) drawMap(shown); // map.js; it draws itself once it has loaded
    if ($("detail").open) renderDetail();
    return;
  }
  $("count").textContent = state.tab === "all" && state.events.length ? `${countText(shown.length, "event")} ${dateWords()}` : "";
  let content = [];
  if (state.tab === "all") {
    content = allContent(shown);
    if (!shown.length && !content.length && state.events.length) content = [nothingNote()];
    const passed = passedNote();
    if (passed) content.unshift(passed);
    content.unshift(...balanceLine());
    setStatus("");
  } else if (state.tab === "foryou") {
    suggest();
    const fresh = shown.filter(isNew);
    const picks = shown.filter((e) => state.reasons.has(e.id) && !isNew(e));
    content = [
      block("New this week", "Nothing new in the past week.", fresh, { collapse: true }),
      block("Suggested for you", "Save or favorite a few things, or mark them Going, and suggestions show up here.", picks),
    ];
    setStatus("");
  } else if (state.tab === "mine") {
    const flagOf = (e) => state.flags[e.id] || {};
    const going = shown.filter((e) => flagOf(e).going);
    const starred = shown.filter((e) => flagOf(e).star && !flagOf(e).going);
    const favs = shown.filter((e) => isFavorite(e) && !flagOf(e).star && !flagOf(e).going);
    const past = state.history.filter((e) => passesFilters(e, { history: true }));
    content = [
      block("Going", "Open an event and tap Going.", going, { cards: true }),
      block("Saved", "Open an event and tap Save, or tap 👍 on one and then Save it too.", starred, { cards: true }),
      block("Favorites", "Open an event and use Favorite for a show or venue, or ♡ a venue under Somewhere.", favs, { collapse: true, cards: true }),
    ];
    state.mineShowsPast = true;
    content.push(block("Been to", "Events you marked Going show up here afterwards.", past, { reverse: true, cards: true }));
    state.mineShowsPast = false;
    if (state.search.trim() && ![going, starred, favs, past].some((items) => items.length)) {
      content = [note(`Nothing you've saved matches “${state.search.trim()}”.`, "Clear search", clearSearch)];
    }
    setStatus("");
  }
  keepFocus(list, () => list.replaceChildren(...content));
  buildWeek();
  if ($("detail").open) renderDetail();
}

// Keep the pinned day headings just under the header, whatever its height.
function trackHeader() {
  const set = () => document.documentElement.style.setProperty("--head", $("top").offsetHeight + "px");
  new ResizeObserver(set).observe($("top"));
  set();
}

// ------------------------------------------------------------ controls

async function setTab(tab) {
  closePops();
  if (tab !== state.tab) swapFilters(state.tab, tab);
  if (tab !== state.tab) address.scroll[wantedPlace().route] = window.scrollY;
  state.tab = tab;
  syncSoon();
  if (tab === "mine" && !state.historyLoaded) {
    try { state.history = (await api("/api/history")).events; state.historyLoaded = true; }
    catch (error) { setStatus(error.message); }
  }
  render();
}
$("savedSections").onclick = (event) => {
  const b = event.target.closest("button");
  if (!b) return;
  if (b.dataset.v === "lists") openList(""); else { setTab("mine"); window.scrollTo(0, 0); }
};
$("views").onclick = (event) => {
  const button = event.target.closest("button");
  if (button) { setTab(button.dataset.view); window.scrollTo(0, 0); }
};

// Filter menus: one open at a time, under its button (full width on phones).
function closePops() {
  $("popDates").hidden = true;
  $("pickDates").setAttribute("aria-expanded", "false");
  for (const b of $("filterbar").querySelectorAll(".filter")) {
    b.setAttribute("aria-expanded", "false");
    $(b.dataset.pop).hidden = true;
  }
}
for (const b of $("filterbar").querySelectorAll(".filter")) {
  b.onclick = () => {
    const pop = $(b.dataset.pop), opening = pop.hidden;
    closePops(); closeMenus();
    if (!opening) return;
    syncFilters();
    if (pop.id === "popCategory") buildCategories();
    if (pop.id === "popWhere") buildAreas();
    pop.hidden = false;
    b.setAttribute("aria-expanded", "true");
    pop.style.left = `${Math.max(0, Math.min(b.offsetLeft, $("finder").clientWidth - pop.offsetWidth))}px`;
  };
}
$("pickDates").onclick = () => {
  const opening = $("popDates").hidden;
  closePops(); closeMenus();
  if (!opening) return;
  syncFilters();
  $("popDates").hidden = false;
  $("pickDates").setAttribute("aria-expanded", "true");
};
// The menus redraw as you pick, so use the path from when the tap happened.
document.addEventListener("click", (event) => { if (!event.composedPath().some((x) => x === $("filterbar") || x === $("ranges"))) closePops(); });
document.addEventListener("keydown", (event) => {
  const open = event.key === "Escape" && $("filterbar").querySelector('.filter[aria-expanded="true"]');
  if (open) { closePops(); open.focus(); }
  else if (event.key === "Escape" && !$("popDates").hidden) { closePops(); $("pickDates").focus(); }
});
$("categoryList").onclick = (event) => {
  const b = event.target.closest("button"); if (!b) return;
  const { key, act, city: group } = b.dataset;
  if (group) {
    state.openCities.has(group) ? state.openCities.delete(group) : state.openCities.add(group);
    buildCategories();
    return;
  }
  if (key.startsWith("group|")) pickGroup(categoryGroups().get(key.slice(6)) || [], act);
  else pick(state.categories, state.notCategories, key, act);
  filtersChanged();
};

function syncFilters() {
  $("search").value = state.search;
  $("dateFrom").value = state.dateFrom; $("dateTo").value = state.dateTo;
  for (const b of $("dateSeg").children) {
    b.classList.toggle("on", b.dataset.v === state.date);
    b.setAttribute("aria-pressed", String(b.dataset.v === state.date));
  }
  showTimes();
  $("distance").value = state.maxMiles ? String(state.maxMiles) : "";
  $("distance").disabled = !state.home;
  $("distanceHint").hidden = Boolean(state.home);
}
const filtersChanged = () => { syncFilters(); render(); };
$("ranges").onclick = (event) => {
  const b = event.target.closest("button[data-v]"); if (!b) return;
  const fromMenu = $("popDates").contains(b);
  Object.assign(state, { dateFrom: "", dateTo: "" });
  closePops();
  setRange(b.dataset.v);
  if (fromMenu) $("pickDates").focus({ preventScroll: true });
};
// A from/to range: the menu stays open for the second date. If one passes the other,
// the one just changed wins and the other moves to the same day.
for (const id of ["dateFrom", "dateTo"]) {
  $(id).onchange = (event) => {
    state[id] = event.target.value;
    const other = id === "dateFrom" ? "dateTo" : "dateFrom";
    if (state[id] && state.dateFrom && state.dateTo && state.dateFrom > state.dateTo) state[other] = state[id];
    state.date = state.dateFrom || state.dateTo ? "custom" : "upcoming";
    filtersChanged();
  };
}
// The Time slider: two handles on one bar, at least half an hour apart. The words
// follow the drag; the list catches up when you let go.
function showTimes() {
  const words = timeWords() || "Any time";
  const share = (m) => (m - DAY_START) / (DAY_END - DAY_START);
  $("timeWords").textContent = words;
  $("timeClear").disabled = !timeWords();
  for (const id of ["timeFrom", "timeTo"]) {
    $(id).value = state[id];
    $(id).setAttribute("aria-valuetext", words);
  }
  $("timeBar").style.setProperty("--from", share(state.timeFrom));
  $("timeBar").style.setProperty("--to", share(state.timeTo));
}
for (const id of ["timeFrom", "timeTo"]) {
  $(id).oninput = (event) => {
    const m = Number(event.target.value);
    state[id] = id === "timeFrom" ? Math.min(m, state.timeTo - 30) : Math.max(m, state.timeFrom + 30);
    showTimes();
  };
  $(id).onchange = filtersChanged;
}
$("timeClear").onclick = () => {
  Object.assign(state, { timeFrom: DAY_START, timeTo: DAY_END });
  filtersChanged();
  $("timeFrom").focus({ preventScroll: true }); // the button just switched off
};
$("areaFilter").onclick = (event) => {
  const b = event.target.closest("button"); if (!b) return;
  if (b.dataset.city) {
    const { city } = b.dataset;
    state.openCities.has(city) ? state.openCities.delete(city) : state.openCities.add(city);
    buildAreas();
    return;
  }
  pickArea(b.dataset.key, b.dataset.act);
  filtersChanged();
};
$("distance").onchange = (event) => { state.maxMiles = Number(event.target.value) || 0; filtersChanged(); };
// Repeating events: just the next date, or every date. Always on screen in the All tab.
$("repeats").onclick = (event) => {
  const b = event.target.closest("button"); if (!b) return;
  state.nextOnly = b.dataset.v === "next";
  localStorage.setItem("nextOnly", state.nextOnly ? "1" : "0");
  render();
};
// Sources: which section, and the venue list's own choices.
$("prefsSections").onclick = (event) => { const b = event.target.closest("button"); if (!b) return; state.prefs = b.dataset.v; render(); syncSoon(); window.scrollTo(0, 0);
  if (b.dataset.v === "hand") loadSources().catch((error) => setStatus(error.message)); };
$("hiddenSearch").oninput = (event) => { state.hiddenSearch = event.target.value; render(); };
$("venueSearch").oninput = (event) => { state.venueSearch = event.target.value; render(); };
$("venuesSort").onclick = (event) => {
  const b = event.target.closest("button");
  if (!b) return;
  state.venuesSort = b.dataset.v;
  localStorage.setItem("venuesSort", state.venuesSort);
  render();
};
$("venuesBy").onclick = (event) => {
  const b = event.target.closest("button"); if (!b) return;
  state.venuesBy = b.dataset.v;
  localStorage.setItem("venuesBy", state.venuesBy);
  render();
};
// All, as a list or a map. The map's code loads the first time it's opened.
let mapCode = null;
$("display").onclick = (event) => {
  const b = event.target.closest("button"); if (!b) return;
  state.display = b.dataset.v;
  render();
  if (state.display !== "map" || mapCode) return;
  mapCode = document.createElement("script");
  mapCode.src = "map.js";
  mapCode.onload = () => render();
  mapCode.onerror = () => { mapCode = null; state.display = "list"; render(); setStatus("The map couldn't load. Try again in a moment."); };
  document.head.append(mapCode);
};
$("clearFilters").onclick = clearFilters;

// Sheets close with ✕, Done, Escape, or a tap outside.
for (const sheet of [$("detail")]) {
  sheet.addEventListener("click", (event) => {
    if (event.target === sheet || event.target.closest("[data-close]")) sheet.close();
  });
}
$("detail").addEventListener("close", () => { state.detail = null; document.body.append($("toast")); });

// Light or dark. Light until you pick; the script in the page's head applies it
// before anything is drawn. The map redraws itself on "themechange".
const isDark = () => document.documentElement.dataset.theme === "dark";
function setTheme(dark) {
  if (dark) document.documentElement.dataset.theme = "dark";
  else delete document.documentElement.dataset.theme;
  $("themeButton").setAttribute("aria-pressed", String(dark));
  $("themeButton").title = `Switch to ${dark ? "light" : "dark"} mode`;
  for (const word of document.querySelectorAll(".theme-word")) word.textContent = dark ? "Light mode" : "Dark mode";
  document.dispatchEvent(new Event("themechange"));
}
setTheme(isDark());
$("themeButton").onclick = $("themeMenu").onclick = $("themePhone").onclick = () => {
  setTheme(!isDark());
  try { localStorage.setItem("theme", isDark() ? "dark" : "light"); } catch { /* not remembered */ }
};
window.addEventListener("storage", (event) => { if (event.key === "theme") setTheme(event.newValue === "dark"); }); // changed in another tab

// Account menu, and the Sign in panel shown instead of it to visitors (on phones,
// under a gear, with How this works and the light/dark switch)
for (const menu of [$("accountMenu"), $("signin")]) {
  const toggle = menu.querySelector(".menu-toggle"), list = menu.querySelector(".menu-list");
  const setOpen = (open) => { list.hidden = !open; toggle.setAttribute("aria-expanded", String(open)); };
  toggle.onclick = (event) => { event.stopPropagation(); closeMenus(menu); setOpen(list.hidden); };
  menu.close = () => setOpen(false);
  for (const b of list.querySelectorAll("button")) b.addEventListener("click", () => setOpen(false));
}

// A new search looks at what isn't hidden, even after opening something hidden.
$("search").onfocus = () => searchIndex(state.events); // ready before the first letter
$("search").oninput = (event) => { Object.assign(state, { search: event.target.value, venue: "", showHidden: false }); render(); };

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
  const inSeries = (key) => (x) => nameKey(seriesKey(x)) === nameKey(key);
  for (const key of state.favSeries) {
    const e = state.events.find(inSeries(key));
    if (e && !liked.some(inSeries(key))) liked.push(e);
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
  // What you've hidden (events, series and films; whole venues are simply left out).
  const hiddenOnes = [];
  for (const [id, flag] of Object.entries(state.flags)) {
    const e = flag.hide && state.events.find((x) => x.id === id);
    if (e) hiddenOnes.push(e);
  }
  for (const key of state.hiddenSeries) {
    const e = state.events.find(inSeries(key));
    if (e) hiddenOnes.push(e);
  }
  for (const saved of state.hiddenFilms) {
    const e = state.events.find((x) => hiddenFilm(x) === saved);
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

// Venues gathered from events: one entry per venue and, if `byType`, per event type.
function gatherVenues(items, byType) {
  const venues = new Map();
  for (const e of items) {
    const name = venueName(e);
    const key = byType ? `${e.category}|${name}` : `${name}|${e.city || ""}`;
    const v = venues.get(key) || { name, events: [], sources: new Set(), types: new Map(), category: e.category, city: e.city, hood: e.neighborhood };
    v.events.push(e); v.sources.add(e.source);
    v.types.set(e.category, (v.types.get(e.category) || 0) + 1);
    v.city ||= e.city; v.hood ||= e.neighborhood;
    venues.set(key, v);
  }
  return [...venues.values()].sort((a, b) => b.events.length - a.events.length || a.name.localeCompare(b.name));
}

// How venues are ordered within each group. Visitors have no favorites to sort by.
const venueSort = () => (["name", "next"].includes(state.venuesSort) || (state.venuesSort === "fav" && signedIn()) ? state.venuesSort : "most");
function sortVenues(venues) {
  const by = venueSort(), byName = (a, b) => a.name.localeCompare(b.name);
  if (by === "name") return venues.sort(byName);
  if (by === "next") {
    // Something already running counts as on today. An all-day event comes first on its day.
    const midnight = (day) => Date.parse(`${day}T05:00:00Z`); // in Boston, near enough
    const when = (e) => (firstDay(e) < today() ? midnight(today()) : e.all_day ? midnight(firstDay(e)) : Date.parse(e.start));
    const next = new Map(venues.map((v) => [v, Math.min(...v.events.map(when))]));
    return venues.sort((a, b) => next.get(a) - next.get(b) || byName(a, b));
  }
  if (by === "fav") return venues.sort((a, b) => state.favVenues.has(b.name) - state.favVenues.has(a.name)); // then most events
  return venues;
}

// One venue. The row opens its events; Favorite and Hide are at the end.
function venueItem(v, note) {
  const first = v.events.map(firstDay).sort()[0], next = first < today() ? today() : first;
  const item = el("div", "venue-item");
  item.setAttribute("role", "button"); item.tabIndex = 0;
  item.onkeydown = (event) => { if (event.key === "Enter" && event.target === item) showVenue(v.name, { city: cityApart(v) }); };
  const main = el("span", "venue-main");
  main.append(el("span", "venue-name", v.name), el("span", "venue-area", note));
  // Favorite / Hide right on the row; the rest of the row opens the venue's events.
  const fav = state.favVenues.has(v.name);
  const hidden = state.hiddenVenues.has(v.name);
  const action = (text, cls, pressed, label, run) => {
    const b = el("button", `venue-action ${cls}` + (pressed ? " on" : ""), text);
    b.type = "button";
    b.setAttribute("aria-pressed", String(pressed));
    b.setAttribute("aria-label", label);
    b.onclick = (event) => { event.stopPropagation(); run(); };
    return b;
  };
  const actions = el("span", "venue-actions mine-only");
  actions.append(
    action(fav ? "♥ Favorited" : "♡ Favorite", "fav", fav, `${fav ? "Unfavorite" : "Favorite"} ${v.name}`, () => toggleFavorite("venue", v.name)),
    action(hidden ? "Unhide" : "Hide", "hide", hidden, `${hidden ? "Unhide" : "Hide"} ${v.name}`, () => toggleHidden("venue", v.name)),
  );
  const facts = el("span", "venue-facts",
    `${v.events.length} event${v.events.length === 1 ? "" : "s"} · next ${shortDay(next)}`);
  const series = new Set(v.events.map(seriesKey).filter((k) => state.series.get(k)?.weekly));
  if (series.size) facts.append(el("span", "repeat", " ↻ weekly"));
  item.append(main, facts, el("span", "venue-source", [...v.sources].join(", ")), actions);
  item.onclick = () => showVenue(v.name, { city: cityApart(v) });
  return item;
}

// A group's venues, under neighborhood headings if given.
// Groups in Sources fold away, and this browser remembers which. While
// venues are being searched or filtered every match starts out showing, and
// folding then lasts only until the search or filter changes.
const folded = new Set((() => { try { return JSON.parse(localStorage.getItem("folded")) || []; } catch { return []; } })());
const foldedNow = new Set();
let foldedFor = "";
function foldedSet() {
  const filter = state.prefs === "venues" || !signedIn() ? [state.venueSearch.trim(), state.venueType, state.venueArea].join("|")
    : `${state.prefs === "hidden" ? state.hiddenSearch.trim() : ""}||`;
  if (filter !== foldedFor) { foldedNow.clear(); foldedFor = filter; }
  return filter === "||" ? folded : foldedNow;
}
function setFolded(keys, fold) {
  const set = foldedSet();
  for (const key of keys) { if (fold) set.add(key); else set.delete(key); }
  if (set === folded) { try { localStorage.setItem("folded", JSON.stringify([...folded])); } catch { /* not remembered */ } }
}

// Turns a heading into a button that shows or hides what's under it.
function foldable(head, key, body) {
  const b = el("button", "fold-head");
  b.type = "button";
  b.dataset.fold = key;
  b.append(...head.childNodes);
  head.append(b);
  const show = (open) => { b.setAttribute("aria-expanded", String(open)); body.hidden = !open; };
  show(!foldedSet().has(key));
  b.onclick = () => { const fold = !body.hidden; setFolded([key], fold); show(!fold); labelFoldAll(); };
  return [head, body];
}

// One button for every top-level group: collapse them, or open them all again.
const groupFolds = () => [...document.querySelectorAll("#list h2 > .fold-head")];
function labelFoldAll() {
  const b = document.getElementById("foldAll"), heads = groupFolds();
  if (!b) return;
  b.hidden = heads.length < 2;
  b.textContent = heads.some((h) => h.getAttribute("aria-expanded") === "true") ? "Collapse all" : "Expand all";
}
function foldAllButton() {
  const b = el("button", "clear-link", "Collapse all");
  b.type = "button";
  b.id = "foldAll";
  b.onclick = () => {
    const fold = b.textContent === "Collapse all";
    const heads = fold ? groupFolds() : [...document.querySelectorAll("#list .fold-head")];
    setFolded(heads.map((h) => h.dataset.fold), fold);
    if (!fold) for (const key of [...state.closedDays]) if (key.startsWith("hidden")) state.closedDays.delete(key);
    render();
    document.getElementById("foldAll")?.focus({ preventScroll: true });
  };
  return b;
}

function venueGroup(heading, tag, color, parts, category) {
  const section = el("section", "venue-group");
  if (color) section.style.setProperty("--cat", color);
  const head = el("h2", "venue-head");
  head.append(category ? tagOf(category) : el("span", tag, heading), el("span", "venue-count", countText(parts.reduce((n, p) => n + p.venues.length, 0), "venue")));
  const body = el("div");
  for (const part of parts) {
    const list = el("div", "venue-list");
    list.append(...part.venues.map((v) => venueItem(v, part.note(v))));
    if (!part.name) { body.append(list); continue; }
    const hood = el("h3", "venue-hood", "");
    hood.append(el("span", "", part.name), el("span", "venue-count", String(part.venues.length)));
    body.append(...foldable(hood, `venues|${heading}|${part.name}`, list));
  }
  section.append(...foldable(head, `venues|${heading}`, body));
  return section;
}

// Upcoming events at the venues the search leaves. Hidden venues are in the
// Hidden section instead.
function venueEvents() {
  const now = Date.now(), matches = textSearch(state.venueSearch);
  return state.events.filter((e) => {
    const name = venueName(e);
    if (!e.all_day && new Date(e.start).getTime() < now - 30 * 60e3) return false;
    if (state.hiddenVenues.has(name)) return false;
    return matches(`${name} ${areaText(e)}`);
  });
}
const inVenueArea = (e) => {
  if (!state.venueArea) return true;
  const [kind, city, hood] = state.venueArea.split("|");
  return e.city === city && (kind === "city" || e.neighborhood === hood);
};

// How many venues of each type each area has. Doubles as a filter: pick a
// heading for just that type or area, or a number for both. It counts every
// type and area whatever's picked, so there's always a way back.
function coverageGrid(types, cities, events) {
  const venues = gatherVenues(events, true);
  const button = (text, label, type, area) => {
    const b = el("button", "cov-pick", text);
    const on = (!type || state.venueType === type) && (!area || state.venueArea === area);
    b.type = "button";
    b.dataset.cov = `${type || ""}/${area || ""}`;
    b.setAttribute("aria-label", label);
    b.setAttribute("aria-pressed", String(on));
    b.onclick = () => {
      if (type) state.venueType = on ? "" : type;
      if (area) state.venueArea = on ? "" : area;
      render();
      [...document.querySelectorAll(".cov-pick")].find((x) => x.dataset.cov === b.dataset.cov)?.focus({ preventScroll: true });
    };
    return b;
  };
  const typeLines = types.map((key) => ({ type: key, name: categoryName(key), color: colorOf(key), has: (v) => v.category === key }));
  const cityLine = ({ city }) => ({ area: cityKey(city), name: city, has: (v) => v.city === city });
  const byArea = state.venuesBy === "area";
  const main = cities.slice(0, 6), rest = cities.slice(6);
  const named = new Set(main.map((c) => c.city));
  const others = { name: "Other", has: (v) => !named.has(v.city) };
  // By area, a picked city opens up into its neighborhoods.
  const areaRows = cities.flatMap((c) => {
    const open = state.venueArea === cityKey(c.city) || state.venueArea.startsWith(`hood|${c.city}|`);
    return [cityLine(c), ...(open ? [...c.hoods].sort().map((h) => ({ area: hoodKey(c.city, h), name: h, sub: true,
      has: (v) => v.city === c.city && v.hood === h })) : [])];
  });
  const rows = byArea ? areaRows : typeLines;
  const cols = byArea ? typeLines : [...main.map(cityLine), ...(rest.length ? [others] : [])];
  const heading = (line, className) => {
    const th = el("th", className + (line.sub ? " cov-sub" : ""));
    if (line.color) th.style.setProperty("--cat", line.color);
    th.append(line.type || line.area ? button(line.name, `Only ${line.name}`, line.type, line.area) : line.name);
    return th;
  };
  const grid = el("table", "coverage"), head = el("tr", "");
  head.append(el("th", "", byArea ? "Area" : "Type"), ...cols.map((c) => heading(c, "")), el("th", "", "Total"));
  grid.append(head);
  let group = "";
  for (const line of rows) {
    if (line.type && groupOf(line.type) !== group) { // Listen, Watch, Play...
      group = groupOf(line.type);
      const tr = el("tr", "cov-group"), th = el("th", "", group);
      th.scope = "rowgroup";
      const rest = el("td");
      rest.colSpan = cols.length + 1;
      tr.append(th, rest);
      grid.append(tr);
    }
    const here = venues.filter(line.has), tr = el("tr", line.sub ? "cov-subrow" : "");
    tr.append(heading(line, line.type ? "cov-cat" : "cov-area"));
    for (const col of cols) {
      const n = here.filter(col.has).length, td = el("td", n ? "" : "gap", n ? undefined : "–");
      const type = line.type || col.type, area = line.area || col.area;
      if (n) td.append(type && area ? button(String(n), `${countText(n, "venue")}: ${line.name}, ${col.name}`, type, area) : String(n));
      tr.append(td);
    }
    tr.append(el("td", "total", String(new Set(here.map((v) => `${v.name}|${v.city}`)).size)));
    grid.append(tr);
  }
  return grid;
}

// The tab itself: the venue list, and for the signed-in owner of these choices
// what's been favorited and hidden. Visitors only get the venues.
function renderPrefs() {
  const section = !signedIn() ? "venues" : state.prefs;
  const mark = (box, value) => {
    for (const b of $(box).querySelectorAll("button")) {
      const on = b.dataset.v === value;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
    }
  };
  mark("prefsSections", section); mark("venuesBy", state.venuesBy); mark("venuesSort", venueSort());
  $("venueTools").hidden = section !== "venues";
  $("hiddenTools").hidden = section !== "hidden";
  if (section === "venues") { renderVenues(); return; }
  setStatus("");
  $("list").replaceChildren(...(section === "hidden" ? hiddenLists() : favoriteLists()));
  labelFoldAll();
}

// A heading and a list of things with one way to undo each.
function choiceList(title, none, rows, key, byKind = false) {
  const box = el("section", "choices"), head = el("h2", "block-head", title);
  if (rows.length) head.append(el("span", "block-count", String(rows.length)));
  if (!rows.length) { box.append(head, el("p", "block-empty", none)); return box; }
  const listOf = (some) => { const list = el("ul", "choice-list"); list.append(...some.map(item)); return list; };
  const item = (({ name, facts, category, tags = [], open, undo, undoWord }) => {
    const li = el("li"), text = open ? el("button", "choice-open") : el("div", "choice-open");
    if (open) { text.type = "button"; text.onclick = open; }
    const top = el("span", "choice-top");
    top.append(el("span", "choice-name", name), ...tags.map((key) => {
      const tag = tagOf(key);
      tag.style.setProperty("--cat", colorOf(key));
      return tag;
    }));
    text.append(top, el("span", "choice-facts", facts));
    if (tags.length) {
      li.classList.add("has-cat");
      li.style.setProperty("--cat", colorOf(tags[0]));
    }
    if (category) {
      li.classList.add("has-cat");
      li.style.setProperty("--cat", colorOf(category));
      text.append(tagOf(category));
    }
    const b = el("button", "venue-action", undoWord);
    b.type = "button";
    b.setAttribute("aria-label", `${undoWord} ${name}`);
    b.onclick = undo;
    li.append(text, b);
    return li;
  });
  // By main kind of event, in the Category menu's order, if there's more than one.
  const kinds = byKind ? [...[...categoryGroups().values()].flat(), undefined].map((kind) => [kind, rows.filter((x) => x.tags[0] === kind)]).filter(([, some]) => some.length) : [];
  let body;
  if (kinds.length > 1) {
    body = el("div");
    for (const [kind, some] of kinds) {
      const sub = el("h3", "venue-hood"), name = kind ? tagOf(kind) : el("span", "", "Nothing coming up");
      if (kind) name.style.setProperty("--cat", colorOf(kind));
      sub.append(name, el("span", "venue-count", String(some.length)));
      body.append(...foldable(sub, `${key}|${kind || "none"}`, listOf(some)));
    }
  } else body = listOf(rows);
  box.append(...foldable(head, key, body));
  return box;
}

// Saved venue, series or film names, with how many events each has coming up and
// tags for the kinds of event, most common first.
function nameRows(kind, names, undoWord, undo) {
  const of = { venue: venueName, series: seriesKey, film: (e) => hiddenFilm(e) || "" }[kind];
  const found = new Map();
  for (const e of state.events) {
    const key = nameKey(of(e));
    if (!found.has(key)) found.set(key, []);
    found.get(key).push(e);
  }
  return [...names].sort((a, b) => a.localeCompare(b)).map((saved) => {
    const events = found.get(nameKey(saved)) || [], [name, venue] = saved.split("|");
    const search = events.length && (kind === "venue" ? venueName(events[0]) : kind === "film" ? filmParts(saved).name : `${events[0].title.trim()} ${venueName(events[0])}`);
    const kinds = new Map();
    for (const e of events) kinds.set(e.category, (kinds.get(e.category) || 0) + 1);
    const repeats = kind === "series" && events.length && state.series.get(seriesKey(events[0]));
    return { name, undoWord, undo: () => undo(kind, saved),
      tags: [...kinds].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([key]) => key),
      facts: [venue, repeats?.weekly && repeats.label, events.length ? countText(events.length, "upcoming event") : state.events.length ? "No upcoming events under this name" : ""].filter(Boolean).join(" · "),
      open: events.length ? () => showVenue(search, { venue: kind === "venue" ? search : "", showHidden: events.some(isHidden) }) : null };
  });
}

function withFoldAll(line) { line.append(foldAllButton()); return line; }

function favoriteLists() {
  return [
    withFoldAll(el("p", "venues-note", "Favorites are listed in Saved, and come first on each day. ")),
    choiceList("Venues", "None yet. Use ♡ Favorite on a venue, or on one of its events.", nameRows("venue", state.favVenues, "Remove", toggleFavorite), "favorites|venues"),
    choiceList("Shows", "None yet. Open an event and favorite the show to follow all its dates.", nameRows("series", state.favSeries, "Remove", toggleFavorite), "favorites|shows"),
  ];
}

// Single hidden events, in the same day cards as the main list.
function hiddenEvents(items, finding) {
  const box = el("section", "choices hidden-events"), head = el("h2", "block-head", "Events");
  if (!items.length) { box.append(head, el("p", "block-empty", "None coming up. Use ✕ on an event to hide just that date.")); return box; }
  head.append(el("span", "block-count", String(items.length)));
  const body = el("div");
  body.append(...days(items, { cards: finding ? "hiddenFound|" : "hidden|" })); // days you folded open up for a search
  box.append(...foldable(head, "hidden|events", body));
  return box;
}

// A button per category: on shows it only from your favorite venues and shows.
function favOnlyBox() {
  const box = el("section", "choices fav-only"), row = el("div", "only-row");
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", "Only from favorites");
  const keys = [...categoryGroups().values()].flat();
  row.append(...keys.map((key) => {
    const b = el("button", "only-chip"), on = state.favOnly.has(key);
    b.type = "button";
    b.style.setProperty("--cat", colorOf(key));
    b.setAttribute("aria-pressed", String(on));
    b.append(glyph(key), el("span", "", categoryName(key)));
    b.onclick = () => {
      toggleFavOnly(key);
      document.querySelectorAll(".only-chip")[keys.indexOf(key)]?.focus({ preventScroll: true });
    };
    return b;
  }));
  box.append(el("h2", "block-head", "Only from favorites"),
    el("p", "venues-note", "Pick a kind of event to see it only from venues and shows you've favorited. The rest is hidden, including places added later."), row);
  for (const key of keys.filter((k) => state.favOnly.has(k))) {
    const all = state.events.filter((e) => e.category === key), left = all.filter((e) => !isHidden(e)).length;
    box.append(el("p", "only-facts", `${categoryName(key)}: ${left ? `${left} showing` : "nothing showing, as no favorite has any coming up"}, ${all.length - left} hidden.`));
  }
  return box;
}

// The categories set to More or Less. Balanced takes one off this list.
function balanceBox() {
  const box = el("section", "choices balance-box"), head = el("h2", "block-head", "More or less on each day");
  head.dataset.balance = "head"; // where the keyboard goes (see renderInPlace)
  head.tabIndex = -1;
  const keys = [...categoryGroups().values()].flat().filter((key) => balanceOf(key) !== "balanced");
  box.append(head, el("p", "venues-note", "How much of a kind of event each day opens with. Nothing is hidden. To add one, pick just that category in Do Smth."));
  if (!keys.length) { box.append(el("p", "block-empty", "None yet, so every category is balanced.")); return box; }
  const list = el("ul", "choice-list");
  list.append(...keys.map((key) => {
    const li = el("li", "balance-row has-cat"), name = el("span", "choice-name");
    li.style.setProperty("--cat", colorOf(key));
    name.append(glyph(key), categoryName(key));
    li.append(name, balanceChoice(key));
    return li;
  }));
  box.append(list);
  return box;
}

// Everything you've given a thumb, to take back.
function tasteBox() {
  const shows = new Map();
  for (const x of tasteSignals(true)) shows.set(x.show, [...(shows.get(x.show) || []), x]);
  const rows = [...shows.values()].map((some) => ({ name: some[0].category === "film" ? filmParts(some[0].e.title).name : some[0].e.title.trim(), category: some[0].category,
    facts: `${some[0].dir > 0 ? "👍 Like" : "👎 Not for me"} · ${some[0].venue}`, undoWord: "Remove", undo: () => setFlags(some.map((x) => x.id), { like: false, dislike: false }) }));
  rows.sort((a, b) => a.facts.localeCompare(b.facts) || a.name.localeCompare(b.name));
  return choiceList("Likes and dislikes", "None yet. Tap 👍 or 👎 on an event to see more or less like it.", rows, "hidden|taste");
}

// The same choice above the list in Do Smth, while just one category is picked.
function balanceLine() {
  if (!signedIn() || state.categories.size !== 1) return [];
  const [key] = state.categories, line = el("div", "balance-line");
  line.append(el("span", "", `How much ${categoryName(key)} each day opens with`), balanceChoice(key));
  return [line];
}

function hiddenLists() {
  const match = textSearch(state.hiddenSearch), finding = state.hiddenSearch.trim() !== "";
  const items = state.events.filter((e) => state.flags[e.id]?.hide && !isKept(e) && match(`${e.title} ${venueName(e)} ${areaText(e)} ${e.category_name}`))
    .sort((a, b) => a.start.localeCompare(b.start));
  const rows = (kind, names) => nameRows(kind, names, "Unhide", toggleHidden).filter((x) => match(`${x.name} ${x.facts} ${x.tags.map(categoryName).join(" ")}`));
  const films = rows("film", state.hiddenFilms), series = rows("series", state.hiddenSeries), venues = rows("venue", state.hiddenVenues);
  const lists = [
    { found: items, draw: () => hiddenEvents(items, finding) },
    { found: films, draw: () => choiceList("Films", "None. Tap 👎 on a film, then Hide it too and Hide at all theaters.", films, "hidden|films") },
    { found: series, draw: () => choiceList("Repeating shows", "None. Open a repeating event and hide the series.", series, "hidden|series") },
    { found: venues, draw: () => choiceList("Venues", "None. Hide a venue from its row in Venues, or from one of its events.", venues, "hidden|venues", true) },
  ].filter((x) => x.found.length || !finding).map((x) => x.draw());
  if (finding) return lists.length ? lists : [el("p", "block-empty", "Nothing hidden matches.")];
  return [balanceBox(), tasteBox(), favOnlyBox(), withFoldAll(el("p", "venues-note", "These stay out of your lists and the map. On Do Smth, each day has them under Hidden. ")), ...lists];
}

function renderVenues() {
  const types = [...categoryGroups().values()].flat();
  const cities = cityList(), byArea = state.venuesBy === "area";
  const scrolled = $("list").querySelector(".coverage-scroll")?.scrollLeft || 0;
  const intro = el("section", "venues-intro"), box = el("div", "coverage-scroll");
  const table = el("details", "coverage-box");
  table.open = state.coverageOpen;
  table.ontoggle = () => { state.coverageOpen = table.open; };
  const possible = venueEvents();
  const items = possible.filter((e) => (!state.venueType || e.category === state.venueType) && inVenueArea(e));
  box.append(coverageGrid(types, cities, possible));
  // What's picked, in words, with the way out.
  const found = new Set(items.map(venueName)).size, picked = [state.venueType && categoryName(state.venueType), state.venueArea && areaName(state.venueArea)].filter(Boolean);
  const line = el("p", "venue-found", `${countText(found, "venue")}${picked.length ? `: ${picked.join(", ")}` : ""} `);
  line.setAttribute("role", "status");
  if (state.venueSearch || state.venueType || state.venueArea) {
    const clear = el("button", "clear-link", "Clear");
    clear.type = "button";
    clear.onclick = () => {
      Object.assign(state, { venueSearch: "", venueType: "", venueArea: "" });
      $("venueSearch").value = "";
      render();
      $("venueSearch").focus({ preventScroll: true });
    };
    line.append(clear, " ");
  }
  line.append(foldAllButton());
  table.append(el("summary", "", "Browse by type and area"), el("p", "venues-note", "How many venues have upcoming events. Pick a heading or a number to see just those."), box);
  intro.append(table, line);

  const venues = sortVenues(gatherVenues(items, !byArea));
  let sections;
  if (byArea) {
    const typeNote = (v) => [...v.types].sort((a, b) => b[1] - a[1]).map(([key]) => categoryName(key)).join(", ");
    sections = [...cities.map((c) => c.city), null].map((city) => {
      const here = venues.filter((v) => (v.city || null) === city);
      if (!here.length) return null;
      const hoods = [...new Set(here.map((v) => v.hood || ""))].sort((a, b) => !a - !b || a.localeCompare(b));
      const split = hoods.some(Boolean);
      return venueGroup(city || "Area not known", "venue-city", null, hoods.map((h) => ({
        name: split ? h || "Elsewhere" : "", venues: here.filter((v) => (v.hood || "") === h), note: typeNote })));
    }).filter(Boolean);
  } else {
    const areaNote = (v) => [v.hood, v.city].filter(Boolean).join(", ");
    sections = [...categoryGroups()].flatMap(([name, keys]) => {
      const here = keys.map((key) => [key, venues.filter((v) => v.category === key)]).filter(([, list]) => list.length)
        .map(([key, list]) => venueGroup(categoryName(key), "tag", colorOf(key), [{ name: "", venues: list, note: areaNote }], key));
      return here.length && name ? [el("p", "venue-verb", name), ...here] : here;
    });
  }
  $("list").replaceChildren(intro, ...sections);
  labelFoldAll();
  box.scrollLeft = scrolled;
  setStatus(items.length || !state.events.length ? "" : "No venues match.");
}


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
  sessionStorage.removeItem(FILTERS);
  location.reload();
};

// ---------------------------------------------------------------- admin

const dash = { tab: "overview", sources: [], added: [], published: [] };

function showDashTab(tab) {
  dash.tab = tab;
  for (const b of $("dashTabs").children) {
    b.classList.toggle("on", b.dataset.v === tab);
    if (b.dataset.v === tab) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
  }
  for (const panel of $("dashBody").children) panel.hidden = panel.dataset.panel !== tab;
  $("dashBody").scrollTop = 0;
}

function dashCard(title, extra, ...inside) {
  const card = el("section", "dash-card"), head = el("h3", "", title);
  if (extra) head.append(typeof extra === "string" ? el("span", "", extra) : extra);
  card.append(head, ...inside);
  return card;
}

// The last update: problems first, then what's new, then the rest in brief.
function showLastRun(run) {
  const failing = dash.sources.filter((x) => x.status === "failing");
  const working = dash.sources.filter((x) => x.status === "ok" && !byHand(x)).length;
  const upcoming = state.events.filter((e) => e.status !== "gone").length;
  const problems = run ? run.problems : failing.map((x) => ({ name: x.label, what: x.problem, more: "" }));
  const at = run && new Date(run.at);
  $("runWhen").textContent = at
    ? `Updated ${at.toLocaleString("en-US", { timeZone: TZ, weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}`
    : "Updates every morning at 6";

  const tiles = el("div", "dash-tiles");
  const tile = (number, words, tone = "") => {
    const t = el("div", `dash-tile ${tone}`);
    t.append(el("strong", "", number.toLocaleString("en-US")), el("span", "", words));
    tiles.append(t);
  };
  tile(upcoming, "upcoming events");
  tile(working, "sources working");
  if (run) tile(run.new.length + run.new_more, "new shows");
  tile(problems.length, problems.length === 1 ? "needs a look" : "need a look", problems.length ? "bad" : "good");
  const content = [tiles];

  if (at && Date.now() - at > 30 * 3600e3) content.push(el("p", "dash-alert", "The daily update hasn't finished since then."));
  if (problems.length) {
    const list = el("ul", "dash-list");
    list.append(...problems.map((p) => {
      const li = el("li"), text = el("div", "dash-main");
      text.append(el("strong", "", p.name), el("span", "", p.what));
      if (p.more) text.append(el("span", "muted", p.more));
      li.append(el("i", "dot failing"), text);
      return li;
    }));
    content.push(dashCard("Needs a look", "", list));
  }
  if (run && run.new.length) {
    const list = el("ul", "dash-list");
    list.append(...run.new.map((line) => {
      // "Show, Venue, Fri, Jan 5 (+2 more dates)", as in the email.
      const [, title, venue, day, more] = line.match(/^(.*), ([^,]+), (\w{3}, \w{3} \d+)(?: \((.*)\))?$/) || [null, line, "", "", ""];
      const li = el("li"), text = el("div", "dash-main");
      text.append(el("strong", "", title), el("span", "muted", [venue, more].filter(Boolean).join(" · ")));
      li.append(text, el("span", "dash-side", day));
      return li;
    }));
    const side = el("span"), clear = el("button", "dash-clear", "Clear");
    clear.type = "button";
    clear.setAttribute("aria-label", "Clear new shows");
    clear.onclick = async () => {
      clear.disabled = true;
      try { await send("/api/admin/clear-new", "POST", { at: run.at }); say(""); await loadAdmin(); $("adminDone").focus(); }
      catch (error) { clear.disabled = false; say(error.message); }
    };
    side.append(run.new_more ? `${run.new.length} of ${run.new.length + run.new_more}` : "", clear);
    content.push(dashCard("New shows", side, list));
  }
  if (run) {
    const rest = el("div", "dash-text");
    rest.append(el("p", "", run.changes));
    if (run.quiet.length) rest.append(el("p", "", `Nothing listed right now: ${run.quiet.join(", ")}.`));
    rest.append(...run.skipped.map((text) => el("p", "", text)));
    content.push(dashCard("Also in this update", "", rest));
  }
  $("lastRun").replaceChildren(...content);
}

// Hand-added events: the Dashboard's list, and the weekly ones nobody has
// confirmed for a while, at the top of its Overview.
function showHand() {
  $("handPanel").replaceChildren(...handLists());
  const ask = (sourcesState.hand || []).filter((h) => h.ask);
  showAskCount(ask.length + sourcesState.inbox.length);
  document.getElementById("stillOn")?.remove();
  if (!ask.length) return;
  const list = el("ul", "dash-list");
  list.append(...ask.map((h) => {
    const li = el("li"), text = el("div", "dash-main");
    text.append(el("strong", "", h.title), el("span", "muted", `${handWhen(h)} · ${h.venue.split(",")[0]} · last checked ${shortDate(h.checked)}`));
    const yes = el("button", "dash-edit", "Yes"), change = el("button", "dash-remove", "Change");
    yes.type = change.type = "button";
    yes.setAttribute("aria-label", `Yes, ${h.title} is still happening`);
    change.setAttribute("aria-label", `Edit or remove ${h.title}`);
    yes.onclick = async () => {
      yes.disabled = true;
      try { await send(`/api/hand/${h.key}/still-on`, "POST", {}); await loadSources(); say(`${h.title}: still on. You'll be asked again in two months.`); $("adminDone").focus(); }
      catch (error) { yes.disabled = false; say(error.message); }
    };
    change.onclick = () => openHand(h);
    li.append(text, yes, change);
    return li;
  }));
  const card = dashCard("Still happening?", "", list);
  card.id = "stillOn";
  $("lastRun").before(card);
}
function showAskCount(n) {
  $("askCount").textContent = n || "";
  $("askCount").hidden = !n;
  $("accountButton").classList.toggle("has-news", n > 0);
}

// A card that folds away; this browser remembers which.
function dashGroup(key, title, count, list) {
  const card = dashCard("", ""), head = card.firstChild, b = el("button", "fold-head"), id = `dash|${key}`;
  b.type = "button";
  b.append(title, el("span", "", String(count)));
  head.append(b);
  const show = (open) => { b.setAttribute("aria-expanded", String(open)); list.hidden = !open; };
  show(!folded.has(id));
  b.onclick = () => {
    const open = list.hidden;
    if (open) folded.delete(id); else folded.add(id);
    try { localStorage.setItem("folded", JSON.stringify([...folded])); } catch { /* not remembered */ }
    show(open);
  };
  card.append(list);
  return card;
}

// Events added by hand have their own list; they only show here if something's wrong.
const byHand = (src) => src.name === "one-time" || state.handKeys?.has(src.name);

// Every source, the ones needing attention first.
function showHealth() {
  const groups = [["failing", "Needs a look"], ["never run", "Added since the last update"], ["ok", "Working"], ["skipped", "Not set up"]];
  const day = (at) => new Date(at).toLocaleDateString("en-US", { timeZone: TZ, month: "short", day: "numeric" });
  const kinds = { jsonld: "Event page", squarespace_events: "Squarespace page", tribe: "WordPress calendar", ical: "Calendar feed" };
  $("healthList").replaceChildren(...groups.map(([status, title]) => {
    const here = dash.sources.filter((x) => x.status === status && (status === "failing" || !byHand(x))).sort((a, b) => a.label.localeCompare(b.label));
    if (!here.length) return null;
    const list = el("ul", "dash-list");
    list.append(...here.map((src) => {
      const mine = dash.added.find((x) => x.id === `source:${src.name}`);
      const typed = (sourcesState.hand || []).find((h) => h.key === src.name);
      const li = el("li"), text = el("div", "dash-main");
      text.append(el("strong", "", typed ? typed.title : mine ? mine.name : src.label));
      const about = [src.problem, status === "failing" && src.last_ok ? `Last worked ${day(src.last_ok)}.` : "", mine ? `${kinds[mine.type] || mine.type}, added here` : "", typed ? handWhen(typed) : ""];
      if (about.some(Boolean)) text.append(el("span", "muted", about.filter(Boolean).join(" ")));
      li.append(el("i", `dot ${status.replace(" ", "-")}`), text);
      if (status === "never run") {
        const showing = state.events.filter((e) => e.source === src.name && e.status !== "gone").length;
        li.append(el("span", "dash-side", showing ? countText(showing, "event") : "Checked at 6 AM"));
      }
      if (status === "ok") li.append(el("span", "dash-side", src.count ? countText(src.count, "event") : "None right now"));
      if (typed) {
        const b = el("button", "dash-edit", "Edit");
        b.type = "button";
        b.setAttribute("aria-label", `Edit ${typed.title}`);
        b.onclick = () => openHand(typed);
        li.append(b);
      }
      if (mine) li.append(removeButton(mine.id, `Remove ${mine.name}? Its upcoming events will disappear.`));
      return li;
    }));
    return dashGroup(status, title, here.length, list);
  }).filter(Boolean));
}

async function loadAdmin() {
  const { run, sources, published } = await send("/api/admin", "GET");
  dash.published = published;
  showPublished();
  dash.sources = sources;
  showLastRun(run);
  showHealth();
}

$("homeButton").onclick = () => {
  $("settingsMessage").textContent = "";
  $("homeInput").value = state.home ? state.home.address : "";
  $("homeMessage").textContent = state.home ? `Found as: ${state.home.matched}` : "";
  $("homeClear").hidden = !state.home;
  $("homeDialog").showModal();
};
$("openAdmin").onclick = async () => {
  say("");
  showDashTab("overview");
  $("adminDialog").showModal();
  try { await Promise.all([loadAdmin(), loadSources()]); } catch (error) { say(error.message); }
};
$("footLists").onclick = $("signinLists").onclick = () => { closeMenus(); openList(""); };
$("signOutMenu").onclick = () => $("signOut").click();
$("homeCancel").onclick = () => $("homeDialog").close();
$("dashTabs").onclick = (event) => { const b = event.target.closest("button"); if (b) { say(""); showDashTab(b.dataset.v); } };
$("openPost").onclick = openPost;
$("shareAddress").textContent = `${location.origin}/#post=`;
$("copyShare").onclick = async () => {
  try { await navigator.clipboard.writeText($("shareAddress").textContent); $("copyShare").textContent = "Copied"; }
  catch { getSelection().selectAllChildren($("shareAddress")); }
};
$("postForm").onsubmit = readPost;
$("postCancel").onclick = () => $("postDialog").close();
$("postOnce").onclick = async () => { $("postDialog").close(); post.drafts = []; await loadSources(); openOnce(null); };
$("postWeekly").onclick = async () => { $("postDialog").close(); await loadSources(); openHand(null); };
$("onceForm").onsubmit = (event) => {
  event.preventDefault();
  const body = { ...onceValues(), handle: post.handle };
  if (post.id) saveOnce(`/api/once/${post.id}`, "PUT", body, "Saved."); else saveOnce("/api/once", "POST", body, `Added: ${body.title}`);
};
$("onceSkip").onclick = () => {
  if (post.at >= post.drafts.length - 1 || post.drafts[post.at + 1].weekly) $("onceDialog").close();
  nextDraft();
};
// Stopping part way keeps the ones already added.
$("onceCancel").onclick = () => { $("onceDialog").close(); if (post.added) finishAdding(`Added ${countText(post.added, "event")}`); };
$("onceRemove").onclick = () => {
  if (confirm(`Remove ${$("onName").value}?`)) saveOnce(`/api/once/${post.id}`, "DELETE", undefined, "Removed.");
};
$("onVenue").oninput = $("onDate").onchange = showSame;
$("adminDone").onclick = () => $("adminDialog").close();
// A click outside one of these closes it (but not a drag that only ends there),
// unless that would lose what you've typed.
for (const dialog of [$("homeDialog"), $("adminDialog"), $("handDialog"), $("postDialog"), $("onceDialog"), $("welcome")]) {
  const outside = (event) => {
    const box = dialog.getBoundingClientRect();
    return event.target === dialog && (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom);
  };
  let pressed = false;
  dialog.addEventListener("pointerdown", (event) => { pressed = outside(event); });
  dialog.addEventListener("click", (event) => { if (pressed && outside(event) && !typedIn[dialog.id]?.()) dialog.close(); });
}
$("homeForm").onsubmit = (event) => { event.preventDefault(); const a = $("homeInput").value.trim(); if (a) saveHome(a); };
$("homeClear").onclick = () => saveHome("");
$("checkForm").onsubmit = checkPage;
$("addSource").onclick = addChecked;
$("saveReminder").onclick = async () => {
  const found = sourcesState.checked || {};
  if (await saveReminder({ name: $("addName").value || found.name || "", url: found.url || $("checkUrl").value, note: $("checkNote").value })) {
    $("checkResult").hidden = true; $("checkUrl").value = "";
  }
};
$("handForm").onsubmit = saveHand;
$("handCancel").onclick = () => { $("handDialog").close(); if (post.drafts.length > 1) nextDraft(); };
$("hdAddDay").onclick = () => {
  const used = [...$("hdDays").querySelectorAll("select")].map((x) => x.value);
  $("hdDays").append(dayRow(DAY_NAMES.find((d) => !used.includes(d)), $("hdDays").querySelector("input").value));
  showDayButtons();
};
$("hdAddSkip").onclick = () => {
  const day = $("hdSkip").value;
  if (day && !hand.skips.includes(day)) hand.skips = [...hand.skips, day].sort();
  $("hdSkip").value = "";
  showSkips();
};
$("handRemove").onclick = () => {
  const name = $("hdName").value, again = sourcesState.hand.find((h) => h.key === hand.key)?.built_in;
  if (confirm(`Remove ${name}? Its upcoming dates will disappear.${again ? " You can put it back later." : ""}`)) {
    changeHand(`/api/hand/${hand.key}`, "DELETE", undefined, () => `Removed: ${name}`);
  }
};
$("handReset").onclick = () => {
  if (confirm("Undo your edits, and go back to the original details?")) {
    changeHand(`/api/hand/${hand.key}/reset`, "POST", undefined, (data) => `Back to the original: ${datesNow(data)}`);
  }
};
$("reminderForm").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("reminderText").value.trim();
  if (text && await saveReminder({ note: text })) $("reminderText").value = "";
};

// ----------------------------------------------------------- suggestions
//
// Anyone can leave one. Typing a name first looks through what's already here.

const SUGGEST = {
  venue: { name: "What's it called?", note: "What's good there?" },
  event: { name: "What is it?", note: "When and where?" },
  fix: { name: "Which event or venue?", note: "What's wrong?" },
  hello: { name: "", note: "What's on your mind?" },
};
const suggestion = { kind: "venue" };

function showSuggest() {
  const words = SUGGEST[suggestion.kind];
  for (const b of $("suggestKind").children) {
    b.classList.toggle("on", b.dataset.v === suggestion.kind);
    b.setAttribute("aria-pressed", String(b.dataset.v === suggestion.kind));
  }
  $("suggestNameField").hidden = !words.name;
  $("suggestLinkField").hidden = !["venue", "event"].includes(suggestion.kind);
  $("suggestNameLabel").textContent = words.name;
  $("suggestNoteLabel").textContent = words.note;
  showKnown();
}

// "Already here": the place or show they're typing, if the site has it.
function showKnown() {
  const box = $("suggestKnown"), key = nameKey($("suggestName").value), kind = suggestion.kind;
  box.hidden = true;
  if (!["venue", "event"].includes(kind) || key.length < 4) return;
  const nameOf = kind === "venue" ? venueName : (e) => e.title;
  const same = state.events.filter((e) => nameKey(nameOf(e)).includes(key));
  if (!same.length) return;
  const first = same.reduce((a, b) => (a.start < b.start ? a : b)), name = nameOf(first);
  const rest = new Set(same.map((e) => nameKey(nameOf(e)))).size - 1, count = same.filter((e) => nameOf(e) === name).length;
  const see = el("button", "inline-link", kind === "venue" ? "See the venue" : "See it");
  see.type = "button";
  see.onclick = async () => {
    if (kind === "event") { openDetail([first.id], 0); return; }
    Object.assign(state, { prefs: "venues", venueSearch: name, venueType: "", venueArea: "" });
    $("venueSearch").value = name;
    await setTab("venues");
    window.scrollTo(0, 0);
  };
  box.replaceChildren(el("span", "", `Already here: ${name}, ${countText(count, "date")} coming up${rest ? `, and ${rest} more like it` : ""}. `), see);
  box.hidden = false;
}

function resetSuggest() {
  for (const id of ["suggestName", "suggestLink", "suggestNote", "suggestCompany"]) $(id).value = "";
  $("suggestMessage").hidden = true;
  $("suggestThanks").hidden = true;
  $("suggestForm").hidden = false;
  showKnown();
}
$("suggestKind").onclick = (event) => {
  const b = event.target.closest("button");
  if (b) { suggestion.kind = b.dataset.v; $("suggestMessage").hidden = true; showSuggest(); }
};
$("suggestName").oninput = showKnown;
$("suggestForm").onsubmit = async (event) => {
  event.preventDefault();
  const words = SUGGEST[suggestion.kind], linked = !$("suggestLinkField").hidden;
  const body = { kind: suggestion.kind, name: words.name ? $("suggestName").value.trim() : "", link: linked ? $("suggestLink").value.trim() : "",
    note: $("suggestNote").value.trim(), contact: $("suggestContact").value.trim(), company: $("suggestCompany").value };
  const say = (text) => { $("suggestMessage").textContent = text; $("suggestMessage").hidden = !text; };
  if (!body.name && !body.note && !body.link) { say("Write something first."); $(words.name ? "suggestName" : "suggestNote").focus(); return; }
  say("");
  $("suggestSend").disabled = true;
  try {
    await send("/api/suggest", "POST", body);
    $("suggestForm").hidden = true;
    $("suggestThanks").hidden = false;
    $("suggestThanksTitle").focus();
  } catch (error) { say(`${error.message} Your words are still here.`); }
  $("suggestSend").disabled = false;
};
$("suggestAgain").onclick = () => { resetSuggest(); $("suggestName").focus(); };
$("suggestDone").onclick = async () => { resetSuggest(); await setTab("all"); window.scrollTo(0, 0); };

// The owner's side, at the top of the Dashboard.
function showInbox() {
  const box = $("inbox"), kinds = { venue: "Place", event: "Event", fix: "Something's wrong", hello: "Note" };
  box.replaceChildren();
  if (!sourcesState.inbox.length) return;
  const list = el("ul", "dash-list");
  list.append(...sourcesState.inbox.map((m) => {
    const li = el("li"), text = el("div", "dash-main");
    text.append(el("strong", "", m.name || kinds[m.kind]));
    if (m.note) text.append(el("span", "inbox-note", m.note));
    if (/^https?:/.test(m.link || "")) {
      const a = el("a", "", m.link.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""));
      a.href = m.link; a.target = "_blank"; a.rel = "noopener noreferrer";
      text.append(a);
    }
    text.append(el("span", "muted", [m.name ? kinds[m.kind] : "", shortDate(localDay(new Date(m.at))), m.contact ? `from ${m.contact}` : ""].filter(Boolean).join(" · ")));
    li.append(text);
    if (m.kind === "venue" && m.link) {
      const check = el("button", "dash-edit", "Check page");
      check.type = "button";
      check.onclick = () => { showDashTab("health"); $("checkUrl").value = m.link; $("checkForm").requestSubmit(); };
      li.append(check);
    }
    const done = el("button", "dash-remove", "Done");
    done.type = "button";
    done.setAttribute("aria-label", `Done with ${m.name || "this note"}: remove it`);
    done.onclick = async () => {
      done.disabled = true;
      try { await send(`/api/suggest/${m.id}`, "DELETE"); await loadSources(); $("adminDone").focus(); }
      catch (error) { done.disabled = false; say(error.message); }
    };
    li.append(done);
    return li;
  }));
  box.append(dashCard("Suggestions", "", list));
}

// ------------------------------------------------------- lists of picks
//
// Anyone with a Google account can put together a list of events of any kind, with a note on each, and sends
// out its link (listLink, which leads to #list/<id>), which anyone can open once it's published. A pick
// is a show, so its times always come from the events now on the site.

const listsPage = { id: "", adding: "", asked: "", preview: false, shared: null, drawn: "", expanded: new Set() };
const PICK_TIMES = 6; // times shown before "more"
const myList = (id) => state.lists.find((l) => l.id === id);
const listLink = (id) => `${location.origin}/api/public/list/${id}`; // previews in messages, then opens #list/<id>
const redrawLists = () => { listsPage.drawn = ""; render(); };

function button(className, text, act) {
  const b = el("button", className, text);
  b.type = "button";
  b.onclick = act;
  return b;
}

async function openList(id) {
  address.scroll[wantedPlace().route] = window.scrollY;
  Object.assign(listsPage, { id, adding: "", preview: false, drawn: "", expanded: new Set() });
  if ($("detail").open) $("detail").close();
  await setTab("lists");
  window.scrollTo(0, 0);
}

// Saves go one after another. Words are saved shortly after you stop typing, and
// before anything else you do; they never redraw the page under you.
const wording = new Map(); // what's typed but not yet sent, by field
let listSaves = Promise.resolve(), listSavesLeft = 0;
function saveWords(field, value, act) {
  clearTimeout(wording.get(field)?.timer);
  const send = async () => {
    clearTimeout(wording.get(field)?.timer);
    wording.delete(field);
    // Couldn't save: keep the words, to try again with the next change.
    if (await act() === null && !wording.has(field)) wording.set(field, { send, value });
  };
  wording.set(field, { send, value, timer: setTimeout(send, 900) });
  listNews("Saving…");
}
const flushWords = () => { for (const { send } of [...wording.values()]) send(); };
function listNews(text) { const box = document.querySelector(".list-saved"); if (box) box.textContent = text; }

function changeLists(path, method, body, { quiet = false, problem: explain } = {}) {
  listSavesLeft++;
  listNews("Saving…");
  const saved = listSaves.then(async () => {
    let answer = null, problem = "";
    try { answer = await send(path, method, body); } catch (error) { problem = error.message; }
    listSavesLeft--;
    if (answer) state.lists = answer.lists;
    if (!quiet) redrawLists();
    listNews(problem ? `Not saved: ${problem}` : listSavesLeft || wording.size ? "Saving…" : "Saved");
    if (problem && explain) explain(problem);
    else if (problem && !document.querySelector(".list-saved")) tell(`Not saved: ${problem}`);
    return answer;
  });
  listSaves = saved;
  return saved;
}
function changeList(id, change, options) {
  if (!options?.quiet) flushWords();
  return changeLists(`/api/lists/${id}`, "PUT", change, options);
}
async function newList(event) {
  flushWords();
  const made = await changeLists("/api/lists", "POST", { title: "My picks", ...(event ? { add: event.id } : {}) }, { quiet: true });
  if (made) openList(made.id);
}
// A visitor tapped "Add to list" and then signed in: carry on from there.
function finishAsked() {
  const event = eventById(listsPage.asked);
  listsPage.asked = "";
  if (!event) return;
  if (state.lists.length) openDetail([event.id], 0); else newList(event);
}
window.addEventListener("beforeunload", (event) => { if (wording.size || listSavesLeft) { flushWords(); event.preventDefault(); } });

// Only this date goes on, or comes off; the list's own page has the show's other dates.
const pickOf = (list, e) => list.picks.find((p) => nameKey(p.key) === nameKey(seriesKey(e)));
const dateOn = (list, e) => { const p = pickOf(list, e); return Boolean(p && (!p.only.length || p.only.includes(e.id))); };
// One date of a weekly night is soon over, so offer the rest, later ones included.
const canAddEvery = (list, e) => Boolean(list && state.series.get(seriesKey(e))?.weekly && dateOn(list, e) && pickOf(list, e).only.length);
const addEvery = (id, e) => changeList(id, { pick: { key: pickOf(myList(id), e).key, only: [] } });
async function putOnList(list, e) {
  if (!dateOn(list, e)) return changeList(list.id, { add: e.id });
  const pick = pickOf(list, e), only = pick.only.filter((id) => id !== e.id);
  if (only.length) return changeList(list.id, { pick: { key: pick.key, only } });
  flushWords();
  await listSaves; // a note typed just now counts
  if (pickOf(myList(list.id) || list, e)?.note && !confirm(`Remove ${e.title} from ${list.title}, with your note?`)) return null;
  return changeList(list.id, { remove: pick.key });
}

// "Add events" on a list opens Do Smth with an Add button on every row, until Done.
const addingTo = () => (signedIn() && listsPage.adding && myList(listsPage.adding)) || null;
async function addEvents(list) {
  flushWords();
  listsPage.adding = list.id;
  await setTab("all");
  window.scrollTo(0, 0);
}
// An event that isn't on the site, typed in for one list.
const own = { list: "", key: "", before: "" };
const ownValues = () => ({ title: $("owName").value, venue: $("owVenue").value, date: $("owDate").value, time: $("owTime").value, url: $("owUrl").value.trim() });
const ownChanged = () => JSON.stringify(ownValues()) !== own.before;
function openOwn(id, pick) {
  const timed = pick && pick.first.length > 10, at = timed ? startMinutes({ start: pick.first }) : 0;
  $("owName").value = pick?.title || ""; $("owVenue").value = pick?.venue || ""; $("owUrl").value = pick?.url || "";
  $("owDate").value = !pick ? "" : timed ? localDay(new Date(pick.first)) : pick.first;
  $("owTime").value = timed ? `${String(Math.floor(at / 60)).padStart(2, "0")}:${String(at % 60).padStart(2, "0")}` : "";
  Object.assign(own, { list: id, key: pick?.key || "", before: JSON.stringify(ownValues()) });
  $("ownTitle").textContent = pick ? "Edit your event" : "Add your own event";
  $("ownSave").textContent = pick ? "Save" : "Add to list";
  $("ownMessage").textContent = "";
  $("ownDialog").showModal();
}
$("ownForm").onsubmit = async (event) => {
  event.preventDefault();
  const typed = ownValues();
  if (typed.url && !/^[a-z]+:/i.test(typed.url)) typed.url = `https://${typed.url}`;
  $("ownSave").disabled = true;
  $("ownMessage").textContent = "";
  const saved = await changeList(own.list, { own: { ...typed, ...(own.key ? { key: own.key } : {}) } }, { problem: (text) => { $("ownMessage").textContent = `Not saved: ${text}`; } });
  $("ownSave").disabled = false;
  if (saved) $("ownDialog").close();
};
$("ownCancel").onclick = () => $("ownDialog").close();
$("addingOwn").onclick = () => openOwn(listsPage.adding);
$("addingDone").onclick = () => openList(listsPage.adding);
function addRow(list, group) {
  const on = group.filter((x) => dateOn(list, x)), many = group.length > 1, title = group[0].title;
  // Several times in one row: choose which in its details.
  const b = button("venue-action add-row" + (on.length ? " on" : ""), on.length ? "✓" : "+", (event) => {
    event.stopPropagation();
    if (many) openRow(group); else putOnList(list, group[0]);
  });
  b.append(el("span", "", on.length ? " Added" : " Add"));
  b.setAttribute("aria-label", many ? `Choose times of ${title} to add` : on.length ? `Remove ${title} from ${list.title}` : `Add ${title} to ${list.title}`);
  return b;
}
// Lists are half of Saved, except someone else's, which belongs to no tab.
function showSaved() {
  const lists = state.tab === "lists", here = signedIn() && (state.tab === "mine" || (lists && !listsPage.id));
  const at = lists && signedIn() && (!listsPage.id || myList(listsPage.id)) ? "mine" : state.tab;
  for (const b of $("views").children) b.classList.toggle("on", b.dataset.view === at);
  $("savedSections").hidden = !here;
  for (const b of $("savedSections").children) {
    b.classList.toggle("on", b.dataset.v === state.tab);
    b.setAttribute("aria-pressed", String(b.dataset.v === state.tab));
  }
  $("listCount").textContent = state.lists.length || "";
  const adding = addingTo();
  $("addingBar").hidden = !adding || lists || state.tab === "suggest";
  if (adding) $("addingWords").textContent = `Adding to ${adding.title} · ${countText(adding.picks.length, "pick")}`;
}
function listMenu(e) {
  const on = state.lists.some((l) => dateOn(l, e)), series = state.series.has(seriesKey(e));
  const { menu, choice } = dropdown(on ? "On a list" : "Add to list", on);
  for (const list of state.lists) {
    const there = dateOn(list, e), every = there && !pickOf(list, e).only.length;
    const what = !series ? "" : every ? " every date" : " this date";
    choice(there ? `Remove${what} from ${list.title}` : `Add${what} to ${list.title}`, async () => {
      if (!await putOnList(list, e)) return;
      if (there) tell(`Removed from ${list.title}`);
      else {
        const weekly = canAddEvery(myList(list.id), e);
        toast("", () => putOnList(myList(list.id), e), `Added ${showingText(e)} to ${list.title}`,
          weekly ? async () => { if (await addEvery(list.id, e)) tell(`Every date is on ${list.title}`); } : () => openList(list.id), weekly ? "Add every date" : "See list");
      }
    });
  }
  choice("New list…", () => newList(e));
  return menu;
}

// ---- What's on

// A pick's coming times. If its title was changed since, the event it was picked from leads to it.
function showingsOf(pick, all = false) {
  if (pick.own) { // typed in for this list: one time, or none given, which never runs out
    const x = { id: "", title: pick.title, venue: pick.venue, url: pick.url, start: pick.first, all_day: pick.first.length <= 10 };
    const on = !x.start || (x.all_day ? x.start >= today() : new Date(x.start).getTime() >= Date.now() - 30 * 60e3);
    return on ? [x] : [];
  }
  const now = eventById(pick.event), keys = [nameKey(pick.key), now && nameKey(seriesKey(now))];
  return state.events.filter((x) => keys.includes(nameKey(seriesKey(x))) && x.status !== "gone"
    && (all || !pick.only.length || pick.only.includes(x.id))
    && (x.all_day ? lastDay(x) >= today() : new Date(x.start).getTime() >= Date.now() - 30 * 60e3))
    .sort((a, b) => a.start.localeCompare(b.start));
}
const showingText = (x) => (!x.start ? "" : x.all_day && lastDay(x) !== firstDay(x) ? `${shortDate(firstDay(x))} – ${shortDate(lastDay(x))}` : `${shortDay(firstDay(x))}, ${timeText(x)}`);
// "Every Thursday" for a regular night on a list with all its dates.
const regularly = (pick, times) => { const s = !pick.only.length && times.length > 1 && state.series.get(seriesKey(times[0])); return s && s.weekly ? s.label : ""; };
// Nothing left to go to, though its date is still ahead: cancelled, or taken off the venue's listing.
const delisted = (pick) => !pick.own && !showingsOf(pick).length && (pick.last.length > 10 ? new Date(pick.last).getTime() >= Date.now() - 30 * 60e3 : pick.last >= today());
function pastDates(pick) {
  const [from, to] = [pick.first, pick.last].map((at) => (at.length > 10 ? localDay(new Date(at)) : at));
  const year = to.slice(0, 4) === today().slice(0, 4) ? "" : `, ${to.slice(0, 4)}`;
  return (from === to ? shortDate(to) : `${shortDate(from)} – ${shortDate(to)}`) + year;
}

function listAsText(list) {
  const picks = list.picks.map((p) => [p, showingsOf(p)]).filter(([, times]) => times.length);
  const lines = [list.title, ...(list.intro ? ["", list.intro] : [])];
  picks.forEach(([pick, times], i) => {
    const often = regularly(pick, times), few = often ? 1 : 4, more = times.length - few;
    lines.push("", `${i + 1}. ${pick.title} (${venueName(pick)})`, ...(pick.note ? [pick.note] : []),
      ...[often ? `${often}, ${timeText(times[0])}; next ${shortDay(firstDay(times[0]))}` : times.slice(0, few).map(showingText).join("; ") + (more > 0 ? `; and ${countText(more, "more time")}` : "")].filter(Boolean), ...(pick.url ? [pick.url] : []));
  });
  if (list.public) lines.push("", `The list, with current times: ${listLink(list.id)}`);
  return lines.join("\n");
}
async function copyFrom(b, text, done) {
  try { await navigator.clipboard.writeText(text); } catch { prompt("Copy this:", text); return; }
  const before = b.textContent;
  b.textContent = done;
  setTimeout(() => { b.textContent = before; }, 2500);
}

// ---- Drawing

function renderLists() {
  $("count").textContent = "";
  $("clearFilters").hidden = $("hiddenShown").hidden = true;
  const { id, preview } = listsPage, own = myList(id);
  const drawn = [id, preview, loads, state.events.length, signedIn()].join("|");
  if (drawn === listsPage.drawn) return; // don't redraw while someone's typing
  if (!state.events.length) { $("listsView").replaceChildren(); return; } // still loading
  listsPage.drawn = drawn;
  setStatus("");
  document.title = own?.title || PAGE_TITLE;
  if (!id) { $("listsView").replaceChildren(...(signedIn() ? listIndex() : [listsWelcome()])); return; }
  if (own) { $("listsView").replaceChildren(...(preview ? [previewBar(own), readList(own)] : editList(own))); return; }
  $("listsView").replaceChildren();
  setStatus("Loading…");
  showShared(id);
}
const PAGE_TITLE = document.title;

async function showShared(id) {
  let list = null, problem = "";
  try { list = await send(`/api/public/lists/${id}`, "GET"); } catch (error) { problem = error.message; }
  if (state.tab !== "lists" || listsPage.id !== id || myList(id)) return; // gone elsewhere meanwhile
  setStatus("");
  listsPage.shared = list;
  if (list) document.title = list.title;
  $("listsView").replaceChildren(list ? readList(list) : emptyList("This list isn't here", problem));
}
function emptyList(title, text) {
  const box = el("div", "list-none");
  box.append(el("h2", "", title), el("p", "", text), button("small-button", "See what's on", () => setTab("all")));
  return box;
}

function listsWelcome() {
  const box = el("div", "list-none"), event = eventById(listsPage.asked), said = el("p", "list-saved", "");
  said.setAttribute("role", "alert");
  box.append(el("h2", "", "Make your own list"),
    el("p", "", "Films worth the trip, the best trivia nights, a weekend for visiting parents: pick some events, say why they're worth going to, and send your friends the link. They don't need an account to read it."),
    el("p", "", event ? `Sign in with Google to start one with ${event.title}.` : "Sign in with Google to start one."), googleButton(el("div", "list-signin")), said);
  return box;
}
function listIndex() {
  const head = el("div", "list-top");
  head.append(el("h2", "", "My lists"), button("small-button primary", "New list", () => newList()));
  const lead = el("p", "list-lead", "Pick some events, say why they're worth going to, and send out the link. Only you can see a list until you publish it.");
  const rows = state.lists.map((list) => {
    const row = button("list-row", undefined, () => openList(list.id));
    row.append(el("strong", "", list.title), el("span", "", `${countText(list.picks.length, "pick")} · ${listState(list)}`));
    return row;
  });
  return [head, lead, ...rows];
}

// A list as everyone else sees it.
const listState = (list) => (list.public ? "Published" : list.blocked ? "Taken down" : "Draft");
function readList(list) {
  const page = el("article", "list-page"), coming = [], off = [], over = [];
  for (const pick of list.picks) (showingsOf(pick).length ? coming : delisted(pick) ? off : over).push(pick);
  const updated = `Updated ${shortDate(localDay(new Date(list.updated)))}`;
  page.append(el("h2", "list-title", list.title), el("p", "list-by", list.by ? `By ${list.by} · ${updated}` : updated));
  if (list.intro) page.append(el("p", "list-intro", list.intro));
  for (const pick of coming) page.append(readPick(pick, list));
  for (const [title, picks] of [["No longer listed", off], ["Been and gone", over]]) {
    if (picks.length) page.append(el("h3", "list-over", title), ...picks.map((pick) => readPick(pick, list)));
  }
  const foot = el("div", "list-foot");
  foot.append(el("span", "", list.picks.some((p) => p.own) ? `Times are kept up to date from each venue, except for events ${list.by || "the list's maker"} added by hand.` : "Times are kept up to date from each venue."), button("small-button", "See everything that's on", async () => { await setTab("all"); window.scrollTo(0, 0); }));
  const own = myList(list.id), about = el("p", "list-about", own ? "" : "Lists are put together by people who use the site. ");
  if (!own) about.append(button("inline-link", "Make your own", () => openList("")), " · ", button("inline-link", "Report this list", () => reportList(list)));
  page.append(foot, about);
  return page;
}
async function reportList(list) {
  suggestion.kind = "fix";
  await setTab("suggest");
  $("suggestNote").value = `About the list "${list.title}" (${listLink(list.id)}):\n`;
  window.scrollTo(0, 0);
  $("suggestNote").focus();
}
// In the Dashboard: every published list, and a way to take one down.
function showPublished() {
  const rows = dash.published.map((list) => {
    const li = el("li"), words = el("div", "dash-main"), link = el("a", "", list.title);
    link.href = `/#list/${list.id}`; link.target = "_blank"; link.rel = "noopener";
    words.append(list.blocked ? el("strong", "", list.title) : link, el("span", "muted", [list.by && `By ${list.by}`, list.owner, shortDate(localDay(new Date(list.at))), list.blocked ? "taken down" : ""].filter(Boolean).join(" · ")));
    const act = button(list.blocked ? "dash-edit" : "dash-remove", list.blocked ? "Allow again" : "Take down", async () => {
      if (!list.blocked && !confirm(`Take down ${list.title}? Its maker keeps it as a draft but can't publish it again unless you allow it.`)) return;
      act.disabled = true;
      try { dash.published = (await send(`/api/admin/lists/${list.id}`, "PUT", { blocked: !list.blocked })).published; showPublished(); }
      catch (error) { act.disabled = false; say(error.message); }
    });
    act.setAttribute("aria-label", `${act.textContent}: ${list.title}`);
    li.append(words, act);
    return li;
  });
  const all = el("ul", "dash-list");
  all.append(...rows);
  $("publishedLists").replaceChildren(el("p", "dash-lead", "Lists people have published. Drafts aren't shown."), rows.length ? all : el("p", "dash-empty", "None yet."));
  $("publishedCount").textContent = rows.length || "";
}
function readPick(pick, list) {
  const times = showingsOf(pick), card = el("section", "pick-card" + (times.length ? "" : " is-over"));
  card.style.setProperty("--cat", colorOf(pick.category));
  card.append(el("h3", "", pick.title), el("p", "pick-venue", times.length ? [venueName(pick), regularly(pick, times)].filter(Boolean).join(" · ") : `${venueName(pick)} · ${pastDates(pick)}`));
  if (pick.note) card.append(el("p", "pick-note", pick.note));
  if (!times.length) return card;
  if (pick.own) { // it has no page here, so its link is the way to it
    const row = el("div", "pick-times"), link = el("a", "small-button", "Event page ↗");
    if (times[0].start) row.append(el("span", "pick-time is-own", showingText(times[0])));
    link.href = pick.url; link.target = "_blank"; link.rel = "noopener nofollow";
    if (pick.url) row.append(link);
    if (row.firstChild) card.append(row);
    return card;
  }
  const few = regularly(pick, times) ? 3 : PICK_TIMES, open = listsPage.expanded.has(pick.key), row = el("div", "pick-times");
  for (const x of open ? times : times.slice(0, few)) {
    const b = button("pick-time", showingText(x), () => openDetail([x.id], 0));
    b.setAttribute("aria-label", `${pick.title}, ${showingText(x)}: details`);
    row.append(b);
  }
  if (!open && times.length > few) row.append(button("clear-link", `${times.length - few} more`, () => {
    listsPage.expanded.add(pick.key);
    const fresh = readPick(pick, list);
    card.replaceWith(fresh);
    fresh.querySelectorAll(".pick-time")[few].focus();
  }));
  card.append(row);
  return card;
}

function previewBar(list) {
  const bar = el("div", "list-bar");
  bar.append(button("small-button", "‹ Back to editing", () => { listsPage.preview = false; redrawLists(); window.scrollTo(0, 0); }),
    el("span", "list-state", list.public ? "Published" : `${listState(list)}: only you can see this`));
  return bar;
}

// ---- Editing

function wordsField(label, value, { long = false, limit, hint = "", field, save }) {
  const wrap = el("label", ""), input = el(long ? "textarea" : "input");
  if (!long) input.type = "text"; else input.rows = 3;
  input.value = wording.get(field)?.value ?? value; input.maxLength = limit; input.placeholder = hint;
  input.oninput = () => saveWords(field, input.value, () => save(input.value));
  input.onchange = () => wording.get(field)?.send();
  wrap.append(el("span", "", label), input);
  return wrap;
}

function editList(list) {
  const words = (name) => (value) => {
    if (name === "title" && !value.trim()) { listNews("Give it a title to save this."); return undefined; }
    list[name] = value;
    return changeList(list.id, { [name]: value }, { quiet: true });
  };
  const bar = el("div", "list-bar");
  const saved = el("span", "list-saved", "");
  saved.setAttribute("role", "status");
  bar.append(button("small-button", "‹ My lists", () => { flushWords(); openList(""); }), el("span", "list-state", listState(list)), saved);

  const act = el("div", "list-acts");
  const preview = button("small-button", "Preview", () => { flushWords(); listSaves.then(() => { listsPage.preview = true; redrawLists(); window.scrollTo(0, 0); }); });
  const copyText = button("small-button", "Copy as text", () => { flushWords(); copyFrom(copyText, listAsText(myList(list.id) || list), "Copied"); });
  if (list.public) {
    const link = button("small-button primary", "Copy link", () => copyFrom(link, listLink(list.id), "Link copied"));
    act.append(link, preview, copyText, button("small-button", "Unpublish", () => {
      if (confirm("Unpublish this list? Its link stops working until you publish it again.")) changeList(list.id, { public: false });
    }));
  } else {
    const publish = button("small-button primary", "Publish", () => changeList(list.id, { public: true }));
    publish.disabled = !list.picks.length || list.blocked;
    act.append(publish, preview, copyText);
  }
  preview.disabled = copyText.disabled = !list.picks.length;

  const fields = el("div", "fields list-fields");
  fields.append(wordsField("Title", list.title, { limit: 100, field: `title|${list.id}`, save: words("title") }),
    wordsField("From", list.by, { limit: 60, field: `by|${list.id}`, hint: "Your name, as readers will see it", save: words("by") }),
    wordsField("Introduction", list.intro, { long: true, limit: 2000, field: `intro|${list.id}`, hint: "Optional", save: words("intro") }));

  const picks = list.picks.map((pick, i) => editPick(list, pick, i));
  const heading = el("div", "list-top list-h");
  const adds = el("div", "list-adds");
  adds.append(button("small-button", "Add your own", () => openOwn(list.id)), button("small-button primary", "+ Add events", () => addEvents(list)));
  heading.append(el("h3", "", `Picks (${list.picks.length})`), adds);
  const remove = button("clear-link list-delete", "Delete this list", async () => {
    if (!confirm(`Delete ${list.title}? This can't be undone.`)) return;
    flushWords();
    if (await changeLists(`/api/lists/${list.id}`, "DELETE", undefined, { quiet: true })) { wording.clear(); openList(""); }
  });
  return [bar, act, ...(list.blocked ? [el("p", "list-lead", "The site's owner took this list down, so it can't be published. Think that's a mistake? Use Say Smth to get in touch.")] : []), fields, heading, ...(list.picks.length ? [] : [el("p", "list-lead", "Nothing on it yet. Browse what's on, or add your own event that isn't on this site.")]), ...picks, remove];
}

function editPick(list, pick, i) {
  const card = el("section", "pick-card"), top = el("div", "pick-head"), words = el("div");
  card.style.setProperty("--cat", colorOf(pick.category));
  const times = showingsOf(pick);
  words.append(el("h3", "", pick.title), el("p", "pick-venue", `${venueName(pick)} · ${times.length ? (times.length > 1 ? `${times.length} showtimes, next ` : "") + (showingText(times[0]) || "no date given") : delisted(pick) ? "no longer listed by the venue; it may be cancelled" : "no dates left, so it's under Been and gone"}`));
  const move = (by) => {
    const order = list.picks.map((p) => p.key);
    order.splice(i + by, 0, ...order.splice(i, 1));
    changeList(list.id, { order }).then(() => document.querySelectorAll("#listsView .pick-card")[i + by]?.querySelector(by < 0 ? ".move-up" : ".move-down").focus());
  };
  const up = button("small-button move-up", "↑", () => move(-1)), down = button("small-button move-down", "↓", () => move(1));
  up.setAttribute("aria-label", `Move ${pick.title} up`); down.setAttribute("aria-label", `Move ${pick.title} down`);
  up.disabled = i === 0; down.disabled = i === list.picks.length - 1;
  const off = button("small-button", "✕", () => {
    flushWords();
    const noted = myList(list.id)?.picks.find((p) => p.key === pick.key)?.note || pick.note;
    if (!noted || confirm(`Remove ${pick.title}, with your note?`)) changeList(list.id, { remove: pick.key });
  });
  off.setAttribute("aria-label", `Remove ${pick.title}`);
  const buttons = el("div", "pick-buttons");
  if (pick.own) buttons.append(button("small-button pick-edit", "Edit", () => openOwn(list.id, pick)));
  buttons.append(up, down, off);
  top.append(words, buttons);
  const fields = el("div", "fields");
  fields.append(wordsField("Why go?", pick.note, { long: true, limit: 1000, field: `note|${list.id}|${pick.key}`, save: (note) => {
    pick.note = note;
    return changeList(list.id, { pick: { key: pick.key, note } }, { quiet: true });
  } }));
  card.append(top, fields);
  const all = showingsOf(pick, true);
  if (all.length > 1 || all.length > times.length) card.append(pickDates(list, pick, all));
  return card;
}

// The show's other dates, to add some or all of them.
function pickDates(list, pick, all) {
  const box = el("details", "pick-dates"), title = el("summary", "", pick.only.length && showingsOf(pick).length < all.length ? `Select additional showtimes (${all.length - showingsOf(pick).length} more)` : `All ${all.length} showtimes are on the list: change`);
  const rows = all.map((x) => {
    const row = el("label", "check"), tick = el("input");
    tick.type = "checkbox"; tick.value = x.id; tick.checked = !pick.only.length || pick.only.includes(x.id);
    row.append(tick, el("span", "", [showingText(x), x.details].filter(Boolean).join(" · ")));
    return row;
  });
  const ticks = rows.map((row) => row.firstChild), problem = el("p", "hint", "Select all also includes any dates added later.");
  const save = button("small-button primary", "Save showtimes", () => {
    const only = ticks.filter((t) => t.checked).map((t) => t.value);
    if (!only.length) { problem.textContent = "Select at least one."; return; }
    if (only.length < ticks.length && only.length > 60) { problem.textContent = "Select up to 60, or all of them."; return; }
    changeList(list.id, { pick: { key: pick.key, only: only.length === ticks.length ? [] : only } });
  });
  const every = button("small-button", "Select all", () => { for (const t of ticks) t.checked = true; });
  const none = button("small-button", "Clear", () => { for (const t of ticks) t.checked = false; });
  const choices = el("div", "pick-date-list"), foot = el("div", "buttons");
  choices.append(...rows);
  foot.append(save, every, none);
  box.append(title, choices, problem, foot);
  return box;
}

// -------------------------------------------------------- first visit
//
// Shown once per browser, and only to someone who opened the site itself:
// never on top of a shared event or a post on its way in.

let greet = false;
function firstVisit() {
  try { return !localStorage.getItem("welcomed"); } catch { return false; } // can't remember it, so don't nag
}
function showWelcome() {
  try { localStorage.setItem("welcomed", "1"); } catch { /* shown again next time */ }
  $("welcome").showModal();
  $("welcomeTonight").focus({ preventScroll: true });
  $("welcome").scrollTop = 0; // on a small phone, start at the top of the note
}
$("welcomeSuggest").onclick = async () => { $("welcome").close(); await setTab("suggest"); window.scrollTo(0, 0); };
$("howItWorks").onclick = $("howMenu").onclick = $("howPhone").onclick = showWelcome;
$("welcomeAll").onclick = () => $("welcome").close();
$("welcomeTonight").onclick = async () => {
  $("welcome").close();
  if (state.tab !== "all") await setTab("all");
  // Late at night there may be nothing left; Upcoming says so and shows what's next.
  setRange(state.events.length && !state.events.some((e) => passesFilters(e, { anyDate: true }) && firstDay(e) === today()) ? "upcoming" : "tonight");
  window.scrollTo(0, 0);
};

// ------------------------------------------- an address for what's filtered
//
// #events?category=comedy&where=somerville&when=weekend, or #venue/the-druid. Dates
// like "weekend" mean the coming one for whoever opens it. Distance from home and
// showing hidden events are personal, so they're never in it. Anything it doesn't
// know is skipped.

const slug = (name) => name.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/&/g, " and ").replace(/['’]/g, "")
  .replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "") || name;
const WHEN = { "": "any", 30: "next-30-days" }; // the other choices go by their own names
const clockSlug = (m) => `${Math.floor(m / 60) % 12 || 12}${m % 60 ? ":" + String(m % 60).padStart(2, "0") : ""}${m % 1440 < 720 ? "am" : "pm"}`;
const areaSlug = (key) => key.split("|").slice(1).map(slug).join("/");

function filterAddress(f = state) {
  const said = [], list = (set, toSlug) => [...set].map(toSlug).sort().map((x) => encodeURIComponent(x).replace(/%2F/g, "/")).join(",");
  const say = (name, value) => { if (value) said.push(`${name}=${value}`); };
  if (!f.venue && f.search.trim()) said.push(new URLSearchParams({ search: f.search.trim() }).toString());
  say("category", list(f.categories, slug));
  say("not-category", list(f.notCategories, slug));
  say("where", list(f.areas, areaSlug));
  say("not-where", list(f.notAreas, areaSlug));
  const { dateFrom: from, dateTo: to } = f;
  if (f.date === "custom") say("when", from && to ? (from === to ? from : `${from}-to-${to}`) : from ? `from-${from}` : `until-${to}`);
  else if (f.date !== (f.venue ? "" : "upcoming")) say("when", WHEN[f.date] || f.date);
  if (f.timeFrom !== DAY_START) say("after", clockSlug(f.timeFrom));
  if (f.timeTo !== DAY_END) say("until", clockSlug(f.timeTo));
  const place = f.venue ? `venue/${encodeURIComponent(slug(f.venue))}` : said.length ? "events" : "";
  return place + (said.length ? `?${said.join("&")}` : "");
}

// Dates in an address, as {date, dateFrom, dateTo}; {passed} if they're over; null if it isn't one.
function readWhen(text) {
  const real = (d) => { const at = new Date(`${d}T12:00:00Z`); return !isNaN(at) && at.toISOString().slice(0, 10) === d; };
  const found = text.match(/^(from-|until-)?(\d{4}-\d\d-\d\d)(?:-to-(\d{4}-\d\d-\d\d))?$/);
  if (!found) {
    const date = Object.keys(PICKED).concat("upcoming").find((k) => (WHEN[k] || k) === text);
    return date === undefined ? null : { date, dateFrom: "", dateTo: "" };
  }
  const [, open, one, other] = found;
  if (!real(one) || (other && (open || !real(other)))) return null;
  const [from, to] = open === "from-" ? [one, ""] : open ? ["", one] : [one, other || one].sort();
  if (to && to < today()) return { passed: from === to ? shortDate(to) : from ? `${shortDate(from)}–${shortDate(to)}` : `until ${shortDate(to)}` };
  return { date: "custom", dateFrom: from, dateTo: to };
}
function readClock(text) {
  const found = (text || "").match(/^(\d{1,2})(?::(00|30))?(am|pm)$/);
  if (!found || found[1] < 1 || found[1] > 12) return null;
  const m = (found[1] % 12) * 60 + Number(found[2] || 0) + (found[3] === "pm" ? 720 : 0);
  return m >= DAY_START && m < DAY_END ? m : null;
}

// Show exactly what an address says.
const linkDates = { passed: "", at: "" };
function openFilters(text) {
  const cut = text.indexOf("?"), path = cut < 0 ? text : text.slice(0, cut);
  const query = new URLSearchParams(cut < 0 ? "" : text.slice(cut + 1));
  const values = (name) => new Set((query.get(name) || "").toLowerCase().split(",").filter(Boolean));
  Object.assign(state, startFilters("all"));
  let name = path.startsWith("venue/") ? path.slice(6) : "";
  try { name = decodeURIComponent(name); } catch { /* it wasn't encoded */ }
  name = name.slice(0, 120);
  if (/[^\s-]/.test(name)) {
    const there = state.events.find((e) => nameKey(venueName(e)) === nameKey(name));
    state.venue = state.search = there ? venueName(there) : name.split(/[\s-]+/).filter(Boolean).map(capital).join(" ");
    Object.assign(state, { date: "", display: "list", showHidden: Boolean(there) && allHiddenAt(state.venue) });
  } else state.search = (query.get("search") || "").trim().slice(0, 200);
  const categories = new Map([...categoryGroups().values()].flat().map((key) => [slug(key), key]));
  const areas = new Map(cityList().flatMap((c) => [cityKey(c.city), ...[...c.hoods].map((h) => hoodKey(c.city, h))]).map((key) => [areaSlug(key), key]));
  // Cities before their neighborhoods, as if picked by hand.
  const known = (name, from) => [...values(name)].filter((x) => from.has(x)).sort((a, b) => a.includes("/") - b.includes("/")).map((x) => from.get(x));
  for (const key of known("category", categories)) pick(state.categories, state.notCategories, key, "include");
  for (const key of known("not-category", categories)) pick(state.categories, state.notCategories, key, "exclude");
  for (const key of known("where", areas)) pickArea(key, "include");
  for (const key of known("not-where", areas)) pickArea(key, "exclude");
  const after = readClock(query.get("after")), until = readClock(query.get("until"));
  if (after === null || until === null || until - after >= 30) Object.assign(state, { timeFrom: after ?? DAY_START, timeTo: until ?? DAY_END });
  const { passed = "", ...dates } = readWhen(query.get("when") || "") || {};
  Object.assign(state, dates);
  Object.assign(linkDates, { passed, at: filterAddress() });
  filtersChanged();
}
// Said until the filters change.
function passedNote() {
  if (linkDates.at !== filterAddress()) linkDates.passed = "";
  return linkDates.passed ? el("p", "today-over", `The dates in that link (${linkDates.passed}) have passed, so here's what's coming up.`) : null;
}

$("shareView").onclick = () => {
  const { Category, Time } = filterValues(), where = pickWords(areaWords());
  const title = [state.search, Category, where, Time, state.venue && !state.date ? "" : (pickedDates() || ["Upcoming"])[0]].filter(Boolean).join(" · ");
  if (state.maxMiles) tell("The link leaves out your distance from home.");
  shareLink($("shareView"), title, `${location.origin}/#${filterAddress()}`);
};

// ------------------------------------------------- addresses and Back
//
// Each tab has an address (#foryou, #saved, #somewhere/favorites), and so does an
// event (#event/<id>), which works as a link for anyone. An open event or
// window counts as one step on top of its tab, so Back closes it first.
// Do Smth's filters are in its address too (filterAddress), but changing them isn't a step.

const typedIn = { ownDialog: ownChanged, handDialog: handChanged, onceDialog: onceChanged, postDialog: () => Boolean($("postText").value.trim()) };

// For you ("foryou": new this week, then suggestions) is set aside for now. To bring
// it back: its button in index.html, and foryou: "foryou" here.
const PLACES = { all: "", mine: "saved", venues: "somewhere", suggest: "say-smth", lists: "saved/lists" };
const address = { timer: 0, later: 0, returning: false, scroll: {}, open: [], asked: null };
history.scrollRestoration = "manual";

function wantedPlace() {
  const inList = state.tab === "lists" && listsPage.id; // one list is #list/<id>
  const sub = state.tab === "venues" && state.prefs !== "venues" ? `/${state.prefs}` : "";
  return { route: inList ? `list/${listsPage.id}` : PLACES[state.tab] + sub, filters: state.tab === "all" ? filterAddress() : "", overlay: address.open.length > 0,
    event: $("detail").open && state.detail ? state.detail.ids[state.detail.index] : "" };
}
const placeUrl = (p) => location.pathname + location.search + (p.event ? `#event/${p.event}` : p.route || p.filters ? `#${p.route || p.filters}` : "");
// What a texted link previews as comes from a page the server makes, which then opens #event/<id>.
const eventLink = (id) => `${location.origin}/api/public/event/${id}`;
function placeIn(hash) { // filters: undefined leaves them as they are
  const event = hash.match(/^#event\/([0-9a-f]{40})$/);
  if (event) return { route: "", overlay: true, event: event[1] };
  if (/^#(events(\?|$)|venue\/.)/.test(hash)) return { route: "", overlay: false, event: "", filters: hash.slice(1) };
  if (/^#list\/[0-9a-f]{12}$/.test(hash)) return { route: hash.slice(1), overlay: false, event: "" };
  const [name, sub] = hash.slice(1).replace(/^sources/, "somewhere").replace(/^suggest$/, "say-smth").replace(/^lists$/, "saved/lists").split("/"), known = Object.values(PLACES).includes(name);
  if (name === "saved" && sub === "lists") return { route: PLACES.lists, overlay: false, event: "" };
  return { route: known ? name + (name === "somewhere" && ["favorites", "hidden"].includes(sub) ? `/${sub}` : "") : "", overlay: false, event: "" };
}

// Bring the address in line with the screen. It waits a moment, so that one
// form closing as the next one opens isn't a step.
function syncSoon() { clearTimeout(address.timer); address.timer = setTimeout(syncPlace, 60); }
function syncPlace() {
  if (address.asked || address.returning) return; // still arriving somewhere
  stampFilters();
  const now = history.state || { route: "", overlay: false, event: "" }, want = wantedPlace();
  if (now.overlay && !want.overlay && now.route === want.route) { address.returning = true; history.back(); }
  else if (now.overlay ? now.overlay !== want.overlay || now.route !== want.route || now.event !== want.event : now.event !== want.event && !want.overlay) history.replaceState(want, "", placeUrl(want));
  else if (now.overlay !== want.overlay || now.route !== want.route) history.pushState(want, "", placeUrl(want));
}

// Changing a filter rewrites the current address. (Browsers limit how often, so render waits for a pause.)
function stampFilters() {
  const now = history.state || { route: "", overlay: false, event: "" };
  if (address.asked || address.returning || now.overlay || now.route || !tabFilters.all) return;
  const place = { ...now, filters: filterAddress(tabFilters.all) };
  if ((now.filters || "") !== place.filters) history.replaceState(place, "", placeUrl(place));
}

async function goTo(route) {
  const [name, sub] = route.split("/");
  let tab = name === "list" || route === PLACES.lists ? "lists" : Object.keys(PLACES).find((t) => PLACES[t] === name) || "all";
  if (tab === "lists") { flushWords(); Object.assign(listsPage, { id: name === "list" ? sub : "", adding: "", preview: false, drawn: "", expanded: new Set() }); }
  if (!signedIn() && !["venues", "suggest", "lists"].includes(tab)) tab = "all";
  if (tab === "venues") state.prefs = sub || "venues";
  await setTab(tab);
}
function openLinked(id) {
  if (eventById(id)) openDetail([id], 0);
  else setStatus("That event is over or no longer listed.");
}

// Where the page was opened, or reloaded: a tab, or an event on top of one.
async function openPlace() {
  const place = address.asked;
  if (!place) return;
  if (place.route !== wantedPlace().route) await goTo(place.route);
  address.asked = null;
  if (place.apply && state.tab === "all") openFilters(place.filters);
  if (place.event) openLinked(place.event);
  syncSoon();
}

window.addEventListener("popstate", async (event) => {
  if (address.returning) { address.returning = false; syncSoon(); return; }
  if (location.hash.startsWith("#post=")) return;
  const place = event.state || placeIn(location.hash); // no state: an address typed or pasted in
  if (!event.state) history.replaceState({ ...place, overlay: false, event: "" }, "", placeUrl({ route: place.route, filters: place.filters }));
  // A link opens with just its own filters. Going back to a step keeps what an address leaves out (distance, say).
  const apply = () => place.filters !== undefined && !place.route && (!event.state || place.filters !== filterAddress());
  if (address.asked && !place.event && !place.route) { address.asked = { ...place, apply: place.filters !== undefined }; return; } // still loading
  const top = address.open.at(-1);
  if (top && !place.event) {
    if (typedIn[top.id]?.() && !confirm("Close this without saving?")) { syncSoon(); return; }
    top.close();
  }
  if (place.route !== wantedPlace().route) {
    await goTo(place.route);
    if (state.tab === "all" && apply()) openFilters(place.filters);
    window.scrollTo(0, address.scroll[place.route] || 0);
  } else if (apply()) { openFilters(place.filters); window.scrollTo(0, 0); }
  if (place.event && state.events.length) openLinked(place.event);
  syncSoon();
});

// Every dialog, in the order they were opened.
new MutationObserver((changes) => {
  for (const { target } of changes) {
    if (target.tagName !== "DIALOG") continue; // a <details> opens too, but isn't a step
    address.open = address.open.filter((d) => d !== target);
    if (target.open) address.open.push(target);
  }
  syncSoon();
}).observe(document.body, { subtree: true, attributeFilter: ["open"] });

// Filters survive a reload, but not a new visit.
// Rename this when what a filter saves changes meaning, so open tabs start fresh:
// "filters" had 6-9 PM in it even for any time, from before the Time slider.
function rememberFilters() {
  tabFilters[state.tab] = Object.fromEntries(Object.keys(noFilters()).map((k) => [k, state[k]]));
  try { sessionStorage.setItem(FILTERS, JSON.stringify(tabFilters, (k, v) => (v instanceof Set ? { set: [...v] } : v))); } catch { /* not remembered */ }
}
function recallFilters() {
  try {
    const kept = JSON.parse(sessionStorage.getItem(FILTERS) || "{}", (k, v) => (v && Array.isArray(v.set) ? new Set(v.set) : v));
    for (const [tab, filters] of Object.entries(kept)) {
      if (tab in PLACES && !(filters.dateFrom && filters.dateFrom < today()) && !(filters.dateTo && filters.dateTo < today())) tabFilters[tab] = { ...startFilters(tab), ...filters };
    }
  } catch { /* start fresh */ }
  if (tabFilters.all) { Object.assign(state, tabFilters.all); syncFilters(); }
}

window.addEventListener("hashchange", () => { if (takeShared() && state.events.length) openShared(); });

trackHeader();
(async function start() {
  const reloaded = Boolean(history.state);
  if (!location.hash.startsWith("#post=")) {
    address.asked = history.state ? { ...history.state, overlay: Boolean(history.state.event) } : placeIn(location.hash);
    if (!history.state || !history.state.event) history.replaceState({ route: address.asked.route, filters: address.asked.filters, overlay: false, event: "" }, "", placeUrl({ route: address.asked.route, filters: address.asked.filters }));
  }
  greet = !takeShared() && !location.hash && firstVisit();
  state.token = storedToken();
  recallFilters();
  // A link's filters replace this tab's. On a reload they're the same, unless the remembered dates have passed.
  const { asked } = address;
  if (asked && !asked.route && asked.filters !== undefined) asked.apply = !reloaded || asked.filters !== filterAddress();
  document.body.classList.toggle("guest", !state.token);
  const config = await (await askedEarly("/api/config") || await fetch("/api/config")).json();
  state.dev = config.dev;
  $("signOut").hidden = config.dev;
  $("signOutMenu").hidden = config.dev;
  if (config.dev) return load();
  loadGoogle(config.client_id);
  load();
})();
