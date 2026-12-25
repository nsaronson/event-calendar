"use strict";
// The first visit, addresses and Back, and starting the page. Loaded last.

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
