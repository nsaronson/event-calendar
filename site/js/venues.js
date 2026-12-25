"use strict";
// Somewhere: the venues, your favorites and what you've hidden.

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
