"use strict";
// Suggestions for you (set aside for now; see PLACES in addresses.js).

// ---------------------------------------------------------- suggestions

const PLAIN = new Set(("the a an and at with w vs live music night show presents present tour trivia comedy " +
  "comedian special edition tickets party jazz band open mic karaoke dance the of in on for from " +
  "brewing brewery company bar pub tavern restaurant kitchen club cafe lounge hall theatre theater boston " +
  "cambridge somerville").split(" "));
// Words that say who or what it is: not filler, not the venue's own name.
const keyWords = (e) => {
  const venue = new Set(venueName(e).toLowerCase().match(/[a-z0-9']+/g) || []);
  return (e.title.toLowerCase().match(/[a-z0-9']{4,}/g) || []).filter((w) => !PLAIN.has(w) && !venue.has(w));
};

// Score upcoming events against what you've starred and gone to.
function suggest() {
  state.reasons = new Map();
  const liked = [];
  for (const [id, flag] of Object.entries(state.flags)) {
    if (!(flag.star || flag.going)) continue;
    const e = state.events.find((x) => x.id === id) || (flag.event && { id, ...flag.event });
    if (e) liked.push(e);
  }
  const likedIds = new Set(liked.map((e) => e.id));
  // Favorite series count like a star on one of their dates.
  const inSeries = (key) => (x) => nameKey(seriesKey(x)) === nameKey(key);
  for (const key of state.favSeries) {
    const e = state.events.find(inSeries(key));
    if (e && !liked.some(inSeries(key))) liked.push(e);
  }
  const bySeries = new Map(liked.map((e) => [seriesKey(e), e]));
  const byVenue = new Map();
  const byCategory = new Map();
  for (const e of liked) {
    byVenue.set(venueName(e), (byVenue.get(venueName(e)) || 0) + 1);
    byCategory.set(e.category_name, (byCategory.get(e.category_name) || 0) + 1);
  }
  // A shared word only counts if few different shows use it (a name, not "secret").
  const spread = new Map();
  for (const key of new Set(state.events.map(seriesKey))) {
    const e = state.events.find((x) => seriesKey(x) === key);
    for (const w of new Set(keyWords(e))) spread.set(w, (spread.get(w) || 0) + 1);
  }
  const rare = (w) => (spread.get(w) || 0) <= 3;
  const likedWords = liked.map((e) => [e, new Set(keyWords(e).filter(rare))]);
  // What you've hidden (events, series and films; whole venues are simply left out).
  const hiddenOnes = [];
  for (const [id, flag] of Object.entries(state.flags)) {
    const e = flag.hide && state.events.find((x) => x.id === id);
    if (e) hiddenOnes.push(e);
  }
  for (const key of state.hiddenSeries) {
    const e = state.events.find(inSeries(key));
    if (e) hiddenOnes.push(e);
  }
  for (const saved of state.hiddenFilms) {
    const e = state.events.find((x) => hiddenFilm(x) === saved);
    if (e) hiddenOnes.push(e);
  }
  // Performers at favorite venues: a name that also turns up somewhere else.
  const favVenueWords = state.events.filter((e) => state.favVenues.has(venueName(e)))
    .map((e) => [e, new Set(keyWords(e).filter(rare))]).filter(([, set]) => set.size);
  const hiddenWords = hiddenOnes.map((e) => new Set(keyWords(e).filter(rare)));
  const hiddenCategory = new Map();
  for (const e of hiddenOnes) hiddenCategory.set(e.category_name, (hiddenCategory.get(e.category_name) || 0) + 1);
  const alike = (words, set) => {
    const shared = words.filter((w) => set.has(w)).length;
    return shared >= 2 || (shared > 0 && (shared === words.length || shared === set.size));
  };
  for (const e of state.events) {
    const flag = state.flags[e.id] || {};
    // Favorites have their own tab; For you is for finding other things.
    if (likedIds.has(e.id) || flag.star || flag.going || isHidden(e) || isFavorite(e)) continue;
    let score = 0;
    const why = [];
    const same = bySeries.get(seriesKey(e));
    const words = [...new Set(keyWords(e).filter(rare))];
    if (same) { score += 5; why.push(`Another date of ${same.title}`); }
    else {
      // Alike: two uncommon words in common (a full name), or one title's key words all in the other.
      const like = words.length && likedWords.find(([, set]) => alike(words, set));
      if (like) { score += 4; why.push(`Like ${like[0].title}`); }
    }
    const visits = byVenue.get(venueName(e)) || 0;
    // One star at a big club isn't a taste for the club; two or more is.
    if (visits >= 2 && !same) { score += 3; why.push(`At ${venueName(e)}, where you've starred ${visits} shows`); }
    else if (visits === 1 && !same) score += 1;
    const regular = !same && words.length && favVenueWords.find(([, set]) => alike(words, set));
    if (regular) { score += 3; why.push(`${regular[0].title} at ${venueName(regular[0])}, a favorite venue`); }
    score += 2 * (byCategory.get(e.category_name) || 0) / (liked.length || 1);
    // Pushed down: like something you hid, or a category you hide a lot.
    if (words.length && hiddenWords.some((set) => alike(words, set))) score -= 4;
    score -= Math.min(2, (hiddenCategory.get(e.category_name) || 0) / 3);
    const away = distance(e);
    if (away !== null && away <= 1.5) score += 1;
    if (score >= 3 && why.length) state.reasons.set(e.id, why.slice(0, 2).join(" · "));
  }
}
