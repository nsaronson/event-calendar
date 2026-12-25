"use strict";
// Adding to the site: sources, weekly events, one-time events and posts.

// -------------------------------------------------------------- sources

const sourcesState = { checked: null, categories: [], hand: null, once: [], inbox: [] };

async function send(path, method, body) {
  const response = await fetch(path, {
    method, body: body === undefined ? undefined : JSON.stringify(body),
    headers: { "Content-Type": "application/json", ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Something went wrong (${response.status}).`);
  return data;
}

const say = (text) => { $("sourcesMessage").textContent = text; };

async function loadSources() {
  const data = await send("/api/sources", "GET");
  sourcesState.categories = data.categories;
  sourcesState.hand = data.hand;
  sourcesState.once = data.once;
  sourcesState.inbox = data.inbox || [];
  showInbox();
  showHand();
  for (const select of document.querySelectorAll(".category-select")) {
    const keep = select.value;
    select.replaceChildren(...[...new Set(data.categories.map((c) => c.group))].map((name) => {
      const group = el("optgroup");
      group.label = name;
      group.append(...data.categories.filter((c) => c.group === name).map((c) => { const o = el("option", "", c.name); o.value = c.key; return o; }));
      return group;
    }));
    select.value = keep || (data.categories.some((c) => c.key === "other") ? "other" : data.categories[0]?.key);
  }
  dash.added = data.sources;
  if (dash.sources.length) showHealth();
  $("reminderCount").textContent = data.reminders.length || "";
  // Ones waiting on you come first.
  const needsYou = (r) => /needs you/i.test(r.note || "");
  $("reminderList").replaceChildren(...[...data.reminders].sort((a, b) => needsYou(b) - needsYou(a)).map((r) => {
    const li = el("li"), text = el("div", "dash-main");
    const title = el("strong", "", r.name || (r.url ? "" : r.note));
    if (needsYou(r)) title.append(el("span", "dash-tag", "Needs you"));
    if (title.childNodes.length) text.append(title);
    if (r.note && r.name) text.append(el("span", "muted", r.note));
    else if (r.note && r.url) text.append(el("span", "muted", r.note));
    if (/^https?:/.test(r.url)) {
      const a = el("a", "", r.url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""));
      a.href = r.url; a.target = "_blank"; a.rel = "noopener";
      text.append(a);
    }
    li.append(text, removeButton(r.id));
    return li;
  }));
  $("reminderNone").hidden = data.reminders.length > 0;
}

function removeButton(id, question) {
  const b = el("button", "dash-remove", "Remove");
  b.type = "button";
  b.onclick = async () => {
    if (question && !confirm(question)) return;
    try { await send(`/api/sources/${id}`, "DELETE"); await loadSources(); if (id.startsWith("source:")) await Promise.all([load(), loadAdmin()]); }
    catch (error) { say(error.message); }
  };
  return b;
}

async function checkPage(event) {
  event.preventDefault();
  const url = $("checkUrl").value.trim();
  $("checkButton").disabled = true;
  $("checkResult").hidden = true;
  say("Checking…");
  try {
    const found = await send("/api/sources/check", "POST", { url });
    sourcesState.checked = found;
    $("checkResult").hidden = false;
    $("checkSummary").textContent = found.ok
      ? `Found ${found.count} upcoming event${found.count === 1 ? "" : "s"}${found.via ? ` ${found.via}` : ""}. For example:`
      : `Can't add this automatically: ${found.reason}.`;
    $("checkSample").replaceChildren(...(found.sample || []).map((x) =>
      el("li", "", `${x.title} · ${new Date(x.start).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: TZ })}`)));
    $("checkWarning").textContent = found.warning || "";
    $("checkWarning").hidden = !found.warning;
    $("checkAddFields").hidden = !found.ok;
    $("checkNoteLabel").hidden = found.ok;
    $("saveReminder").textContent = found.ok ? "Save as a reminder instead" : "Save as a reminder";
    $("addSource").hidden = !found.ok;
    $("addName").value = found.name || "";
    $("addVenue").value = found.name || "";
    $("checkNote").value = found.ok ? "" : found.reason;
    say("");
  } catch (error) { say(error.message); }
  $("checkButton").disabled = false;
}

async function addChecked() {
  const found = sourcesState.checked;
  say("Adding and collecting its events…");
  try {
    const data = await send("/api/sources", "POST", {
      url: found.url, name: $("addName").value, venue: $("addVenue").value, category: $("addCategory").value,
    });
    say(data.error ? `Added, but the first collection failed (${data.error}); it'll retry tomorrow morning.`
      : data.later ? "Added. The site is slow to read, so its events will appear after tomorrow morning's update."
      : `Added. ${data.collected} event${data.collected === 1 ? " is" : "s are"} now in your list.`);
    $("checkResult").hidden = true; $("checkUrl").value = "";
    await Promise.all([loadSources(), load()]); await loadAdmin();
  } catch (error) { say(error.message); }
}

async function saveReminder(body) {
  try {
    await send("/api/reminders", "POST", body);
    say("Saved as a reminder.");
    await loadSources();
    return true;
  } catch (error) { say(error.message); return false; }
}

// Weekly events typed in by hand, here or in config.toml (owner only).
const DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const capital = (word) => word[0].toUpperCase() + word.slice(1);
const clockText = (clock) => new Date(`2000-01-01T${clock}`).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
const hand = { key: "", skips: [], before: "" };

function handWhen(h) {
  const nth = ["", "First ", "Second ", "Third ", "Fourth "][h.week_of_month || 0];
  return DAY_NAMES.filter((d) => d in h.days).map((d) =>
    `${nth}${nth ? capital(d) : `${capital(d)}s`}${h.days[d] ? ` ${clockText(h.days[d])}` : ""}`).join(", ");
}

function handRow(h) {
  const untimed = Object.values(h.days).some((clock) => !clock);
  return { name: h.title, category: h.category, undoWord: h.off ? "Put back" : "Edit",
    undo: h.off ? () => putBack(h) : () => openHand(h),
    open: h.off ? null : () => openHand(h),
    facts: [handWhen(h), h.venue.split(",")[0], untimed && !h.off ? "No time set, so it isn't shown" : "",
      h.until && h.until < today() ? `Ended ${shortDate(h.until)}` : "", h.edited && h.built_in ? "Edited" : ""].filter(Boolean).join(" · ") };
}

function handLists() {
  const add = el("button", "small-button", "+ Add an event");
  add.type = "button";
  add.onclick = openPost;
  const line = el("p", "hand-add");
  line.append(add);
  const all = sourcesState.hand;
  if (!all) return [line, el("p", "block-empty", "Loading…")];
  const off = all.filter((h) => h.off);
  return [
    el("p", "dash-lead", "Events entered by hand. They don't update themselves, so correct them here when something changes."),
    line,
    choiceList("One-time events", "None coming up. Paste a post or fill one in with Add an event.", sourcesState.once.filter((o) => o.date >= today()).map((o) => ({
      name: o.title, category: o.category, undoWord: "Edit", undo: () => openOnce(o), open: () => openOnce(o),
      facts: [`${shortDay(o.date)}, ${clockText(o.time)}`, o.venue.split(",")[0]].join(" · ") })), "hand|once"),
    choiceList("Weekly events", "None yet.", all.filter((h) => !h.off).map(handRow), "hand|events"),
    ...(off.length ? [choiceList("Removed", "", off.map(handRow), "hand|removed")] : []),
  ];
}

function dayRow(day, clock) {
  const row = el("div", "hand-day"), pick = el("select"), time = el("input"), drop = el("button", "", "×");
  pick.append(...DAY_NAMES.map((d) => { const o = el("option", "", capital(d)); o.value = d; return o; }));
  pick.value = day; pick.setAttribute("aria-label", "Day");
  time.type = "time"; time.value = clock; time.setAttribute("aria-label", "Start time");
  drop.type = "button"; drop.setAttribute("aria-label", "Remove this day");
  drop.onclick = () => { row.remove(); showDayButtons(); };
  row.append(pick, time, drop);
  return row;
}
function showDayButtons() {
  const rows = [...$("hdDays").children];
  for (const row of rows) row.querySelector("button").hidden = rows.length < 2;
  $("hdAddDay").hidden = rows.length > 6;
}
function showSkips() {
  $("hdSkips").replaceChildren(...hand.skips.map((day) => {
    const b = el("button", "", `${shortDay(day)} ×`);
    b.type = "button";
    b.setAttribute("aria-label", `${shortDay(day)}: it is happening after all`);
    b.onclick = () => { hand.skips = hand.skips.filter((d) => d !== day); showSkips(); };
    return b;
  }));
}

function handValues() {
  return { type: "weekly", name: $("hdName").value.trim(), venue: $("hdVenue").value.trim(), url: $("hdUrl").value.trim(),
    category: $("hdCategory").value, details: $("hdDetails").value.trim(),
    week_of_month: $("hdWeeks").value, from: $("hdFrom").value, until: $("hdUntil").value, skip_dates: hand.skips,
    days: Object.fromEntries([...$("hdDays").children].map((row) => [row.querySelector("select").value, row.querySelector("input").value])) };
}
const handChanged = () => JSON.stringify(handValues()) !== hand.before;

// The form for one of them, or to add another, perhaps already filled in.
function openHand(existing, draft) {
  const h = existing || draft;
  if (!draft) post.drafts = [];
  hand.key = existing ? existing.key : "";
  hand.skips = [...((h && h.skip_dates) || [])];
  $("handTitle").textContent = existing ? "Edit weekly event" : "Add a weekly event";
  $("hdName").value = h ? h.title : "";
  $("hdDays").replaceChildren(...(h ? DAY_NAMES.filter((d) => d in h.days).map((d) => dayRow(d, h.days[d])) : [dayRow("monday", "")]));
  $("hdWeeks").value = (h && h.week_of_month) || "";
  $("hdVenue").value = h ? h.venue : "";
  $("hdUrl").value = h ? h.url : "";
  $("hdCategory").value = h ? h.category : "other";
  $("hdDetails").value = (h && h.details) || "";
  $("hdFrom").value = (h && h.from) || "";
  $("hdUntil").value = (h && h.until) || "";
  $("hdSkip").value = "";
  $("handSave").textContent = existing ? "Save" : "Add";
  $("handReset").hidden = !(h && h.edited && h.built_in);
  $("handRemove").hidden = !existing;
  $("handMessage").textContent = "";
  showDayButtons(); showSkips();
  hand.before = draft ? "" : JSON.stringify(handValues());
  $("handDialog").showModal();
}

// ------------------------------------------------ one-time events and posts

const post = { drafts: [], at: 0, id: "", handle: "", before: "", added: 0 };

function openPost() {
  $("postForm").reset();
  $("postMessage").textContent = "";
  $("postDialog").showModal();
  $("postText").focus();
}

// The iPhone shortcut opens the site as /#post=<the words in a screenshot>. What
// follows # never leaves the browser; it's kept in this tab until you're signed in.
function takeShared() {
  if (!location.hash.startsWith("#post=")) return false;
  let text = location.hash.slice(6);
  try { text = decodeURIComponent(text); } catch { /* it wasn't encoded */ }
  sessionStorage.setItem("shared", text.trim().slice(0, 6000) || " ");
  history.replaceState(null, "", location.pathname + location.search);
  return true;
}
function openShared() {
  const text = sessionStorage.getItem("shared");
  if (text === null) return;
  if (!signedIn()) {
    $("signinMessage").textContent = "Sign in to add the event from your screenshot.";
    $("signinMessage").hidden = false;
    if ($("signinButton").getAttribute("aria-expanded") !== "true") $("signinButton").click();
    return;
  }
  sessionStorage.removeItem("shared");
  if (!document.body.classList.contains("admin")) return;
  openPost();
  $("postText").value = text.trim();
  if (text.trim()) $("postForm").requestSubmit();
  else $("postMessage").textContent = "No words were found in that picture. Type or paste them here.";
}

async function readPost(event) {
  event.preventDefault();
  const text = $("postText").value.trim();
  if (!text) { $("postMessage").textContent = "Paste the post's text first."; return; }
  $("postRead").disabled = true;
  $("postMessage").textContent = "Reading…";
  try {
    const [{ drafts }] = await Promise.all([send("/api/posts", "POST", { text }), loadSources()]);
    const link = $("postUrl").value.trim();
    startDrafts(drafts.map((d) => ({ ...d, url: link || d.url })));
  } catch (error) { $("postMessage").textContent = error.message; }
  $("postRead").disabled = false;
}

// Go through what was found, one form at a time.
function startDrafts(drafts) {
  Object.assign(post, { drafts, at: 0, added: 0 });
  $("postDialog").close();
  showDraft();
}
function showDraft() {
  const d = post.drafts[post.at];
  if (!d) {
    if (post.added) finishAdding(`Added ${countText(post.added, "event")}`);
    return;
  }
  // A night that repeats goes to the weekly form, filled in the same way.
  if (d.weekly) {
    openHand(null, { title: d.title, days: { [d.weekly]: d.time }, venue: d.venue, url: d.url, category: d.category, details: d.details });
    $("handTitle").textContent = post.drafts.length > 1 ? `Weekly event (${post.at + 1} of ${post.drafts.length})` : "Add a weekly event";
    $("handMessage").textContent = ["The post says this happens every week.", ...d.check].join(" ");
    return;
  }
  openOnce(null, d);
}
const nextDraft = () => { post.at += 1; showDraft(); };

async function finishAdding(words) {
  const inDash = $("adminDialog").open;
  await Promise.all([loadSources(), load()]);
  if (inDash) await loadAdmin();
  (inDash ? say : tell)(words);
}

function onceValues() {
  return { title: $("onName").value.trim(), date: $("onDate").value, time: $("onTime").value, end: $("onEnd").value, venue: $("onVenue").value.trim(),
    category: $("onCategory").value, url: $("onUrl").value.trim(), details: $("onDetails").value.trim() };
}
const onceChanged = () => JSON.stringify(onceValues()) !== post.before;

// The form: an event already added (to edit), or a draft to check.
function openOnce(item, draft) {
  const x = item || draft || {}, many = !item && post.drafts.length > 1;
  Object.assign(post, { id: item ? item.id : "", handle: x.handle || "" });
  if (!draft) post.drafts = [];
  $("onceTitle").textContent = item ? "Edit event" : draft ? "Check the details" : "Add a one-time event";
  $("onceStep").textContent = many ? `${post.at + 1} of ${post.drafts.length}` : "";
  for (const [id, key] of [["onName", "title"], ["onDate", "date"], ["onTime", "time"], ["onEnd", "end"], ["onVenue", "venue"], ["onUrl", "url"], ["onDetails", "details"]]) $(id).value = x[key] || "";
  $("onCategory").value = x.category || "other";
  $("onDate").min = today();
  $("onceCheck").replaceChildren(...(x.check || []).map((line) => el("li", "", line)));
  $("onceCheck").hidden = !(x.check || []).length;
  const names = new Map();
  for (const e of state.events) if ((names.get(venueName(e)) || "").length < e.venue.length) names.set(venueName(e), e.venue);
  $("venueNames").replaceChildren(...[...names.values()].sort().map((v) => { const o = el("option"); o.value = v; return o; }));
  $("onceSave").textContent = item ? "Save" : many && post.at < post.drafts.length - 1 ? "Add and next" : "Add";
  $("onceSkip").hidden = !many;
  $("onceRemove").hidden = !item;
  $("onceMessage").textContent = "";
  showSame();
  post.before = draft ? "" : JSON.stringify(onceValues()); // a draft isn't saved yet, so always worth keeping
  if (!$("onceDialog").open) $("onceDialog").showModal();
  $("onceForm").parentElement.scrollTop = 0;
}

// What's already listed there that day, in case this is the same thing.
function showSame() {
  const { venue, date } = onceValues(), name = nameKey(venue.split(",")[0]);
  const mine = sourcesState.once.find((o) => o.id === post.id)?.event;
  const there = name && date ? state.events.filter((e) => e.id !== mine && e.status !== "gone" && firstDay(e) === date && nameKey(venueName(e)) === name) : [];
  $("onceSame").hidden = !there.length;
  $("onceSame").textContent = there.length ? `Already listed there that day: ${there.slice(0, 4).map((e) => `${e.title}${e.all_day ? "" : ` (${timeText(e)})`}`).join(", ")}.` : "";
}

async function saveOnce(path, method, body, words) {
  const buttons = $("onceForm").querySelectorAll(".buttons button");
  for (const b of buttons) b.disabled = true;
  $("onceMessage").textContent = "Saving…";
  try {
    const data = await send(path, method, body);
    if (data.error) throw new Error(`Saved, but it isn't showing yet (${data.error}).`);
    if (post.drafts.length) {
      post.added += 1;
      if (post.at >= post.drafts.length - 1 || post.drafts[post.at + 1].weekly) $("onceDialog").close();
      nextDraft();
    } else { $("onceDialog").close(); await finishAdding(words); }
  } catch (error) { $("onceMessage").textContent = error.message; }
  for (const b of buttons) b.disabled = false;
}

async function editByEvent(id) {
  try {
    await loadSources();
    const item = sourcesState.once.find((o) => o.event === id);
    if (item) { $("detail").close(); openOnce(item); }
  } catch (error) { setStatus(error.message); }
}

async function editByKey(key) {
  try {
    await loadSources();
    const h = sourcesState.hand.find((x) => x.key === key);
    if (h) { $("detail").close(); openHand(h); }
  } catch (error) { setStatus(error.message); }
}

// Save, remove or reset; then show the lists as they are now.
async function changeHand(path, method, body, done) {
  const buttons = $("handForm").querySelectorAll(".buttons button");
  for (const b of buttons) b.disabled = true;
  $("handMessage").textContent = "Saving…";
  try {
    const data = await send(path, method, body);
    $("handDialog").close();
    if (post.drafts.length > 1) { post.added += 1; nextDraft(); for (const b of buttons) b.disabled = false; return; }
    const inDash = $("adminDialog").open, words = inDash ? say : tell;
    await Promise.all([loadSources(), load()]);
    if (inDash) { await loadAdmin(); }
    words(data.error ? `Saved, but its dates couldn't be updated (${data.error}). The next daily update will try again.` : done(data));
  } catch (error) {
    if ($("handDialog").open) $("handMessage").textContent = error.message; else ($("adminDialog").open ? say : tell)(error.message);
  }
  for (const b of buttons) b.disabled = false;
}
const datesNow = (data) => (data.collected ? `${countText(data.collected, "date")} coming up` : "no dates coming up");
const putBack = (h) => changeHand(`/api/hand/${h.key}`, "PUT", { ...h, name: h.title }, (data) => `${h.title} is back: ${datesNow(data)}`);

function saveHand(event) {
  event.preventDefault();
  const values = handValues(), rows = $("hdDays").children.length;
  if (Object.keys(values.days).length < rows) { $("handMessage").textContent = "The same day is listed twice."; return; }
  if (Object.values(values.days).some((clock) => !clock)
    && !confirm("Without a start time it won't be shown on the site. Save it anyway?")) return;
  if (hand.key) changeHand(`/api/hand/${hand.key}`, "PUT", values, (data) => `Saved: ${datesNow(data)}`);
  else changeHand("/api/sources", "POST", values, (data) => `Added: ${datesNow(data)}`);
}
