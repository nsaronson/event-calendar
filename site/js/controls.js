"use strict";
// What the tabs, filters, menus and light/dark switch do.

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
  mapCode.src = "js/map.js";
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
