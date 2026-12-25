"use strict";
// Say Smth: what visitors suggest, and reading it in the Dashboard.

// ----------------------------------------------------------- suggestions
//
// Anyone can leave one. Typing a name first looks through what's already here.

const SUGGEST = {
  venue: { name: "What's it called?", note: "What's good there?" },
  event: { name: "What is it?", note: "When and where?" },
  fix: { name: "Which event or venue?", note: "What's wrong?" },
  hello: { name: "", note: "What's on your mind?" },
};
const suggestion = { kind: "venue" };

function showSuggest() {
  const words = SUGGEST[suggestion.kind];
  for (const b of $("suggestKind").children) {
    b.classList.toggle("on", b.dataset.v === suggestion.kind);
    b.setAttribute("aria-pressed", String(b.dataset.v === suggestion.kind));
  }
  $("suggestNameField").hidden = !words.name;
  $("suggestLinkField").hidden = !["venue", "event"].includes(suggestion.kind);
  $("suggestNameLabel").textContent = words.name;
  $("suggestNoteLabel").textContent = words.note;
  showKnown();
}

// "Already here": the place or show they're typing, if the site has it.
function showKnown() {
  const box = $("suggestKnown"), key = nameKey($("suggestName").value), kind = suggestion.kind;
  box.hidden = true;
  if (!["venue", "event"].includes(kind) || key.length < 4) return;
  const nameOf = kind === "venue" ? venueName : (e) => e.title;
  const same = state.events.filter((e) => nameKey(nameOf(e)).includes(key));
  if (!same.length) return;
  const first = same.reduce((a, b) => (a.start < b.start ? a : b)), name = nameOf(first);
  const rest = new Set(same.map((e) => nameKey(nameOf(e)))).size - 1, count = same.filter((e) => nameOf(e) === name).length;
  const see = el("button", "inline-link", kind === "venue" ? "See the venue" : "See it");
  see.type = "button";
  see.onclick = async () => {
    if (kind === "event") { openDetail([first.id], 0); return; }
    Object.assign(state, { prefs: "venues", venueSearch: name, venueType: "", venueArea: "" });
    $("venueSearch").value = name;
    await setTab("venues");
    window.scrollTo(0, 0);
  };
  box.replaceChildren(el("span", "", `Already here: ${name}, ${countText(count, "date")} coming up${rest ? `, and ${rest} more like it` : ""}. `), see);
  box.hidden = false;
}

function resetSuggest() {
  for (const id of ["suggestName", "suggestLink", "suggestNote", "suggestCompany"]) $(id).value = "";
  $("suggestMessage").hidden = true;
  $("suggestThanks").hidden = true;
  $("suggestForm").hidden = false;
  showKnown();
}
$("suggestKind").onclick = (event) => {
  const b = event.target.closest("button");
  if (b) { suggestion.kind = b.dataset.v; $("suggestMessage").hidden = true; showSuggest(); }
};
$("suggestName").oninput = showKnown;
$("suggestForm").onsubmit = async (event) => {
  event.preventDefault();
  const words = SUGGEST[suggestion.kind], linked = !$("suggestLinkField").hidden;
  const body = { kind: suggestion.kind, name: words.name ? $("suggestName").value.trim() : "", link: linked ? $("suggestLink").value.trim() : "",
    note: $("suggestNote").value.trim(), contact: $("suggestContact").value.trim(), company: $("suggestCompany").value };
  const say = (text) => { $("suggestMessage").textContent = text; $("suggestMessage").hidden = !text; };
  if (!body.name && !body.note && !body.link) { say("Write something first."); $(words.name ? "suggestName" : "suggestNote").focus(); return; }
  say("");
  $("suggestSend").disabled = true;
  try {
    await send("/api/suggest", "POST", body);
    $("suggestForm").hidden = true;
    $("suggestThanks").hidden = false;
    $("suggestThanksTitle").focus();
  } catch (error) { say(`${error.message} Your words are still here.`); }
  $("suggestSend").disabled = false;
};
$("suggestAgain").onclick = () => { resetSuggest(); $("suggestName").focus(); };
$("suggestDone").onclick = async () => { resetSuggest(); await setTab("all"); window.scrollTo(0, 0); };

// The owner's side, at the top of the Dashboard.
function showInbox() {
  const box = $("inbox"), kinds = { venue: "Place", event: "Event", fix: "Something's wrong", hello: "Note" };
  box.replaceChildren();
  if (!sourcesState.inbox.length) return;
  const list = el("ul", "dash-list");
  list.append(...sourcesState.inbox.map((m) => {
    const li = el("li"), text = el("div", "dash-main");
    text.append(el("strong", "", m.name || kinds[m.kind]));
    if (m.note) text.append(el("span", "inbox-note", m.note));
    if (/^https?:/.test(m.link || "")) {
      const a = el("a", "", m.link.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""));
      a.href = m.link; a.target = "_blank"; a.rel = "noopener noreferrer";
      text.append(a);
    }
    text.append(el("span", "muted", [m.name ? kinds[m.kind] : "", shortDate(localDay(new Date(m.at))), m.contact ? `from ${m.contact}` : ""].filter(Boolean).join(" · ")));
    li.append(text);
    if (m.kind === "venue" && m.link) {
      const check = el("button", "dash-edit", "Check page");
      check.type = "button";
      check.onclick = () => { showDashTab("health"); $("checkUrl").value = m.link; $("checkForm").requestSubmit(); };
      li.append(check);
    }
    const done = el("button", "dash-remove", "Done");
    done.type = "button";
    done.setAttribute("aria-label", `Done with ${m.name || "this note"}: remove it`);
    done.onclick = async () => {
      done.disabled = true;
      try { await send(`/api/suggest/${m.id}`, "DELETE"); await loadSources(); $("adminDone").focus(); }
      catch (error) { done.disabled = false; say(error.message); }
    };
    li.append(done);
    return li;
  }));
  box.append(dashCard("Suggestions", "", list));
}
