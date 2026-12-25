"use strict";
// The details of one event, and its menus.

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
