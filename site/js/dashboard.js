"use strict";
// The Dashboard, for the site's owner.

// ---------------------------------------------------------------- admin

const dash = { tab: "overview", sources: [], added: [], published: [] };

function showDashTab(tab) {
  dash.tab = tab;
  for (const b of $("dashTabs").children) {
    b.classList.toggle("on", b.dataset.v === tab);
    if (b.dataset.v === tab) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
  }
  for (const panel of $("dashBody").children) panel.hidden = panel.dataset.panel !== tab;
  $("dashBody").scrollTop = 0;
}

function dashCard(title, extra, ...inside) {
  const card = el("section", "dash-card"), head = el("h3", "", title);
  if (extra) head.append(typeof extra === "string" ? el("span", "", extra) : extra);
  card.append(head, ...inside);
  return card;
}

// The last update: problems first, then what's new, then the rest in brief.
function showLastRun(run) {
  const failing = dash.sources.filter((x) => x.status === "failing");
  const working = dash.sources.filter((x) => x.status === "ok" && !byHand(x)).length;
  const upcoming = state.events.filter((e) => e.status !== "gone").length;
  const problems = run ? run.problems : failing.map((x) => ({ name: x.label, what: x.problem, more: "" }));
  const at = run && new Date(run.at);
  $("runWhen").textContent = at
    ? `Updated ${at.toLocaleString("en-US", { timeZone: TZ, weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}`
    : "Updates every morning at 6";

  const tiles = el("div", "dash-tiles");
  const tile = (number, words, tone = "") => {
    const t = el("div", `dash-tile ${tone}`);
    t.append(el("strong", "", number.toLocaleString("en-US")), el("span", "", words));
    tiles.append(t);
  };
  tile(upcoming, "upcoming events");
  tile(working, "sources working");
  if (run) tile(run.new.length + run.new_more, "new shows");
  tile(problems.length, problems.length === 1 ? "needs a look" : "need a look", problems.length ? "bad" : "good");
  const content = [tiles];

  if (at && Date.now() - at > 30 * 3600e3) content.push(el("p", "dash-alert", "The daily update hasn't finished since then."));
  if (problems.length) {
    const list = el("ul", "dash-list");
    list.append(...problems.map((p) => {
      const li = el("li"), text = el("div", "dash-main");
      text.append(el("strong", "", p.name), el("span", "", p.what));
      if (p.more) text.append(el("span", "muted", p.more));
      li.append(el("i", "dot failing"), text);
      return li;
    }));
    content.push(dashCard("Needs a look", "", list));
  }
  if (run && run.new.length) {
    const list = el("ul", "dash-list");
    list.append(...run.new.map((line) => {
      // "Show, Venue, Fri, Jan 5 (+2 more dates)", as in the email.
      const [, title, venue, day, more] = line.match(/^(.*), ([^,]+), (\w{3}, \w{3} \d+)(?: \((.*)\))?$/) || [null, line, "", "", ""];
      const li = el("li"), text = el("div", "dash-main");
      text.append(el("strong", "", title), el("span", "muted", [venue, more].filter(Boolean).join(" · ")));
      li.append(text, el("span", "dash-side", day));
      return li;
    }));
    const side = el("span"), clear = el("button", "dash-clear", "Clear");
    clear.type = "button";
    clear.setAttribute("aria-label", "Clear new shows");
    clear.onclick = async () => {
      clear.disabled = true;
      try { await send("/api/admin/clear-new", "POST", { at: run.at }); say(""); await loadAdmin(); $("adminDone").focus(); }
      catch (error) { clear.disabled = false; say(error.message); }
    };
    side.append(run.new_more ? `${run.new.length} of ${run.new.length + run.new_more}` : "", clear);
    content.push(dashCard("New shows", side, list));
  }
  if (run) {
    const rest = el("div", "dash-text");
    rest.append(el("p", "", run.changes));
    if (run.quiet.length) rest.append(el("p", "", `Nothing listed right now: ${run.quiet.join(", ")}.`));
    rest.append(...run.skipped.map((text) => el("p", "", text)));
    content.push(dashCard("Also in this update", "", rest));
  }
  $("lastRun").replaceChildren(...content);
}

// Hand-added events: the Dashboard's list, and the weekly ones nobody has
// confirmed for a while, at the top of its Overview.
function showHand() {
  $("handPanel").replaceChildren(...handLists());
  const ask = (sourcesState.hand || []).filter((h) => h.ask);
  showAskCount(ask.length + sourcesState.inbox.length);
  document.getElementById("stillOn")?.remove();
  if (!ask.length) return;
  const list = el("ul", "dash-list");
  list.append(...ask.map((h) => {
    const li = el("li"), text = el("div", "dash-main");
    text.append(el("strong", "", h.title), el("span", "muted", `${handWhen(h)} · ${h.venue.split(",")[0]} · last checked ${shortDate(h.checked)}`));
    const yes = el("button", "dash-edit", "Yes"), change = el("button", "dash-remove", "Change");
    yes.type = change.type = "button";
    yes.setAttribute("aria-label", `Yes, ${h.title} is still happening`);
    change.setAttribute("aria-label", `Edit or remove ${h.title}`);
    yes.onclick = async () => {
      yes.disabled = true;
      try { await send(`/api/hand/${h.key}/still-on`, "POST", {}); await loadSources(); say(`${h.title}: still on. You'll be asked again in two months.`); $("adminDone").focus(); }
      catch (error) { yes.disabled = false; say(error.message); }
    };
    change.onclick = () => openHand(h);
    li.append(text, yes, change);
    return li;
  }));
  const card = dashCard("Still happening?", "", list);
  card.id = "stillOn";
  $("lastRun").before(card);
}
function showAskCount(n) {
  $("askCount").textContent = n || "";
  $("askCount").hidden = !n;
  $("accountButton").classList.toggle("has-news", n > 0);
}

// A card that folds away; this browser remembers which.
function dashGroup(key, title, count, list) {
  const card = dashCard("", ""), head = card.firstChild, b = el("button", "fold-head"), id = `dash|${key}`;
  b.type = "button";
  b.append(title, el("span", "", String(count)));
  head.append(b);
  const show = (open) => { b.setAttribute("aria-expanded", String(open)); list.hidden = !open; };
  show(!folded.has(id));
  b.onclick = () => {
    const open = list.hidden;
    if (open) folded.delete(id); else folded.add(id);
    try { localStorage.setItem("folded", JSON.stringify([...folded])); } catch { /* not remembered */ }
    show(open);
  };
  card.append(list);
  return card;
}

// Events added by hand have their own list; they only show here if something's wrong.
const byHand = (src) => src.name === "one-time" || state.handKeys?.has(src.name);

// Every source, the ones needing attention first.
function showHealth() {
  const groups = [["failing", "Needs a look"], ["never run", "Added since the last update"], ["ok", "Working"], ["skipped", "Not set up"]];
  const day = (at) => new Date(at).toLocaleDateString("en-US", { timeZone: TZ, month: "short", day: "numeric" });
  const kinds = { jsonld: "Event page", squarespace_events: "Squarespace page", tribe: "WordPress calendar", ical: "Calendar feed" };
  $("healthList").replaceChildren(...groups.map(([status, title]) => {
    const here = dash.sources.filter((x) => x.status === status && (status === "failing" || !byHand(x))).sort((a, b) => a.label.localeCompare(b.label));
    if (!here.length) return null;
    const list = el("ul", "dash-list");
    list.append(...here.map((src) => {
      const mine = dash.added.find((x) => x.id === `source:${src.name}`);
      const typed = (sourcesState.hand || []).find((h) => h.key === src.name);
      const li = el("li"), text = el("div", "dash-main");
      text.append(el("strong", "", typed ? typed.title : mine ? mine.name : src.label));
      const about = [src.problem, status === "failing" && src.last_ok ? `Last worked ${day(src.last_ok)}.` : "", mine ? `${kinds[mine.type] || mine.type}, added here` : "", typed ? handWhen(typed) : ""];
      if (about.some(Boolean)) text.append(el("span", "muted", about.filter(Boolean).join(" ")));
      li.append(el("i", `dot ${status.replace(" ", "-")}`), text);
      if (status === "never run") {
        const showing = state.events.filter((e) => e.source === src.name && e.status !== "gone").length;
        li.append(el("span", "dash-side", showing ? countText(showing, "event") : "Checked at 6 AM"));
      }
      if (status === "ok") li.append(el("span", "dash-side", src.count ? countText(src.count, "event") : "None right now"));
      if (typed) {
        const b = el("button", "dash-edit", "Edit");
        b.type = "button";
        b.setAttribute("aria-label", `Edit ${typed.title}`);
        b.onclick = () => openHand(typed);
        li.append(b);
      }
      if (mine) li.append(removeButton(mine.id, `Remove ${mine.name}? Its upcoming events will disappear.`));
      return li;
    }));
    return dashGroup(status, title, here.length, list);
  }).filter(Boolean));
}

async function loadAdmin() {
  const { run, sources, published } = await send("/api/admin", "GET");
  dash.published = published;
  showPublished();
  dash.sources = sources;
  showLastRun(run);
  showHealth();
}

$("homeButton").onclick = () => {
  $("settingsMessage").textContent = "";
  $("homeInput").value = state.home ? state.home.address : "";
  $("homeMessage").textContent = state.home ? `Found as: ${state.home.matched}` : "";
  $("homeClear").hidden = !state.home;
  $("homeDialog").showModal();
};
$("openAdmin").onclick = async () => {
  say("");
  showDashTab("overview");
  $("adminDialog").showModal();
  try { await Promise.all([loadAdmin(), loadSources()]); } catch (error) { say(error.message); }
};
$("footLists").onclick = $("signinLists").onclick = () => { closeMenus(); openList(""); };
$("signOutMenu").onclick = () => $("signOut").click();
$("homeCancel").onclick = () => $("homeDialog").close();
$("dashTabs").onclick = (event) => { const b = event.target.closest("button"); if (b) { say(""); showDashTab(b.dataset.v); } };
$("openPost").onclick = openPost;
$("shareAddress").textContent = `${location.origin}/#post=`;
$("copyShare").onclick = async () => {
  try { await navigator.clipboard.writeText($("shareAddress").textContent); $("copyShare").textContent = "Copied"; }
  catch { getSelection().selectAllChildren($("shareAddress")); }
};
$("postForm").onsubmit = readPost;
$("postCancel").onclick = () => $("postDialog").close();
$("postOnce").onclick = async () => { $("postDialog").close(); post.drafts = []; await loadSources(); openOnce(null); };
$("postWeekly").onclick = async () => { $("postDialog").close(); await loadSources(); openHand(null); };
$("onceForm").onsubmit = (event) => {
  event.preventDefault();
  const body = { ...onceValues(), handle: post.handle };
  if (post.id) saveOnce(`/api/once/${post.id}`, "PUT", body, "Saved."); else saveOnce("/api/once", "POST", body, `Added: ${body.title}`);
};
$("onceSkip").onclick = () => {
  if (post.at >= post.drafts.length - 1 || post.drafts[post.at + 1].weekly) $("onceDialog").close();
  nextDraft();
};
// Stopping part way keeps the ones already added.
$("onceCancel").onclick = () => { $("onceDialog").close(); if (post.added) finishAdding(`Added ${countText(post.added, "event")}`); };
$("onceRemove").onclick = () => {
  if (confirm(`Remove ${$("onName").value}?`)) saveOnce(`/api/once/${post.id}`, "DELETE", undefined, "Removed.");
};
$("onVenue").oninput = $("onDate").onchange = showSame;
$("adminDone").onclick = () => $("adminDialog").close();
// A click outside one of these closes it (but not a drag that only ends there),
// unless that would lose what you've typed.
for (const dialog of [$("homeDialog"), $("adminDialog"), $("handDialog"), $("postDialog"), $("onceDialog"), $("welcome")]) {
  const outside = (event) => {
    const box = dialog.getBoundingClientRect();
    return event.target === dialog && (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom);
  };
  let pressed = false;
  dialog.addEventListener("pointerdown", (event) => { pressed = outside(event); });
  dialog.addEventListener("click", (event) => { if (pressed && outside(event) && !typedIn[dialog.id]?.()) dialog.close(); });
}
$("homeForm").onsubmit = (event) => { event.preventDefault(); const a = $("homeInput").value.trim(); if (a) saveHome(a); };
$("homeClear").onclick = () => saveHome("");
$("checkForm").onsubmit = checkPage;
$("addSource").onclick = addChecked;
$("saveReminder").onclick = async () => {
  const found = sourcesState.checked || {};
  if (await saveReminder({ name: $("addName").value || found.name || "", url: found.url || $("checkUrl").value, note: $("checkNote").value })) {
    $("checkResult").hidden = true; $("checkUrl").value = "";
  }
};
$("handForm").onsubmit = saveHand;
$("handCancel").onclick = () => { $("handDialog").close(); if (post.drafts.length > 1) nextDraft(); };
$("hdAddDay").onclick = () => {
  const used = [...$("hdDays").querySelectorAll("select")].map((x) => x.value);
  $("hdDays").append(dayRow(DAY_NAMES.find((d) => !used.includes(d)), $("hdDays").querySelector("input").value));
  showDayButtons();
};
$("hdAddSkip").onclick = () => {
  const day = $("hdSkip").value;
  if (day && !hand.skips.includes(day)) hand.skips = [...hand.skips, day].sort();
  $("hdSkip").value = "";
  showSkips();
};
$("handRemove").onclick = () => {
  const name = $("hdName").value, again = sourcesState.hand.find((h) => h.key === hand.key)?.built_in;
  if (confirm(`Remove ${name}? Its upcoming dates will disappear.${again ? " You can put it back later." : ""}`)) {
    changeHand(`/api/hand/${hand.key}`, "DELETE", undefined, () => `Removed: ${name}`);
  }
};
$("handReset").onclick = () => {
  if (confirm("Undo your edits, and go back to the original details?")) {
    changeHand(`/api/hand/${hand.key}/reset`, "POST", undefined, (data) => `Back to the original: ${datesNow(data)}`);
  }
};
$("reminderForm").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("reminderText").value.trim();
  if (text && await saveReminder({ note: text })) $("reminderText").value = "";
};
