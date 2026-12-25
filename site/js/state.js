"use strict";
// What the page knows, your settings and how they're saved, and the messages at the bottom.
// Go Do Smth: browse events, keep stars/hides/going, add events to your calendar.

const TZ = "America/New_York";
// New: found in the past week, but not in the batch that came when its source was added.
const isNew = (e) => Boolean(e.first_seen) && e.first_seen >= addDays(today(), -7)
  && e.first_seen > (state.sourceStarted[e.source] || "");
// Names that differ only in capitals, accents, punctuation or spacing are the
// same venue or show ("Trivia Night!" = "trivia night"). Same rule as name_key
// in social_calendar/storage/flags.py.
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
