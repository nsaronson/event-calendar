"use strict";
// A day's rows, and how each day is grouped and folded.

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
