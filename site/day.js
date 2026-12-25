"use strict";
// A day in Do Smth: its shows as rows for picks.js, where each one goes, and the words on
// the closed lines. Nothing here touches the page.
//
// A showing is one time of a show, with what picks.js asks about it, and its `event`:
// `{ event, category, title, venue, minutes, dates, edge, screens, chain, weekly, library,
// pinned, big }`; `big`, a film that's a big release.

const isWeekend = (weekday) => weekday === 0 || weekday === 6;
const byMinutes = (a, b) => (pickMinutes(a) ?? Infinity) - (pickMinutes(b) ?? Infinity) || 0;

// The first or last two days of a run of more than a few. `days` are its dates, in order.
// One already open doesn't say when it did, so only a later first date is an opening.
function edgeOf(days, day, today) {
  const at = days.indexOf(day);
  if (at < 0 || days.length <= PICK_FEW_DATES) return "";
  return at >= days.length - 2 ? "closing" : at < 2 && days[0] > today ? "opening" : "";
}

// A show's row: the facts of the one showing that stands for it. That's one you've
// starred; or on weekdays one after work; or, for a film at several theaters, where it's
// rarest; or the first.
function showRow(showings, weekday) {
  const weekend = isWeekend(weekday), late = (s) => weekend || pickMinutes(s) >= PICK_EVENING;
  const [lead] = [...showings].sort((a, b) => b.pinned - a.pinned || late(b) - late(a)
    || rarity(b, weekend) - rarity(a, weekend) || byMinutes(a, b));
  return { ...lead };
}

// Where each of a day's shows goes: `shows` is a Map of a key for each to its showings, and
// the answer a Map of the same keys to `{ row, part }`, in the order they're listed.
// `part` is "" for what's folded. Trivia always is, even what you've starred: its line names that first.
function planDay(shows, options) {
  const keys = new Map([...shows].map(([key, showings]) => [showRow(showings, options.weekday), key]));
  const trivia = [...keys.keys()].filter((row) => row.category === "trivia");
  const { parts, rest } = fillQuiet(pickDay([...keys.keys()].filter((row) => !trivia.includes(row)), options), options);
  return new Map([...parts, { name: "", rows: [...rest, ...trivia] }].flatMap(({ name, rows }) => rows.map((row) => [keys.get(row), { row, part: name }])));
}

// A day with fewer than this many picked gets the best of what's left, up to it: with a lot
// hidden, some would otherwise be nothing but closed lines. What's hidden is never in `rest`.
const QUIET_DAY = 4;
function fillQuiet({ parts, rest }, { weekday, more = new Set(), less = new Set() }) {
  const picked = parts.flatMap((part) => part.rows), added = [];
  const times = PICK_PARTS[isWeekend(weekday) ? "weekend" : weekday === 5 ? "friday" : "weeknight"];
  const partOf = (row) => times.findLast((part) => pickMinutes(row) >= part.from);
  // Big releases come after everything else, then a library's classes, then other community events.
  const worth = (row) => {
    const shown = [...picked, ...added], count = (test) => shown.filter(test).length;
    return (row.big ? -20 : row.library ? -10 : row.category === "community" ? -5 : 0) + rarity(row, isWeekend(weekday)) + (more.has(row.category) ? 1 : 0) + (row.taste || 0)
      - count((x) => x.category === row.category) - 0.6 * count((x) => x.venue === row.venue);
  };
  while (picked.length + added.length < QUIET_DAY) {
    const titles = new Set([...picked, ...added].map(pickTitle));
    // Not what isn't for you, is on every week, has no time or is before work ends, or what you want less of.
    const able = rest.filter((row) => !added.includes(row) && !row.disliked && !row.weekly && row.minutes !== null && partOf(row).size && !less.has(row.category) && !titles.has(pickTitle(row)));
    if (!able.length) break;
    added.push(able.sort((a, b) => worth(b) - worth(a) || a.screens - b.screens || byMinutes(a, b))[0]);
  }
  const names = [...new Set([...times, ...parts].map((part) => part.name))];
  return {
    parts: names.map((name) => ({ name, rows: [...(parts.find((part) => part.name === name)?.rows || []), ...added.filter((row) => partOf(row).name === name)].sort(byMinutes) }))
      .filter((part) => part.rows.length),
    rest: rest.filter((row) => !added.includes(row)),
  };
}

// What your thumbs say. `signals` are `{ dir, show, venue, category }`, `dir` 1 for a like and
// -1 for a dislike; the answer gives a show's `{ liked, disliked, taste }`. Each show counts
// once, however many of its dates you marked, and gently: some for its venue, a little for its category.
function tasteFor(signals) {
  const shows = new Map();
  for (const { dir, show, venue, category } of signals) shows.set(show, { venue, category, net: (shows.get(show)?.net || 0) + dir });
  const venues = new Map(), categories = new Map(), add = (map, key, n) => map.set(key, (map.get(key) || 0) + n);
  for (const { venue, category, net } of shows.values()) { add(venues, venue, Math.sign(net)); add(categories, category, Math.sign(net)); }
  const cap = (n, most) => Math.max(-most, Math.min(most, n));
  return ({ show, venue, category }) => {
    const net = shows.get(show)?.net || 0;
    return { liked: net > 0, disliked: net < 0, taste: cap(0.4 * (venues.get(venue) || 0), 0.8) + cap(0.15 * (categories.get(category) || 0), 0.6) };
  };
}
// What you liked, then the rest, then what isn't for you.
const byLiking = (a, b) => Boolean(b.liked) - Boolean(a.liked) || Boolean(a.disliked) - Boolean(b.disliked);

// The line something is folded into: "trivia", "weekly", "film", "time" (none listed) or its category.
function foldOf(row) {
  if (row.category === "trivia") return "trivia";
  if (row.weekly) return "weekly";
  return row.minutes === null ? "time" : row.category;
}

// Under each heading of the movies: what you'd saved, then liked, then films at the fewest theaters, then by name.
const filmOrder = (a, b) => b.pinned - a.pinned || byLiking(a, b) || a.theaters - b.theaters || a.name.localeCompare(b.name);

// "A, B, C and 5 more"
function someNames(names, most = 3) {
  if (names.length <= most) return names.join(", ");
  return `${names.slice(0, most).join(", ")} and ${names.length - most} more`;
}

// Trivia, in the order it's listed: what you'd saved, are going to or favorited, then liked, then the
// nearest (a place or category you like counts as a little nearer), or without a home address the earliest. `miles` is null if it isn't known.
function triviaOrder(rows) {
  const far = (row) => (row.miles ?? Infinity) - (row.taste || 0);
  return [...rows].sort((a, b) => b.pinned - a.pinned || byLiking(a, b) || far(a) - far(b) || byMinutes(a, b)); // Infinity - Infinity is NaN: a tie
}

// "Trivia at Kings" at Kings adds nothing to where it is; "Indie Trivia at Aeronaut" does.
function triviaKind(title) {
  const name = title.replace(/\s+(?:at|@)\s.*$/i, "").trim();
  return /^(?:the |weekly |pub |bar )*(?:trivia|quiz)(?: night)?$/i.test(name) ? "" : name;
}

// Hiding a show again on another day: how many of its days are now hidden, if that's worth
// offering to hide them all, or 0. `showings` are all of its own, as `{ day, hidden, now, left }`:
// `now`, just hidden; `left`, still ahead and not hidden. `asked` is how many days were hidden
// when this was last offered; ignored then, it waits for three more.
const OFFER_DAYS = 3;
function daysToOffer(showings, asked = 0) {
  const daysOf = (test) => new Set(showings.filter(test).map((s) => s.day));
  const now = daysOf((s) => s.now), before = daysOf((s) => s.hidden && !s.now), days = daysOf((s) => s.hidden);
  const another = [...now].some((day) => !before.has(day)), more = [...daysOf((s) => s.left)].some((day) => !now.has(day));
  return another && more && days.size >= asked + OFFER_DAYS ? days.size : 0;
}
