"use strict";
// Which events match what's typed in the search box. Nothing here touches the page.
//
// Every word typed must match something: the beginning of a word in the title, venue,
// area, category or details, or a kind of event (SEARCH_KINDS). Descriptions (`about`)
// say a lot in passing, so they count least: only whole words, and never the name of a
// kind of event, unless nothing else has the word. Failing that, street addresses
// count; and a word found nowhere is taken for a misspelling of one that is.

// Everyday words for kinds of event. They find these as well as the word itself.
// `strict`: too common to look for in the details or as part of a longer word
// ("free to play", "The Freestyle Clinic", a bar "on Broadway").
const SEARCH_KINDS = {
  standup: { category: "comedy" }, // "stand-up" and "stand up" too
  comedian: { category: "comedy" },
  film: { category: "film" }, // so that "films" is too
  movie: { category: "film" },
  cinema: { category: "film" },
  gig: { category: "music" },
  concert: { category: "music" },
  play: { category: "theater", strict: true },
  musical: { category: "theater" },
  theatre: { category: "theater" },
  quiz: { category: "trivia" },
  quizzes: { category: "trivia" },
  broadway: { source: "broadway-in-boston", strict: true }, // their listings don't say it
  ballet: { source: "boston-ballet" },
  dance: { source: "boston-ballet" },
  free: { free: true, strict: true },
};
const singular = (word) => (word.length > 3 && word.endsWith("s") ? word.slice(0, -1) : "");
const searchKind = (word) => [word, singular(word)].filter((w) => Object.hasOwn(SEARCH_KINDS, w)).map((w) => SEARCH_KINDS[w])[0];
const isOfKind = (e, kind) => (kind.free ? e.deal === "Free" || String(e.price) === "0" : kind.source ? e.source === kind.source : e.category === kind.category);

// Left out of a search that has other words: "jazz in Cambridge".
const FILLER = new Set("a an and at for from in near of on or the to with".split(" "));
const STREETS = { st: "street", ave: "avenue", rd: "road", blvd: "boulevard", pkwy: "parkway", hwy: "highway" };
const longStreets = (words) => words.map((w) => STREETS[w] || w);
const isStreetWord = (word) => Object.hasOwn(STREETS, word) || Object.values(STREETS).includes(word);

// "Coogan's Café & Bar" → coogans, cafe, and, bar
const searchWords = (text) => String(text || "").normalize("NFKD").toLowerCase().replace(/\p{M}|['’‘]/gu, "").replace(/&/g, " and ").match(/[\p{L}\p{N}]+/gu) || [];

// Each word of the events, with which events have it and where. Made once per list.
const searchIndexes = new WeakMap();
const forgetSearch = (events) => searchIndexes.delete(events); // something in them changed
function searchIndex(events) {
  let index = searchIndexes.get(events);
  if (index) return index;
  const places = new Map(), texts = [], streets = [], split = new Map();
  const wordsOf = (text) => { // the same titles, venues and details come up again and again
    if (!split.has(text)) split.set(text, searchWords(text));
    return split.get(text);
  };
  const add = (words, where, i) => {
    for (const word of words) {
      if (!places.has(word)) places.set(word, { name: [], details: [], about: [], address: [] });
      const list = places.get(word)[where];
      if (list[list.length - 1] !== i) list.push(i);
    }
  };
  events.forEach((e, i) => {
    // "The Druid, 1357 Cambridge St, Cambridge, MA": a name, a street and a town.
    const [venue, ...rest] = e.venue.split(",").map((part) => part.trim());
    const isStreet = (part) => /\d/.test(part) || isStreetWord(wordsOf(part).at(-1));
    const towns = rest.filter((part) => !isStreet(part) && !/^(MA|USA|United States)$/i.test(part));
    const names = [e.title, venue, e.neighborhood, e.city, e.category_name, ...towns].map(wordsOf), details = wordsOf(e.details);
    for (const words of names) add(words, "name", i);
    add(details, "details", i);
    add(wordsOf(e.about), "about", i);
    for (const part of rest.filter(isStreet)) add([...wordsOf(part), ...longStreets(wordsOf(part))], "address", i);
    texts.push(` ${[...names, details].map((words) => words.join(" ")).join(" | ")} `);
    streets.push(` ${[e.title, e.venue].map((text) => longStreets(wordsOf(text)).join(" ")).join(" | ")} `);
  });
  const sorted = [...places.keys()].sort();
  // What a misspelling can turn into, by first letter.
  const spellings = new Map();
  for (const word of new Set([...sorted.filter((w) => places.get(w).name.length), ...Object.keys(SEARCH_KINDS)])) {
    if (word.length < 4 || /\p{N}/u.test(word)) continue;
    if (!spellings.has(word[0])) spellings.set(word[0], []);
    spellings.get(word[0]).push(word);
  }
  const categoryWords = new Set([...new Set(events.map((e) => e.category_name))].flatMap(searchWords));
  searchIndexes.set(events, index = { events, categoryWords, places, texts, streets, sorted, spellings, query: null, found: null });
  return index;
}

// The events one word matches, as a Set of their positions. `whole`: not just the beginning of a word.
function eventsWith(index, word, { whole = false, streets = false, others = false } = {}) {
  const { places, sorted, texts } = index, kind = searchKind(word), found = new Set();
  const take = (w, wheres) => { const at = places.get(w); if (at) for (const where of wheres) for (const i of at[where]) found.add(i); };
  const wheres = ["name", ...(kind?.strict ? [] : ["details"]), ...(streets ? ["address"] : [])];
  const takeBeginning = (wheres) => {
    let from = 0, to = sorted.length; // the first word that could begin with it
    while (from < to) { const mid = (from + to) >> 1; if (sorted[mid] < word) from = mid + 1; else to = mid; }
    for (; from < sorted.length && sorted[from].startsWith(word); from++) take(sorted[from], wheres);
  };
  if (whole || kind?.strict) take(word, wheres);
  else takeBeginning(wheres);
  // "openmic" is "open mic"; and "openmi" on the way there, if it's nothing else.
  const partly = !found.size;
  for (let cut = 2; cut <= word.length - 2; cut++) {
    const first = word.slice(0, cut), pair = ` ${first} ${word.slice(cut)}${partly ? "" : " "}`, at = places.get(first);
    if (at) for (const i of new Set([...at.name, ...at.details])) if (texts[i].includes(pair)) found.add(i);
  }
  if (kind) index.events.forEach((e, i) => { if (isOfKind(e, kind)) found.add(i); });
  if (!kind && !index.categoryWords.has(word)) for (const w of [word, `${word}s`]) take(w, ["about"]);
  if (!found.size && singular(word)) take(singular(word), [...wheres, "about"]); // "puppets", if there's only a "puppet"
  if (!found.size && !whole && word.length > 2) takeBeginning(["about"]);
  // "somerville theater" is the Somerville Theatre; "theater" alone is only the kind of event.
  if (others && word === "theater") take("theatre", wheres);
  return found;
}

// How many letters to add, drop, swap or change to get from one word to the other.
function editsApart(a, b, change = 1) {
  let before = [], last = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const line = [i];
    for (let j = 1; j <= b.length; j++) {
      line[j] = Math.min(last[j] + 1, line[j - 1] + 1, last[j - 1] + (a[i - 1] === b[j - 1] ? 0 : change));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) line[j] = Math.min(line[j], before[j - 2] + 1);
    }
    before = last; last = line;
  }
  return last[b.length];
}

// The word on the site that a misspelled one is closest to, the commonest if several
// are; "" if none is close. The first letter has to be right, and in a short word no
// letter can be changed, as it's too often a real word: "tango" isn't "tengo".
function closeWord(index, word) {
  const most = word.length >= 8 ? 2 : word.length >= 5 ? 1 : 0;
  if (!most || /\p{N}/u.test(word)) return "";
  const uses = (w) => (searchKind(w) ? Infinity : index.places.get(w).name.length);
  let best = "", edits = most + 1;
  const words = index.spellings.get(word[0]) || [];
  const consider = (w, n) => { if (n < edits || (n === edits && best && uses(w) > uses(best))) { best = w; edits = n; } };
  for (const w of words) if (Math.abs(w.length - word.length) <= most) consider(w, editsApart(word, w, word.length < 6 ? 2 : 1));
  if (best || word.length < 6) return best;
  edits = 2; // still typing: one slip in the beginning of a longer word
  for (const w of words) for (const n of [word.length, word.length + 1]) if (w.length > n) consider(w, editsApart(word, w.slice(0, n)));
  return best;
}

// The events matching a search, as {events: a Set, instead: "karaoke"}, with `instead`
// what it looked for when a word was misspelled. null if nothing was typed.
function searchEvents(events, query) {
  if (!query.trim()) return null; // before the index: it's slow to build, and most visits never search
  const index = searchIndex(events);
  if (index.query !== query) { index.found = findEvents(index, query); index.query = query; }
  return index.found;
}
function findEvents(index, query) {
  const typed = searchWords(query);
  if (!typed.length) return null;
  const isAddress = /^\s*\d+\s+\p{L}{2}/u.test(query) || (typed.length > 1 && isStreetWord(typed.at(-1)));
  if (isAddress) { // "harvard st": that street, not everything around Harvard Square
    const street = ` ${longStreets(typed).join(" ")}`, there = index.events.filter((_, i) => index.streets[i].includes(street));
    if (there.length) return { events: new Set(there), instead: "" };
  }
  const spelled = [...typed];
  const telling = typed.map((_, i) => i).filter((i) => !FILLER.has(typed[i])), used = telling.length ? telling : typed.map((_, i) => i);
  const word = (n) => spelled[used[n]], pair = (n) => (n + 1 < used.length ? word(n) + word(n + 1) : "");
  const single = (n, streets) => eventsWith(index, word(n), { streets, others: used.length > 1, whole: word(n).length < 2 && n < used.length - 1 });
  const joined = (n) => (pair(n) ? eventsWith(index, pair(n), { whole: true }) : new Set()); // "stand up" is "standup"
  let instead = false;
  for (let n = 0; n < used.length; n++) {
    if (single(n, true).size || joined(n).size || (n && joined(n - 1).size)) continue;
    const close = closeWord(index, word(n));
    if (close) { spelled[used[n]] = close; instead = true; }
  }
  // From the nth word on: this word and the rest, or it and the next as one word.
  const both = (a, b) => (b ? new Set([...a].filter((i) => b.has(i))) : a);
  const matching = (n, streets) => {
    if (n >= used.length) return null; // no more words: anything goes
    if (searchKind(pair(n))) return both(joined(n), matching(n + 2, streets));
    const rest = both(single(n, streets), matching(n + 1, streets)), together = joined(n);
    return together.size ? new Set([...rest, ...both(together, matching(n + 2, streets))]) : rest;
  };
  let found = matching(0, isAddress);
  if (!found.size) found = matching(0, true);
  return { events: new Set([...found].map((i) => index.events[i])), instead: instead && found.size ? spelled.join(" ") : "" };
}

// The same rule for a short text, such as a venue's name: a test for whether the
// words typed all begin a word in it. No kinds or misspellings.
function textSearch(query) {
  const typed = searchWords(query), telling = typed.filter((w) => !FILLER.has(w)), words = telling.length ? telling : typed;
  const known = new Map();
  const matches = (text) => {
    const there = searchWords(text), begins = (w) => there.some((x, i) => x.startsWith(w) || x + there[i + 1] === w);
    return words.every(begins) || begins(words.join(""));
  };
  return (text) => {
    if (!known.has(text)) known.set(text, !words.length || matches(text));
    return known.get(text);
  };
}
