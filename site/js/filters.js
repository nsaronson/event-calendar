"use strict";
// Repeating events, and which events the filters let through.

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
