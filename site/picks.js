"use strict";
// Which of a day's events are shown first; the rest are folded. Nothing here touches the page.
//
// Each part of the day is filled one event at a time with the one that scores highest.
// Rare things score most, and each one chosen lowers the score of others in its category
// or at its venue, and a little of those starting around the same time, so a day comes
// out varied. Something on for weeks scores nothing, and a quiet day stays short.

// The parts of a day, how many events each holds and when it starts and ends.
// On Friday and weeknights, only what's on after work.
const PICK_EVENING = 17 * 60, PICK_LATE = 21 * 60;
const PICK_NIGHT_ENDS = 4 * 60; // until then it's still the night before: 1 AM is late, not early
const PICK_PARTS = {
  weekend: [{ name: "Daytime", size: 4, from: 0 }, { name: "Evening", size: 5, from: PICK_EVENING }, { name: "Late", size: 3, from: PICK_LATE }],
  friday: [{ name: "Daytime", size: 0, from: 0 }, { name: "Evening", size: 6, from: PICK_EVENING }, { name: "Late", size: 3, from: PICK_LATE }],
  weeknight: [{ name: "Daytime", size: 0, from: 0 }, { name: "Evening", size: 8, from: PICK_EVENING }],
};
const PICK_LIKED = 2; // a show you liked counts as at least this rare, even if it's on every week
const PICK_FEW_DATES = 3; // this many or fewer is rare
const PICK_CATEGORY_MOST = 3, PICK_CATEGORY_MOST_MORE = 4; // in one part; the second for a category you want more of
const PICK_VENUE_MOST = 2; // in the whole day

// Starting around when something chosen does, so that early and late both get in. Less
// than the smallest step between scores (0.1), however many are chosen: it only settles ties.
const PICK_SAME_TIME = 0.09, PICK_TIME_APART = 2 * 60; // the most it costs, and how far apart costs nothing

const pickMinutes = (row) => (row.minutes === null || row.minutes === undefined ? null : row.minutes < PICK_NIGHT_ENDS ? row.minutes + 24 * 60 : row.minutes);
// "The Debut (2026)", "The Debut in 35mm" and "The Debut" are one title.
const pickTitle = (row) => row.title.trim().toLowerCase().replace(/’/g, "'").replace(/\s+(?:in|on)\s+(?:\d+\s?mm|imax|3-?d)$/, "").replace(/\s+\((?:\d{4}|dubbed|subtitled)\)$/, "");

// How unusual an event is, from 0 (always folded) to 3.5.
function rarity(row, weekend) {
  const { category, dates } = row, few = dates <= PICK_FEW_DATES;
  // Who's on isn't listed, so any night of comedy could be a good one. A visiting act still beats a house show.
  if (category === "comedy") return few ? 3 : 2.4;
  if (row.weekly || category === "trivia") return 0;
  // There are a lot of these, so not just for being different. A library's classes and
  // clubs only take a place nothing else could: just enough to clear PICK_SAME_TIME.
  if (category === "community") return !few ? 0 : row.library ? 0.1 : 1.6;
  const film = category === "film", small = film && !row.chain ? 0.5 : 0;
  if (film && row.screens >= 3) return 0; // playing all over town
  // Theaters list a film's dates a week or two at a time, so the last one listed isn't the end of its run.
  if (dates === 1 || (row.edge && !film)) return 3 + small;
  if (few) return 2.4 + small;
  // Weekend days are quiet, so a matinee or a film at a small theater can fill a gap.
  const daytime = pickMinutes(row) < PICK_EVENING;
  return weekend && daytime && (category === "theater" || small) ? 1.2 + small : 0;
}

// A day's rows as `{ parts: [{ name, rows }], rest: [rows] }`, each row in one of them.
// `weekday`: 0 is Sunday. `more`, `less`: Sets of category keys. `savedVenues`: a Set of
// venue names. A row is `{ category, title, venue, minutes, dates, edge, screens, chain,
// weekly, pinned, library, liked, disliked, taste }`: `minutes` after midnight, null if no time is given; `dates`, how many
// the venue lists; `edge`, "opening" or "closing" at either end of a longer run; `screens`,
// how many theaters have the film; `chain`, at a big chain's; `pinned`, always shown;
// `library`, from a library's own calendar, not just held at one. From your thumbs (see
// tasteFor in day.js): `liked` and `disliked`, that very show, and `taste`, how much more or less
// its venue and category are to your liking. These four may be left out.
function pickDay(rows, { weekday, more = new Set(), less = new Set(), savedVenues = new Set() }) {
  const weekend = weekday === 0 || weekday === 6;
  const parts = PICK_PARTS[weekend ? "weekend" : weekday === 5 ? "friday" : "weeknight"];
  // No time given: most likely the evening, so at the end of that.
  const partOf = (row) => { const m = pickMinutes(row); return m === null ? parts[1] : parts.findLast((part) => m >= part.from); };
  // In time order, and by name when that's the same, so the order they came in never matters.
  const text = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const byTime = (a, b) => (pickMinutes(a) ?? Infinity) - (pickMinutes(b) ?? Infinity) || 0;
  const sorted = [...rows].sort((a, b) => byTime(a, b) || text(a.title, b.title) || text(a.venue, b.venue));

  // What's pinned takes nobody's place, but the same title isn't shown again beside it.
  const shown = new Set(sorted.filter((row) => row.pinned));
  const titles = new Set([...shown].map(pickTitle)), venues = new Map();
  const base = new Map();
  for (const row of sorted) {
    const rare = row.pinned || pickMinutes(row) === null || less.has(row.category) || row.disliked ? 0 : Math.max(rarity(row, weekend), row.liked ? PICK_LIKED : 0);
    if (rare) base.set(row, rare + (more.has(row.category) ? 1.6 : 0) + (savedVenues.has(row.venue) ? 0.5 : 0) + (row.taste || 0));
  }
  for (const part of parts) {
    const able = [...base.keys()].filter((row) => partOf(row) === part), categories = new Map(), times = [];
    const crowding = (row) => PICK_SAME_TIME * Math.max(0, 1 - Math.min(...times.map((m) => Math.abs(m - pickMinutes(row)))) / PICK_TIME_APART);
    for (let left = part.size; left > 0; left--) {
      let best = null, most = 0; // nothing at 0 or less: better a short list than a padded one
      for (const row of able) {
        const alike = categories.get(row.category) || 0, there = venues.get(row.venue) || 0;
        if (shown.has(row) || titles.has(pickTitle(row)) || there >= PICK_VENUE_MOST) continue;
        if (alike >= (more.has(row.category) ? PICK_CATEGORY_MOST_MORE : PICK_CATEGORY_MOST)) continue;
        const score = base.get(row) - alike - 0.6 * there - crowding(row);
        if (score > most + 1e-9) { best = row; most = score; } // a tie goes to the earlier one
      }
      if (!best) break;
      shown.add(best);
      titles.add(pickTitle(best));
      times.push(pickMinutes(best));
      categories.set(best.category, (categories.get(best.category) || 0) + 1);
      venues.set(best.venue, (venues.get(best.venue) || 0) + 1);
    }
  }
  return {
    parts: parts.map((part) => ({ name: part.name, rows: sorted.filter((row) => shown.has(row) && partOf(row) === part) })).filter((part) => part.rows.length),
    rest: sorted.filter((row) => !shown.has(row)),
  };
}
