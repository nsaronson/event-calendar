"use strict";
// Lists of picks: reading, making and sharing them.

// ------------------------------------------------------- lists of picks
//
// Anyone with a Google account can put together a list of events of any kind, with a note on each, and sends
// out its link (listLink, which leads to #list/<id>), which anyone can open once it's published. A pick
// is a show, so its times always come from the events now on the site.

const listsPage = { id: "", adding: "", asked: "", preview: false, shared: null, drawn: "", expanded: new Set() };
const PICK_TIMES = 6; // times shown before "more"
const myList = (id) => state.lists.find((l) => l.id === id);
const listLink = (id) => `${location.origin}/api/public/list/${id}`; // previews in messages, then opens #list/<id>
const redrawLists = () => { listsPage.drawn = ""; render(); };

function button(className, text, act) {
  const b = el("button", className, text);
  b.type = "button";
  b.onclick = act;
  return b;
}

async function openList(id) {
  address.scroll[wantedPlace().route] = window.scrollY;
  Object.assign(listsPage, { id, adding: "", preview: false, drawn: "", expanded: new Set() });
  if ($("detail").open) $("detail").close();
  await setTab("lists");
  window.scrollTo(0, 0);
}

// Saves go one after another. Words are saved shortly after you stop typing, and
// before anything else you do; they never redraw the page under you.
const wording = new Map(); // what's typed but not yet sent, by field
let listSaves = Promise.resolve(), listSavesLeft = 0;
function saveWords(field, value, act) {
  clearTimeout(wording.get(field)?.timer);
  const send = async () => {
    clearTimeout(wording.get(field)?.timer);
    wording.delete(field);
    // Couldn't save: keep the words, to try again with the next change.
    if (await act() === null && !wording.has(field)) wording.set(field, { send, value });
  };
  wording.set(field, { send, value, timer: setTimeout(send, 900) });
  listNews("Saving…");
}
const flushWords = () => { for (const { send } of [...wording.values()]) send(); };
function listNews(text) { const box = document.querySelector(".list-saved"); if (box) box.textContent = text; }

function changeLists(path, method, body, { quiet = false, problem: explain } = {}) {
  listSavesLeft++;
  listNews("Saving…");
  const saved = listSaves.then(async () => {
    let answer = null, problem = "";
    try { answer = await send(path, method, body); } catch (error) { problem = error.message; }
    listSavesLeft--;
    if (answer) state.lists = answer.lists;
    if (!quiet) redrawLists();
    listNews(problem ? `Not saved: ${problem}` : listSavesLeft || wording.size ? "Saving…" : "Saved");
    if (problem && explain) explain(problem);
    else if (problem && !document.querySelector(".list-saved")) tell(`Not saved: ${problem}`);
    return answer;
  });
  listSaves = saved;
  return saved;
}
function changeList(id, change, options) {
  if (!options?.quiet) flushWords();
  return changeLists(`/api/lists/${id}`, "PUT", change, options);
}
async function newList(event) {
  flushWords();
  const made = await changeLists("/api/lists", "POST", { title: "My picks", ...(event ? { add: event.id } : {}) }, { quiet: true });
  if (made) openList(made.id);
}
// A visitor tapped "Add to list" and then signed in: carry on from there.
function finishAsked() {
  const event = eventById(listsPage.asked);
  listsPage.asked = "";
  if (!event) return;
  if (state.lists.length) openDetail([event.id], 0); else newList(event);
}
window.addEventListener("beforeunload", (event) => { if (wording.size || listSavesLeft) { flushWords(); event.preventDefault(); } });

// Only this date goes on, or comes off; the list's own page has the show's other dates.
const pickOf = (list, e) => list.picks.find((p) => nameKey(p.key) === nameKey(seriesKey(e)));
const dateOn = (list, e) => { const p = pickOf(list, e); return Boolean(p && (!p.only.length || p.only.includes(e.id))); };
// One date of a weekly night is soon over, so offer the rest, later ones included.
const canAddEvery = (list, e) => Boolean(list && state.series.get(seriesKey(e))?.weekly && dateOn(list, e) && pickOf(list, e).only.length);
const addEvery = (id, e) => changeList(id, { pick: { key: pickOf(myList(id), e).key, only: [] } });
async function putOnList(list, e) {
  if (!dateOn(list, e)) return changeList(list.id, { add: e.id });
  const pick = pickOf(list, e), only = pick.only.filter((id) => id !== e.id);
  if (only.length) return changeList(list.id, { pick: { key: pick.key, only } });
  flushWords();
  await listSaves; // a note typed just now counts
  if (pickOf(myList(list.id) || list, e)?.note && !confirm(`Remove ${e.title} from ${list.title}, with your note?`)) return null;
  return changeList(list.id, { remove: pick.key });
}

// "Add events" on a list opens Do Smth with an Add button on every row, until Done.
const addingTo = () => (signedIn() && listsPage.adding && myList(listsPage.adding)) || null;
async function addEvents(list) {
  flushWords();
  listsPage.adding = list.id;
  await setTab("all");
  window.scrollTo(0, 0);
}
// An event that isn't on the site, typed in for one list.
const own = { list: "", key: "", before: "" };
const ownValues = () => ({ title: $("owName").value, venue: $("owVenue").value, date: $("owDate").value, time: $("owTime").value, url: $("owUrl").value.trim() });
const ownChanged = () => JSON.stringify(ownValues()) !== own.before;
function openOwn(id, pick) {
  const timed = pick && pick.first.length > 10, at = timed ? startMinutes({ start: pick.first }) : 0;
  $("owName").value = pick?.title || ""; $("owVenue").value = pick?.venue || ""; $("owUrl").value = pick?.url || "";
  $("owDate").value = !pick ? "" : timed ? localDay(new Date(pick.first)) : pick.first;
  $("owTime").value = timed ? `${String(Math.floor(at / 60)).padStart(2, "0")}:${String(at % 60).padStart(2, "0")}` : "";
  Object.assign(own, { list: id, key: pick?.key || "", before: JSON.stringify(ownValues()) });
  $("ownTitle").textContent = pick ? "Edit your event" : "Add your own event";
  $("ownSave").textContent = pick ? "Save" : "Add to list";
  $("ownMessage").textContent = "";
  $("ownDialog").showModal();
}
$("ownForm").onsubmit = async (event) => {
  event.preventDefault();
  const typed = ownValues();
  if (typed.url && !/^[a-z]+:/i.test(typed.url)) typed.url = `https://${typed.url}`;
  $("ownSave").disabled = true;
  $("ownMessage").textContent = "";
  const saved = await changeList(own.list, { own: { ...typed, ...(own.key ? { key: own.key } : {}) } }, { problem: (text) => { $("ownMessage").textContent = `Not saved: ${text}`; } });
  $("ownSave").disabled = false;
  if (saved) $("ownDialog").close();
};
$("ownCancel").onclick = () => $("ownDialog").close();
$("addingOwn").onclick = () => openOwn(listsPage.adding);
$("addingDone").onclick = () => openList(listsPage.adding);
function addRow(list, group) {
  const on = group.filter((x) => dateOn(list, x)), many = group.length > 1, title = group[0].title;
  // Several times in one row: choose which in its details.
  const b = button("venue-action add-row" + (on.length ? " on" : ""), on.length ? "✓" : "+", (event) => {
    event.stopPropagation();
    if (many) openRow(group); else putOnList(list, group[0]);
  });
  b.append(el("span", "", on.length ? " Added" : " Add"));
  b.setAttribute("aria-label", many ? `Choose times of ${title} to add` : on.length ? `Remove ${title} from ${list.title}` : `Add ${title} to ${list.title}`);
  return b;
}
// Lists are half of Saved, except someone else's, which belongs to no tab.
function showSaved() {
  const lists = state.tab === "lists", here = signedIn() && (state.tab === "mine" || (lists && !listsPage.id));
  const at = lists && signedIn() && (!listsPage.id || myList(listsPage.id)) ? "mine" : state.tab;
  for (const b of $("views").children) b.classList.toggle("on", b.dataset.view === at);
  $("savedSections").hidden = !here;
  for (const b of $("savedSections").children) {
    b.classList.toggle("on", b.dataset.v === state.tab);
    b.setAttribute("aria-pressed", String(b.dataset.v === state.tab));
  }
  $("listCount").textContent = state.lists.length || "";
  const adding = addingTo();
  $("addingBar").hidden = !adding || lists || state.tab === "suggest";
  if (adding) $("addingWords").textContent = `Adding to ${adding.title} · ${countText(adding.picks.length, "pick")}`;
}
function listMenu(e) {
  const on = state.lists.some((l) => dateOn(l, e)), series = state.series.has(seriesKey(e));
  const { menu, choice } = dropdown(on ? "On a list" : "Add to list", on);
  for (const list of state.lists) {
    const there = dateOn(list, e), every = there && !pickOf(list, e).only.length;
    const what = !series ? "" : every ? " every date" : " this date";
    choice(there ? `Remove${what} from ${list.title}` : `Add${what} to ${list.title}`, async () => {
      if (!await putOnList(list, e)) return;
      if (there) tell(`Removed from ${list.title}`);
      else {
        const weekly = canAddEvery(myList(list.id), e);
        toast("", () => putOnList(myList(list.id), e), `Added ${showingText(e)} to ${list.title}`,
          weekly ? async () => { if (await addEvery(list.id, e)) tell(`Every date is on ${list.title}`); } : () => openList(list.id), weekly ? "Add every date" : "See list");
      }
    });
  }
  choice("New list…", () => newList(e));
  return menu;
}

// ---- What's on

// A pick's coming times. If its title was changed since, the event it was picked from leads to it.
function showingsOf(pick, all = false) {
  if (pick.own) { // typed in for this list: one time, or none given, which never runs out
    const x = { id: "", title: pick.title, venue: pick.venue, url: pick.url, start: pick.first, all_day: pick.first.length <= 10 };
    const on = !x.start || (x.all_day ? x.start >= today() : new Date(x.start).getTime() >= Date.now() - 30 * 60e3);
    return on ? [x] : [];
  }
  const now = eventById(pick.event), keys = [nameKey(pick.key), now && nameKey(seriesKey(now))];
  return state.events.filter((x) => keys.includes(nameKey(seriesKey(x))) && x.status !== "gone"
    && (all || !pick.only.length || pick.only.includes(x.id))
    && (x.all_day ? lastDay(x) >= today() : new Date(x.start).getTime() >= Date.now() - 30 * 60e3))
    .sort((a, b) => a.start.localeCompare(b.start));
}
const showingText = (x) => (!x.start ? "" : x.all_day && lastDay(x) !== firstDay(x) ? `${shortDate(firstDay(x))} – ${shortDate(lastDay(x))}` : `${shortDay(firstDay(x))}, ${timeText(x)}`);
// "Every Thursday" for a regular night on a list with all its dates.
const regularly = (pick, times) => { const s = !pick.only.length && times.length > 1 && state.series.get(seriesKey(times[0])); return s && s.weekly ? s.label : ""; };
// Nothing left to go to, though its date is still ahead: cancelled, or taken off the venue's listing.
const delisted = (pick) => !pick.own && !showingsOf(pick).length && (pick.last.length > 10 ? new Date(pick.last).getTime() >= Date.now() - 30 * 60e3 : pick.last >= today());
function pastDates(pick) {
  const [from, to] = [pick.first, pick.last].map((at) => (at.length > 10 ? localDay(new Date(at)) : at));
  const year = to.slice(0, 4) === today().slice(0, 4) ? "" : `, ${to.slice(0, 4)}`;
  return (from === to ? shortDate(to) : `${shortDate(from)} – ${shortDate(to)}`) + year;
}

function listAsText(list) {
  const picks = list.picks.map((p) => [p, showingsOf(p)]).filter(([, times]) => times.length);
  const lines = [list.title, ...(list.intro ? ["", list.intro] : [])];
  picks.forEach(([pick, times], i) => {
    const often = regularly(pick, times), few = often ? 1 : 4, more = times.length - few;
    lines.push("", `${i + 1}. ${pick.title} (${venueName(pick)})`, ...(pick.note ? [pick.note] : []),
      ...[often ? `${often}, ${timeText(times[0])}; next ${shortDay(firstDay(times[0]))}` : times.slice(0, few).map(showingText).join("; ") + (more > 0 ? `; and ${countText(more, "more time")}` : "")].filter(Boolean), ...(pick.url ? [pick.url] : []));
  });
  if (list.public) lines.push("", `The list, with current times: ${listLink(list.id)}`);
  return lines.join("\n");
}
async function copyFrom(b, text, done) {
  try { await navigator.clipboard.writeText(text); } catch { prompt("Copy this:", text); return; }
  const before = b.textContent;
  b.textContent = done;
  setTimeout(() => { b.textContent = before; }, 2500);
}

// ---- Drawing

function renderLists() {
  $("count").textContent = "";
  $("clearFilters").hidden = $("hiddenShown").hidden = true;
  const { id, preview } = listsPage, own = myList(id);
  const drawn = [id, preview, loads, state.events.length, signedIn()].join("|");
  if (drawn === listsPage.drawn) return; // don't redraw while someone's typing
  if (!state.events.length) { $("listsView").replaceChildren(); return; } // still loading
  listsPage.drawn = drawn;
  setStatus("");
  document.title = own?.title || PAGE_TITLE;
  if (!id) { $("listsView").replaceChildren(...(signedIn() ? listIndex() : [listsWelcome()])); return; }
  if (own) { $("listsView").replaceChildren(...(preview ? [previewBar(own), readList(own)] : editList(own))); return; }
  $("listsView").replaceChildren();
  setStatus("Loading…");
  showShared(id);
}
const PAGE_TITLE = document.title;

async function showShared(id) {
  let list = null, problem = "";
  try { list = await send(`/api/public/lists/${id}`, "GET"); } catch (error) { problem = error.message; }
  if (state.tab !== "lists" || listsPage.id !== id || myList(id)) return; // gone elsewhere meanwhile
  setStatus("");
  listsPage.shared = list;
  if (list) document.title = list.title;
  $("listsView").replaceChildren(list ? readList(list) : emptyList("This list isn't here", problem));
}
function emptyList(title, text) {
  const box = el("div", "list-none");
  box.append(el("h2", "", title), el("p", "", text), button("small-button", "See what's on", () => setTab("all")));
  return box;
}

function listsWelcome() {
  const box = el("div", "list-none"), event = eventById(listsPage.asked), said = el("p", "list-saved", "");
  said.setAttribute("role", "alert");
  box.append(el("h2", "", "Make your own list"),
    el("p", "", "Films worth the trip, the best trivia nights, a weekend for visiting parents: pick some events, say why they're worth going to, and send your friends the link. They don't need an account to read it."),
    el("p", "", event ? `Sign in with Google to start one with ${event.title}.` : "Sign in with Google to start one."), googleButton(el("div", "list-signin")), said);
  return box;
}
function listIndex() {
  const head = el("div", "list-top");
  head.append(el("h2", "", "My lists"), button("small-button primary", "New list", () => newList()));
  const lead = el("p", "list-lead", "Pick some events, say why they're worth going to, and send out the link. Only you can see a list until you publish it.");
  const rows = state.lists.map((list) => {
    const row = button("list-row", undefined, () => openList(list.id));
    row.append(el("strong", "", list.title), el("span", "", `${countText(list.picks.length, "pick")} · ${listState(list)}`));
    return row;
  });
  return [head, lead, ...rows];
}

// A list as everyone else sees it.
const listState = (list) => (list.public ? "Published" : list.blocked ? "Taken down" : "Draft");
function readList(list) {
  const page = el("article", "list-page"), coming = [], off = [], over = [];
  for (const pick of list.picks) (showingsOf(pick).length ? coming : delisted(pick) ? off : over).push(pick);
  const updated = `Updated ${shortDate(localDay(new Date(list.updated)))}`;
  page.append(el("h2", "list-title", list.title), el("p", "list-by", list.by ? `By ${list.by} · ${updated}` : updated));
  if (list.intro) page.append(el("p", "list-intro", list.intro));
  for (const pick of coming) page.append(readPick(pick, list));
  for (const [title, picks] of [["No longer listed", off], ["Been and gone", over]]) {
    if (picks.length) page.append(el("h3", "list-over", title), ...picks.map((pick) => readPick(pick, list)));
  }
  const foot = el("div", "list-foot");
  foot.append(el("span", "", list.picks.some((p) => p.own) ? `Times are kept up to date from each venue, except for events ${list.by || "the list's maker"} added by hand.` : "Times are kept up to date from each venue."), button("small-button", "See everything that's on", async () => { await setTab("all"); window.scrollTo(0, 0); }));
  const own = myList(list.id), about = el("p", "list-about", own ? "" : "Lists are put together by people who use the site. ");
  if (!own) about.append(button("inline-link", "Make your own", () => openList("")), " · ", button("inline-link", "Report this list", () => reportList(list)));
  page.append(foot, about);
  return page;
}
async function reportList(list) {
  suggestion.kind = "fix";
  await setTab("suggest");
  $("suggestNote").value = `About the list "${list.title}" (${listLink(list.id)}):\n`;
  window.scrollTo(0, 0);
  $("suggestNote").focus();
}
// In the Dashboard: every published list, and a way to take one down.
function showPublished() {
  const rows = dash.published.map((list) => {
    const li = el("li"), words = el("div", "dash-main"), link = el("a", "", list.title);
    link.href = `/#list/${list.id}`; link.target = "_blank"; link.rel = "noopener";
    words.append(list.blocked ? el("strong", "", list.title) : link, el("span", "muted", [list.by && `By ${list.by}`, list.owner, shortDate(localDay(new Date(list.at))), list.blocked ? "taken down" : ""].filter(Boolean).join(" · ")));
    const act = button(list.blocked ? "dash-edit" : "dash-remove", list.blocked ? "Allow again" : "Take down", async () => {
      if (!list.blocked && !confirm(`Take down ${list.title}? Its maker keeps it as a draft but can't publish it again unless you allow it.`)) return;
      act.disabled = true;
      try { dash.published = (await send(`/api/admin/lists/${list.id}`, "PUT", { blocked: !list.blocked })).published; showPublished(); }
      catch (error) { act.disabled = false; say(error.message); }
    });
    act.setAttribute("aria-label", `${act.textContent}: ${list.title}`);
    li.append(words, act);
    return li;
  });
  const all = el("ul", "dash-list");
  all.append(...rows);
  $("publishedLists").replaceChildren(el("p", "dash-lead", "Lists people have published. Drafts aren't shown."), rows.length ? all : el("p", "dash-empty", "None yet."));
  $("publishedCount").textContent = rows.length || "";
}
function readPick(pick, list) {
  const times = showingsOf(pick), card = el("section", "pick-card" + (times.length ? "" : " is-over"));
  card.style.setProperty("--cat", colorOf(pick.category));
  card.append(el("h3", "", pick.title), el("p", "pick-venue", times.length ? [venueName(pick), regularly(pick, times)].filter(Boolean).join(" · ") : `${venueName(pick)} · ${pastDates(pick)}`));
  if (pick.note) card.append(el("p", "pick-note", pick.note));
  if (!times.length) return card;
  if (pick.own) { // it has no page here, so its link is the way to it
    const row = el("div", "pick-times"), link = el("a", "small-button", "Event page ↗");
    if (times[0].start) row.append(el("span", "pick-time is-own", showingText(times[0])));
    link.href = pick.url; link.target = "_blank"; link.rel = "noopener nofollow";
    if (pick.url) row.append(link);
    if (row.firstChild) card.append(row);
    return card;
  }
  const few = regularly(pick, times) ? 3 : PICK_TIMES, open = listsPage.expanded.has(pick.key), row = el("div", "pick-times");
  for (const x of open ? times : times.slice(0, few)) {
    const b = button("pick-time", showingText(x), () => openDetail([x.id], 0));
    b.setAttribute("aria-label", `${pick.title}, ${showingText(x)}: details`);
    row.append(b);
  }
  if (!open && times.length > few) row.append(button("clear-link", `${times.length - few} more`, () => {
    listsPage.expanded.add(pick.key);
    const fresh = readPick(pick, list);
    card.replaceWith(fresh);
    fresh.querySelectorAll(".pick-time")[few].focus();
  }));
  card.append(row);
  return card;
}

function previewBar(list) {
  const bar = el("div", "list-bar");
  bar.append(button("small-button", "‹ Back to editing", () => { listsPage.preview = false; redrawLists(); window.scrollTo(0, 0); }),
    el("span", "list-state", list.public ? "Published" : `${listState(list)}: only you can see this`));
  return bar;
}

// ---- Editing

function wordsField(label, value, { long = false, limit, hint = "", field, save }) {
  const wrap = el("label", ""), input = el(long ? "textarea" : "input");
  if (!long) input.type = "text"; else input.rows = 3;
  input.value = wording.get(field)?.value ?? value; input.maxLength = limit; input.placeholder = hint;
  input.oninput = () => saveWords(field, input.value, () => save(input.value));
  input.onchange = () => wording.get(field)?.send();
  wrap.append(el("span", "", label), input);
  return wrap;
}

function editList(list) {
  const words = (name) => (value) => {
    if (name === "title" && !value.trim()) { listNews("Give it a title to save this."); return undefined; }
    list[name] = value;
    return changeList(list.id, { [name]: value }, { quiet: true });
  };
  const bar = el("div", "list-bar");
  const saved = el("span", "list-saved", "");
  saved.setAttribute("role", "status");
  bar.append(button("small-button", "‹ My lists", () => { flushWords(); openList(""); }), el("span", "list-state", listState(list)), saved);

  const act = el("div", "list-acts");
  const preview = button("small-button", "Preview", () => { flushWords(); listSaves.then(() => { listsPage.preview = true; redrawLists(); window.scrollTo(0, 0); }); });
  const copyText = button("small-button", "Copy as text", () => { flushWords(); copyFrom(copyText, listAsText(myList(list.id) || list), "Copied"); });
  if (list.public) {
    const link = button("small-button primary", "Copy link", () => copyFrom(link, listLink(list.id), "Link copied"));
    act.append(link, preview, copyText, button("small-button", "Unpublish", () => {
      if (confirm("Unpublish this list? Its link stops working until you publish it again.")) changeList(list.id, { public: false });
    }));
  } else {
    const publish = button("small-button primary", "Publish", () => changeList(list.id, { public: true }));
    publish.disabled = !list.picks.length || list.blocked;
    act.append(publish, preview, copyText);
  }
  preview.disabled = copyText.disabled = !list.picks.length;

  const fields = el("div", "fields list-fields");
  fields.append(wordsField("Title", list.title, { limit: 100, field: `title|${list.id}`, save: words("title") }),
    wordsField("From", list.by, { limit: 60, field: `by|${list.id}`, hint: "Your name, as readers will see it", save: words("by") }),
    wordsField("Introduction", list.intro, { long: true, limit: 2000, field: `intro|${list.id}`, hint: "Optional", save: words("intro") }));

  const picks = list.picks.map((pick, i) => editPick(list, pick, i));
  const heading = el("div", "list-top list-h");
  const adds = el("div", "list-adds");
  adds.append(button("small-button", "Add your own", () => openOwn(list.id)), button("small-button primary", "+ Add events", () => addEvents(list)));
  heading.append(el("h3", "", `Picks (${list.picks.length})`), adds);
  const remove = button("clear-link list-delete", "Delete this list", async () => {
    if (!confirm(`Delete ${list.title}? This can't be undone.`)) return;
    flushWords();
    if (await changeLists(`/api/lists/${list.id}`, "DELETE", undefined, { quiet: true })) { wording.clear(); openList(""); }
  });
  return [bar, act, ...(list.blocked ? [el("p", "list-lead", "The site's owner took this list down, so it can't be published. Think that's a mistake? Use Say Smth to get in touch.")] : []), fields, heading, ...(list.picks.length ? [] : [el("p", "list-lead", "Nothing on it yet. Browse what's on, or add your own event that isn't on this site.")]), ...picks, remove];
}

function editPick(list, pick, i) {
  const card = el("section", "pick-card"), top = el("div", "pick-head"), words = el("div");
  card.style.setProperty("--cat", colorOf(pick.category));
  const times = showingsOf(pick);
  words.append(el("h3", "", pick.title), el("p", "pick-venue", `${venueName(pick)} · ${times.length ? (times.length > 1 ? `${times.length} showtimes, next ` : "") + (showingText(times[0]) || "no date given") : delisted(pick) ? "no longer listed by the venue; it may be cancelled" : "no dates left, so it's under Been and gone"}`));
  const move = (by) => {
    const order = list.picks.map((p) => p.key);
    order.splice(i + by, 0, ...order.splice(i, 1));
    changeList(list.id, { order }).then(() => document.querySelectorAll("#listsView .pick-card")[i + by]?.querySelector(by < 0 ? ".move-up" : ".move-down").focus());
  };
  const up = button("small-button move-up", "↑", () => move(-1)), down = button("small-button move-down", "↓", () => move(1));
  up.setAttribute("aria-label", `Move ${pick.title} up`); down.setAttribute("aria-label", `Move ${pick.title} down`);
  up.disabled = i === 0; down.disabled = i === list.picks.length - 1;
  const off = button("small-button", "✕", () => {
    flushWords();
    const noted = myList(list.id)?.picks.find((p) => p.key === pick.key)?.note || pick.note;
    if (!noted || confirm(`Remove ${pick.title}, with your note?`)) changeList(list.id, { remove: pick.key });
  });
  off.setAttribute("aria-label", `Remove ${pick.title}`);
  const buttons = el("div", "pick-buttons");
  if (pick.own) buttons.append(button("small-button pick-edit", "Edit", () => openOwn(list.id, pick)));
  buttons.append(up, down, off);
  top.append(words, buttons);
  const fields = el("div", "fields");
  fields.append(wordsField("Why go?", pick.note, { long: true, limit: 1000, field: `note|${list.id}|${pick.key}`, save: (note) => {
    pick.note = note;
    return changeList(list.id, { pick: { key: pick.key, note } }, { quiet: true });
  } }));
  card.append(top, fields);
  const all = showingsOf(pick, true);
  if (all.length > 1 || all.length > times.length) card.append(pickDates(list, pick, all));
  return card;
}

// The show's other dates, to add some or all of them.
function pickDates(list, pick, all) {
  const box = el("details", "pick-dates"), title = el("summary", "", pick.only.length && showingsOf(pick).length < all.length ? `Select additional showtimes (${all.length - showingsOf(pick).length} more)` : `All ${all.length} showtimes are on the list: change`);
  const rows = all.map((x) => {
    const row = el("label", "check"), tick = el("input");
    tick.type = "checkbox"; tick.value = x.id; tick.checked = !pick.only.length || pick.only.includes(x.id);
    row.append(tick, el("span", "", [showingText(x), x.details].filter(Boolean).join(" · ")));
    return row;
  });
  const ticks = rows.map((row) => row.firstChild), problem = el("p", "hint", "Select all also includes any dates added later.");
  const save = button("small-button primary", "Save showtimes", () => {
    const only = ticks.filter((t) => t.checked).map((t) => t.value);
    if (!only.length) { problem.textContent = "Select at least one."; return; }
    if (only.length < ticks.length && only.length > 60) { problem.textContent = "Select up to 60, or all of them."; return; }
    changeList(list.id, { pick: { key: pick.key, only: only.length === ticks.length ? [] : only } });
  });
  const every = button("small-button", "Select all", () => { for (const t of ticks) t.checked = true; });
  const none = button("small-button", "Clear", () => { for (const t of ticks) t.checked = false; });
  const choices = el("div", "pick-date-list"), foot = el("div", "buttons");
  choices.append(...rows);
  foot.append(save, every, none);
  box.append(title, choices, problem, foot);
  return box;
}
