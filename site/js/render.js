"use strict";
// The week strip, and drawing the page.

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
