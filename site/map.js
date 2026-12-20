"use strict";
// The All tab as a map: one marker per venue, and beside it the venues or one
// venue's events. Loaded by app.js when Map is first opened; uses its globals.
// The background map is OpenFreeMap (OpenStreetMap data), drawn by MapLibre.

const MAPLIBRE = "./vendor/maplibre-6.23.0/";
const MAP_STYLES = { light: "https://tiles.openfreemap.org/styles/positron", dark: "https://tiles.openfreemap.org/styles/dark" };
const DOWNTOWN = [42.36, -71.08];
const CORE_MILES = 7;     // farther venues don't stretch the first view
const SAME_PLACE = 0.012; // miles: rooms in one building share a marker
const CROWDED = 38;       // pixels: markers closer than this are combined until you zoom in
const NOWHERE = "nowhere";

const mapUi = { gl: null, map: null, failed: false, loading: false, cameFrom: null, later: 0, markers: [], home: null, places: [], unplaced: [], selected: null, framed: false };
const darkMode = window.matchMedia("(prefers-color-scheme: dark)");
const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

// ------------------------------------------------------------ what to show

// With no date picked, the next 7 days: a map of every date answers nothing.
const nearTerm = () => !state.date && !state.mapAll;

function gatherPlaces(events) {
  const places = [];
  const byVenue = new Map();
  const unplaced = [];
  for (const e of events) {
    const at = point(e.geo);
    if (!at || at.some(Number.isNaN)) { unplaced.push(e); continue; }
    const name = venueName(e), key = `${name}|${e.geo}`;
    let place = byVenue.get(key) || places.find((p) => miles(p.at, at) < SAME_PLACE);
    if (!place) places.push(place = { id: key, at, names: new Map(), events: [], types: new Map() });
    byVenue.set(key, place);
    place.events.push(e);
    place.names.set(name, (place.names.get(name) || 0) + 1);
    place.types.set(e.category, (place.types.get(e.category) || 0) + 1);
  }
  for (const p of places) {
    const names = [...p.names].sort((a, b) => b[1] - a[1]).map(([n]) => n);
    p.name = names.length > 2 ? `${names[0]} and ${names.length - 1} more` : names.join(" and ");
    p.kinds = [...p.types].sort((a, b) => b[1] - a[1]).map(([k]) => k);
    p.color = p.types.get(p.kinds[0]) >= 0.8 * p.events.length ? colorOf(p.kinds[0]) : null; // mostly one thing
    p.next = p.events.reduce((a, b) => (firstShown(b) < firstShown(a) ? b : a));
    p.away = state.home ? miles(point(state.home.geo), p.at) : null;
  }
  places.sort((a, b) => (state.home ? a.away - b.away : b.events.length - a.events.length) || a.name.localeCompare(b.name));
  return { places, unplaced };
}
// Runs that have already opened count as today, after today's timed events.
const firstShown = (e) => (e.all_day ? `${firstDay(e) < today() ? today() : firstDay(e)}T99` : `${firstDay(e)}T${String(startMinutes(e)).padStart(4, "0")}`);

function whenWords(e) {
  const day = firstDay(e) < today() ? today() : firstDay(e);
  const name = day === today() ? "Today" : day === addDays(today(), 1) ? "Tomorrow" : shortDay(day);
  return e.all_day ? name : `${name} ${timeText(e)}`;
}

function drawMap(shown) {
  const near = nearTerm(), last = addDays(today(), 6);
  const events = near ? shown.filter((e) => daysOn(e, today(), last).length) : shown;
  Object.assign(mapUi, gatherPlaces(events));
  if (mapUi.selected !== NOWHERE && !selectedPlace()) mapUi.selected = null;
  if (mapUi.selected === NOWHERE && !mapUi.unplaced.length) mapUi.selected = null;

  $("count").textContent = `${countText(events.length, "event")}${mapUi.places.length ? ` at ${countText(mapUi.places.length, "place")}` : ""}`;
  const chosen = near ? "7" : state.date || "";
  for (const b of $("mapDates").children) {
    const on = b.dataset.v === chosen;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  }
  $("mapWords").textContent = near ? "No date is picked, so the map shows the next 7 days." : state.date ? "" : "Showing every date.";
  mapUi.later = near ? shown.length - events.length : 0;
  drawPanel();
  startMap();
}

const selectedPlace = () => mapUi.places.find((p) => p.id === mapUi.selected);

$("mapDates").onclick = (event) => {
  const b = event.target.closest("button"); if (!b) return;
  state.date = b.dataset.v;
  state.mapAll = !b.dataset.v;
  filtersChanged();
};

// ------------------------------------------------------------------- panel

function drawPanel() {
  const panel = $("mapPanel");
  const place = selectedPlace();
  if (place || mapUi.selected === NOWHERE) {
    const events = place ? place.events : mapUi.unplaced;
    const back = el("button", "map-back", "‹ All places");
    back.type = "button";
    back.onclick = () => choose(null);
    const head = el("h2", "map-title", place ? place.name : "Not on the map");
    head.tabIndex = -1;
    const note = [countText(events.length, "event"), place ? areaText(place.events[0]) : "The listing's address couldn't be found",
      place && place.away !== null ? milesText(place.away) : ""].filter(Boolean).join(" · ");
    const { items, more } = collapse(events);
    panel.replaceChildren(back, head, el("p", "map-note", note), ...days(items, { more }));
    return;
  }
  const parts = [];
  if (mapUi.failed) parts.push(el("p", "map-note", "The map can't be drawn in this browser right now. Every place is listed here."));
  if (!mapUi.places.length && !mapUi.unplaced.length) {
    parts.push(el("p", "map-note", mapUi.later
      ? `Nothing matches in the next 7 days. ${countText(mapUi.later, "event")} later on: pick Every date to see ${mapUi.later === 1 ? "it" : "them"}.`
      : "No events match. Try removing a filter."));
  } else {
    parts.push(el("h2", "map-title", state.home ? "Nearest first" : "Most events first"));
  }
  const list = el("ul", "map-list");
  for (const p of mapUi.places) {
    const b = el("button", "map-place");
    b.type = "button";
    b.dataset.place = p.id;
    b.style.setProperty("--cat", p.color || "var(--muted)");
    b.append(el("span", "map-place-name", p.name), el("span", "map-place-count", countText(p.events.length, "event")),
      el("span", "map-place-more", [p.kinds.slice(0, 2).map(categoryName).join(", "), p.events[0].neighborhood || p.events[0].city,
        p.away !== null ? milesText(p.away) : ""].filter(Boolean).join(" · ")),
      el("span", "map-place-more", `${whenWords(p.next)}: ${p.next.title}`));
    b.onclick = () => choose(p.id);
    const li = el("li");
    li.append(b);
    list.append(li);
  }
  parts.push(list);
  if (mapUi.unplaced.length) {
    const b = el("button", "map-unplaced", `${countText(mapUi.unplaced.length, "event")} ${mapUi.unplaced.length === 1 ? "isn't" : "aren't"} on the map. Show ${mapUi.unplaced.length === 1 ? "it" : "them"}`);
    b.type = "button";
    b.dataset.place = NOWHERE;
    b.onclick = () => choose(NOWHERE);
    parts.push(b);
  }
  panel.replaceChildren(...parts);
}

function choose(id, fromMap = false) {
  const before = mapUi.selected;
  mapUi.selected = id;
  drawPanel();
  const panel = $("mapPanel");
  panel.scrollTop = 0;
  if (id) {
    panel.querySelector(".map-title").focus({ preventScroll: true });
    // On phones the panel is under the map: bring both into view.
    if (window.innerWidth < 760) window.scrollTo({ top: $("mapCanvas").getBoundingClientRect().top + scrollY - $("top").offsetHeight - 6, behavior: calm.matches ? "auto" : "smooth" });
  } else if (before) panel.querySelector(`[data-place="${CSS.escape(before)}"]`)?.focus();
  const place = selectedPlace(), { map } = mapUi;
  if (place && map && !fromMap) { // picked from the list: go there, and come back afterwards
    mapUi.cameFrom ||= { center: map.getCenter(), zoom: map.getZoom() };
    map.easeTo({ center: lngLat(place.at), zoom: Math.max(15, map.getZoom()) });
  } else if (!id && map && mapUi.cameFrom) {
    map.easeTo(mapUi.cameFrom);
    mapUi.cameFrom = null;
  }
  drawMarkers();
}

// --------------------------------------------------------------------- map

const lngLat = ([lat, lon]) => [lon, lat];

async function startMap() {
  if (mapUi.map) { mapUi.map.resize(); frame(); drawMarkers(); return; }
  if (mapUi.failed || mapUi.loading) return;
  mapUi.loading = true;
  try {
    const css = document.createElement("link");
    css.rel = "stylesheet"; css.href = `${MAPLIBRE}maplibre-gl.css`;
    const styled = new Promise((resolve) => { css.onload = css.onerror = resolve; });
    document.head.prepend(css); // before style.css, so ours wins
    const [gl] = await Promise.all([import(`${MAPLIBRE}maplibre-gl.mjs`), styled]);
    mapUi.gl = gl;
    const map = new gl.Map({
      container: "mapCanvas", style: MAP_STYLES[darkMode.matches ? "dark" : "light"], center: lngLat(DOWNTOWN), zoom: 11.5,
      minZoom: 8, maxZoom: 18, dragRotate: false, pitchWithRotate: false, touchPitch: false, attributionControl: { compact: false },
    });
    map.touchZoomRotate.disableRotation();
    map.keyboard.disableRotation();
    map.addControl(new gl.NavigationControl({ showCompass: false }), "top-right");
    map.getCanvas().setAttribute("aria-label", "Map. Arrow keys move it, plus and minus zoom. Every place on it is also in the list.");
    map.on("zoomend", drawMarkers);
    darkMode.addEventListener("change", () => map.setStyle(MAP_STYLES[darkMode.matches ? "dark" : "light"]));
    mapUi.map = map;
    frame();
    drawMarkers();
  } catch (error) { // no WebGL, or the library didn't load: the list still works
    mapUi.failed = true;
    $("mapCanvas").hidden = true;
    drawPanel();
  }
  mapUi.loading = false;
}

// Fit the venues. Deliberately not centered on home: the area shown is what
// the tile server gets asked for, and it shouldn't hint at where you live.
function frame() {
  const { map, places } = mapUi;
  if (!places.length) return;
  if (mapUi.framed && places.some((p) => map.getBounds().contains(lngLat(p.at)))) return;
  const core = places.filter((p) => miles(p.at, DOWNTOWN) < CORE_MILES);
  const bounds = new mapUi.gl.LngLatBounds();
  for (const p of core.length ? core : places) bounds.extend(lngLat(p.at));
  map.fitBounds(bounds, { padding: 36, maxZoom: 15, animate: mapUi.framed && !calm.matches });
  mapUi.framed = true;
}

function drawMarkers() {
  const { map, gl } = mapUi;
  if (!map) return;
  for (const m of mapUi.markers) m.remove();
  // Busiest first, each taking in the neighbors that would overlap it.
  const left = [...mapUi.places].sort((a, b) => (b.id === mapUi.selected) - (a.id === mapUi.selected) || b.events.length - a.events.length);
  const groups = [];
  for (const p of left) {
    const at = map.project(lngLat(p.at));
    const near = p.id !== mapUi.selected && groups.find((g) => !g.alone && Math.hypot(g.x - at.x, g.y - at.y) < CROWDED);
    if (near) near.places.push(p);
    else groups.push({ x: at.x, y: at.y, places: [p], alone: p.id === mapUi.selected });
  }
  mapUi.markers = groups.map((g) => {
    const [p] = g.places, several = g.places.length > 1;
    const count = g.places.reduce((n, x) => n + x.events.length, 0);
    const b = el("button", "map-marker" + (several ? " several" : "") + (p.id === mapUi.selected ? " on" : ""), count.toLocaleString("en-US"));
    b.type = "button";
    b.tabIndex = -1; // the list beside the map is the keyboard's way in
    if (!several && p.color) b.style.setProperty("--cat", p.color);
    b.title = several ? `${g.places.length} places, ${countText(count, "event")}: zoom in` : `${p.name}, ${countText(count, "event")}`;
    b.setAttribute("aria-label", b.title);
    b.onclick = (event) => {
      event.stopPropagation();
      if (!several) { choose(p.id, true); return; }
      const bounds = new gl.LngLatBounds();
      for (const x of g.places) bounds.extend(lngLat(x.at));
      map.fitBounds(bounds, { padding: 70, maxZoom: Math.min(18, Math.max(map.getZoom() + 2, 14)) });
    };
    const marker = new gl.Marker({ element: b }).setLngLat(lngLat(p.at)).addTo(map);
    if (p.id === mapUi.selected) b.style.zIndex = "3";
    return marker;
  });
  mapUi.home?.remove();
  mapUi.home = null;
  if (state.home && signedIn()) {
    const h = el("div", "map-home", "⌂");
    h.title = "Home";
    mapUi.home = new gl.Marker({ element: h, anchor: "bottom-left" }).setLngLat(lngLat(point(state.home.geo))).addTo(map);
    h.setAttribute("role", "img");
    h.setAttribute("aria-label", "Home");
  }
}
