"use strict";

const STAGES = ["parse", "analyze", "characters", "player", "director", "validate"];
const SUBTABS = [
  ["overview", "Overview"], ["cast", "Cast"], ["player", "Player"], ["arc", "Director arc"],
  ["events", "Events"], ["raw", "Raw card"], ["trace", "Trace"], ["json", "JSON"],
];
const PLAYER_KEY = "tavern.player";

const app = {
  cards: [], states: {}, selected: null, sub: "overview", rawCards: {}, pollTimer: null,
  players: [], playerSlug: "", runs: [], runId: null, runPlayer: null, ingesting: false,
  openings: {},  // card id -> chosen opening (0 = the first message)
};

// Shared helpers ($, esc, nl, list, chips, kv, knowledge, api, renderCall, ...) live in common.js.

function charName(state, id) {
  if (id === "player") return state.player.name + " (player)";
  const c = (state.characters || []).find((x) => x.id === id);
  return c ? c.name : id;
}
const names = (state, ids) => chips((ids || []).map((i) => charName(state, i)));

// --- player form ---------------------------------------------------------------

const DEFAULT_PLAYER = {
  name: "Kael", pronouns: "he/him",
  appearance: "Late twenties, lean, weathered face, a scar across the left eyebrow, travel-worn coat.",
  background: "Former courier who lost everything when a job went wrong; now drifts from place to place, taking odd jobs and avoiding old debts.",
  personality: "Dry humour, observant, slow to trust but loyal once he does.",
  motivations: "Wants to pay off a dangerous debt and find somewhere he belongs.",
  tone_preferences: "Grounded, character-driven drama with moments of humour; slow-burn tension.",
  content_boundaries: "Keep violence non-gratuitous; fade to black on explicit content.",
};

function fillPlayerForm(data) {
  const form = $("#player-form");
  for (const k of Object.keys(DEFAULT_PLAYER)) form.elements[k].value = data[k] ?? "";
  updateRunNote();
}

function currentPlayer() {
  const form = $("#player-form");
  const player = {};
  for (const k of Object.keys(DEFAULT_PLAYER)) player[k] = form.elements[k].value.trim();
  return player;
}

function readPlayerForm() {
  const player = currentPlayer();
  storageSet(PLAYER_KEY, player);
  return { player, force_refresh: $("#player-form").elements.force_refresh.checked };
}

const samePlayer = (a, b) => !!a && !!b && Object.keys(DEFAULT_PLAYER).every((k) => (a[k] ?? "").trim() === (b[k] ?? "").trim());

// --- saved player identities ------------------------------------------------------

const slugify = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "player";

function renderPlayerSelect() {
  const sel = $("#player-select");
  const known = app.players.some((p) => p.slug === app.playerSlug);
  sel.innerHTML = (known ? "" : `<option value="">— unsaved player —</option>`) +
    app.players.map((p) => `<option value="${esc(p.slug)}" ${p.slug === app.playerSlug ? "selected" : ""}>${esc(p.profile.name)}</option>`).join("");
  $("#player-save").disabled = !known;
  $("#player-delete").disabled = !known;
}

async function refreshPlayers() {
  app.players = await api("/api/players");
  renderPlayerSelect();
}

async function choosePlayer(slug) {
  app.playerSlug = slug;
  renderPlayerSelect();
  const p = app.players.find((x) => x.slug === slug);
  if (!p) return;
  fillPlayerForm(p.profile);
  storageSet(PLAYER_KEY, p.profile);
  const run = app.runs.find((r) => samePlayer(r.player, p.profile));  // runs are newest first
  if (run) {
    $("#run-select").value = run.run_id;
    await loadRun();
  } else {
    app.runId = null; app.runPlayer = null; app.states = {};
    render();
    updateRunNote();
    $("#global-status").textContent = `${p.profile.name} has no ingested runs yet.`;
  }
}

async function savePlayer(asNew) {
  const profile = currentPlayer();
  if (!profile.name) { $("#global-status").textContent = "The player needs a name."; return; }
  let slug = app.playerSlug;
  if (asNew || !slug) {
    slug = slugify(profile.name);
    for (let n = 2; app.players.some((p) => p.slug === slug); n++) slug = `${slugify(profile.name)}-${n}`;
  }
  await api(`/api/players/${encodeURIComponent(slug)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(profile) });
  app.playerSlug = slug;
  await refreshPlayers();
  $("#global-status").textContent = `Saved player ${profile.name}.`;
}

let deleteArmed = null;
async function deletePlayer() {
  const btn = $("#player-delete");
  if (!app.playerSlug) return;
  if (!deleteArmed) {  // two-step confirmation without a browser dialog
    btn.textContent = "Confirm?";
    deleteArmed = setTimeout(() => { btn.textContent = "Delete"; deleteArmed = null; }, 3000);
    return;
  }
  clearTimeout(deleteArmed); deleteArmed = null; btn.textContent = "Delete";
  await api(`/api/players/${encodeURIComponent(app.playerSlug)}`, { method: "DELETE" });
  app.playerSlug = "";
  await refreshPlayers();
}

function updateRunNote() {
  const note = $("#run-note");
  if (!note) return;
  note.textContent = app.runId && samePlayer(app.runPlayer, currentPlayer())
    ? `Ingesting adds to run ${app.runId} (same player).`
    : "Ingesting starts a new run" + (app.runId ? " (the player differs from the loaded run)." : ".");
}

// --- sidebar -------------------------------------------------------------------

function renderCardList() {
  $("#card-count").textContent = `(${app.cards.length})`;
  $("#card-list").innerHTML = app.cards.map((c) => {
    const st = app.states[c.card_id];
    const dots = STAGES.map((s) => {
      const status = st ? st.stages[s].status : "pending";
      return `<span class="dot ${status}" title="${s}: ${status}${st && st.stages[s].detail ? " — " + esc(st.stages[s].detail) : ""}">${s}</span>`;
    }).join("");
    return `<li data-card="${esc(c.card_id)}" class="${app.selected === c.card_id ? "active" : ""}">
      ${c.avatar ? `<img class="avatar" src="/api/cards/${encodeURIComponent(c.card_id)}/avatar" alt="" loading="lazy">` : `<div class="avatar"></div>`}
      <div class="meta"><div class="name">${esc(c.name)}</div>
      <div class="muted" style="font-size:11px">${esc(c.spec)} · ${c.total_chars.toLocaleString()} chars</div>
      <div class="stages">${dots}</div></div></li>`;
  }).join("");
}

async function refreshGames() {
  const games = await api("/api/games");
  $("#game-list").innerHTML = games.length ? games.map((g) =>
    `<li><a href="/play?game=${encodeURIComponent(g.game_id)}">${esc(g.title)}</a>
      <span class="muted">· turn ${g.turn} · ${esc(g.created_at.replace("T", " "))}</span></li>`).join("")
    : `<li class="muted">No games yet.</li>`;
}

async function startGame(cardId) {
  const s = app.states[cardId];
  try {
    const { game_id } = await postJSON("/api/games", { run_id: s.run_id, card_id: cardId, greeting: app.openings[cardId] || 0 });
    window.location.href = `/play?game=${encodeURIComponent(game_id)}`;
  } catch (e) {
    $("#global-status").textContent = `Could not start game: ${e.message}`;
    refreshModelStatus();
  }
}

// Cards with several openings (alternate greetings): pick which one the game starts from.
function openingPicker(s) {
  const id = s.card_id;
  const card = app.cards.find((c) => c.card_id === id);
  if (!card || (card.greetings || 1) < 2) return { picker: "", preview: "" };
  const raw = app.rawCards[id];
  if (!raw) api(`/api/cards/${encodeURIComponent(id)}`).then((data) => { app.rawCards[id] = data; if (app.selected === id) render(); });
  const fill = (t) => String(t || "").replace(/\{\{char\}\}/gi, card.name).replace(/\{\{user\}\}/gi, s.player.name);
  const texts = raw ? [raw.first_mes, ...(raw.alternate_greetings || [])].map(fill) : [];
  const pick = app.openings[id] || 0;
  const snippet = (t) => { const x = t.replace(/\s+/g, " ").trim(); return x.length > 70 ? x.slice(0, 70) + "…" : x; };
  const options = Array.from({ length: card.greetings }, (_, i) =>
    `<option value="${i}" ${i === pick ? "selected" : ""}>${i + 1}${i === 0 ? " (first message)" : ""}${texts[i] ? " — " + esc(snippet(texts[i])) : ""}</option>`).join("");
  return {
    picker: `<label class="opening-pick" title="This card has ${card.greetings} openings. Any but the first costs two extra LLM calls the first time it is played in this run.">Opening <select data-opening="${esc(id)}">${options}</select></label>`,
    preview: texts[pick] ? `<details class="box opening-preview" data-key="opening-${esc(id)}"><summary>Opening ${pick + 1} of ${card.greetings}</summary>${md(texts[pick])}</details>` : "",
  };
}

// --- model status ------------------------------------------------------------------

function renderModelStatus(d) {
  const el = $("#model-status");
  if (d.error) { el.innerHTML = `${statusDot({ status: "error", message: d.error })} models: ${esc(d.error)}`; return; }
  const { roles, models } = d;
  const one = (role) => `${statusDot(roles[role])}${esc(role)}: ${esc(models[role].model)}`;
  el.innerHTML = models.single_model ? `${statusDot(roles.planner)}${esc(models.planner.model)}` : `${one("planner")} · ${one("writer")}`;
}

async function refreshRuns() {
  app.runs = await api("/api/runs");
  $("#run-select").innerHTML = `<option value="">— select a run —</option>` +
    app.runs.map((r) => `<option value="${esc(r.run_id)}" ${r.run_id === app.runId ? "selected" : ""}>${esc(r.run_id)} · ${esc(r.player_name)} · ${r.cards} cards</option>`).join("");
}

// --- main view ---------------------------------------------------------------

function renderTabs() {
  $("#card-tabs").innerHTML = app.cards.filter((c) => app.states[c.card_id]).map((c) =>
    `<button data-card="${esc(c.card_id)}" class="${app.selected === c.card_id ? "active" : ""}">${esc(c.name)}</button>`).join("");
}

function render() {
  renderCardList();
  renderTabs();
  const view = $("#card-view");
  const card = app.cards.find((c) => c.card_id === app.selected);
  if (!card) return;
  const state = app.states[card.card_id];
  const subs = `<nav class="tabs subtabs">${SUBTABS.map(([k, label]) =>
    `<button data-sub="${k}" class="${app.sub === k ? "active" : ""}">${label}</button>`).join("")}</nav>`;
  let body;
  if (app.sub === "raw") body = renderRaw(card.card_id);
  else if (!state) body = `<div class="empty">Not ingested yet in this run.<br><br>${ingestOneButton(card.card_id)}</div>`;
  else body = (state.error ? `<div class="error-box"><b>Error:</b> ${esc(state.error)}</div>` : "") + RENDERERS[app.sub](state);
  renderPreservingOpen(view, subs + body);
}

const RENDERERS = {
  overview(s) {
    const a = s.analysis;
    if (!a) return pending(s, "analyze");
    const set = a.setting;
    const sc = s.scene;
    const playable = s.run_id && s.stages.validate.status === "done" && !s.error;
    const opening = playable ? openingPicker(s) : { picker: "", preview: "" };
    return `<div class="play-bar"><button type="button" class="play-btn" data-play="${esc(s.card_id)}" ${playable ? "" : "disabled"}>▶ Play this story</button>
      ${opening.picker}
      <span class="muted">${playable ? `Starts a new game from run ${esc(s.run_id)}.` : "Available once ingestion of this card has finished."}</span>
      ${ingestOneButton(s.card_id)}</div>${opening.preview}
    <div class="grid">
      <div class="box"><h3>Card</h3>${kv([
        ["Kind", `<span class="chip">${esc(a.card_kind)}</span>`],
        ["Implied player role", nl(a.implied_player_role)],
        ["Opening situation", nl(a.opening_situation)],
      ])}<h4>Cast found in card</h4>
      <table><tr><th>Name</th><th>Role</th><th>Summary</th></tr>${a.cast.map((c) =>
        `<tr><td>${esc(c.name)}</td><td><span class="chip">${esc(c.role)}</span></td><td>${nl(c.summary)}</td></tr>`).join("")}</table></div>
      <div class="box"><h3>Setting: ${esc(set.name)}</h3>${kv([
        ["Genre", esc(set.genre)], ["Era", esc(set.era)], ["Tone", esc(set.tone)], ["Summary", nl(set.summary)],
      ])}<h4>World rules</h4>${list(set.world_rules)}</div>
      <div class="box"><h3>Opening scene snapshot</h3>${sc ? kv([
        ["Location", nl(sc.location)], ["Time", nl(sc.time)], ["Atmosphere", nl(sc.atmosphere)],
        ["Present", names(s, sc.present_character_ids)], ["Objects", chips(sc.notable_objects)],
        ["Active threads", chips(sc.active_thread_ids.map((t) => threadTitle(s, t)))], ["Scene goal", nl(sc.scene_goal)],
      ]) : pending(s, "director")}</div>
      <div class="box"><h3>Threads</h3>${s.threads.length ? s.threads.map((t) => `<p><b>${esc(t.id)} · ${esc(t.title)}</b><br>${nl(t.description)}<br>
        <span class="muted">Stakes:</span> ${nl(t.stakes)}<br>${names(s, t.involved_character_ids)}</p>`).join("") : pending(s, "director")}</div>
      <div class="box"><h3>Canon facts</h3>${list(a.canon_facts)}</div>
      <div class="box"><h3>Style directives (OOC, kept out of fiction)</h3>${list(a.style_directives)}
        <h4>Content notes</h4>${list(a.content_notes)}</div>
      <div class="box"><h3>Validation warnings</h3>${s.stages.validate.status === "done"
        ? (s.validation_warnings.length ? s.validation_warnings.map((w) => `<div class="warn">${esc(w)}</div>`).join("") : `<span class="muted">None.</span>`)
        : pending(s, "validate")}</div>
    </div>`;
  },

  cast(s) {
    if (!s.characters.length) return pending(s, "characters");
    return `<div class="grid">${s.characters.map((c) => `<div class="box">
      <h3>${esc(c.name)} <span class="chip">${esc(c.role)}</span> <span class="muted" style="font-size:12px">id: ${esc(c.id)}</span></h3>
      <p>${nl(c.summary)}</p>
      ${kv([["Appearance", nl(c.appearance)], ["Traits", chips(c.traits)], ["Backstory", nl(c.backstory)]])}
      <h4>Goals</h4>${kv([["Immediate", list(c.goals.immediate)], ["Long-term", list(c.goals.long_term)]])}
      <h4>Fears / wounds</h4>${list(c.fears)}
      <h4 class="secret">Secrets</h4>${list(c.secrets)}
      <h4>Knows</h4>${knowledge(c.knowledge)}
      <h4>Does not know</h4>${list(c.knowledge_limits)}
      <h4>Voice</h4>${kv([["Patterns", list(c.voice.speech_patterns)], ["Vocabulary", nl(c.voice.vocabulary)]])}
      ${c.voice.sample_lines.map((l) => `<div class="quote">${nl(l)}</div>`).join("")}
      <h4>Relationships</h4>${c.relationships.length ? `<table>${c.relationships.map((r) =>
        `<tr><td><b>${esc(r.target)}</b></td><td>${nl(r.stance)}${r.notes ? `<br><span class="muted">${nl(r.notes)}</span>` : ""}</td></tr>`).join("")}</table>` : `<span class="muted">—</span>`}
      <h4>Toward the player</h4>${kv([["History", nl(c.history_with_player)], ["Stance", nl(c.stance_toward_player)]])}
      <h4>Beliefs about the player</h4>${knowledge(c.beliefs_about_player)}
      <h4>Portrayal boundaries</h4>${list(c.boundaries)}
    </div>`).join("")}</div>`;
  },

  player(s) {
    const p = s.player_integration;
    const prof = s.player;
    return `<div class="grid">
      <div class="box"><h3>Player profile (input)</h3>${kv(Object.entries(prof).map(([k, v]) => [k.replace(/_/g, " "), nl(v)]))}</div>
      <div class="box"><h3>Integration into the world</h3>${p ? kv([
        ["In-world role", nl(p.in_world_role)], ["Adapted background", nl(p.adapted_background)], ["Why present", nl(p.reason_present)],
      ]) + `<h4>Hooks (opportunities, not decisions)</h4>${list(p.hooks)}
        <h4>Friction points</h4>${list(p.friction_points)}
        <h4>Must stay undecided</h4>${list(p.undecided_player_intent)}` : pending(s, "player")}</div>
      ${p ? `<div class="box" style="grid-column:1/-1"><h3>What each NPC knows / feels about the player</h3>
        <table><tr><th>Character</th><th>History</th><th>Stance</th><th>Beliefs</th></tr>${p.npc_views.map((v) =>
          `<tr><td><b>${esc(charName(s, v.character_id))}</b></td><td>${nl(v.history_with_player)}</td><td>${nl(v.stance)}</td><td>${knowledge(v.beliefs)}</td></tr>`).join("")}</table></div>` : ""}
    </div>`;
  },

  arc(s) {
    const a = s.arc;
    if (!a) return pending(s, "director");
    return `<div class="box"><h3>Premise</h3><p>${nl(a.premise)}</p>
      ${kv([["Central question", `<b>${nl(a.central_question)}</b>`], ["Themes", chips(a.themes)], ["Pacing", nl(a.pacing_notes)]])}
      <h4>Open questions</h4>${list(a.open_questions)}</div>
      <h3>Milestones</h3>${a.milestones.map((m) => `<div class="milestone box">
        <b>${esc(m.id)} · ${esc(m.title)}</b><p>${nl(m.summary)}</p>
        ${kv([["Preconditions", list(m.preconditions)], ["Completed when", nl(m.completion_condition)],
              ["Characters", names(s, m.involved_character_ids)], ["Threads", chips(m.thread_ids.map((t) => threadTitle(s, t)))]])}</div>`).join("")}
      <h3>Surprise candidates</h3>
      <div class="box"><table><tr><th>Surprise</th><th>Cause / foreshadowing</th><th>NPC motive</th><th>Cost</th><th>Consequence</th><th>Choice offered</th></tr>
      ${a.surprises.map((x) => `<tr><td><b>${esc(x.id)} · ${esc(x.title)}</b><br>${nl(x.description)}<br>${chips([threadTitle(s, x.affected_thread_id)])}</td>
        <td>${nl(x.cause_foreshadowing)}</td><td>${nl(x.npc_motive)}</td><td>${nl(x.cost)}</td><td>${nl(x.observable_consequence)}</td><td>${nl(x.player_choice_offered)}</td></tr>`).join("")}</table></div>
      <div class="grid" style="margin-top:12px">
        <div class="box"><h3>Possible endings</h3>${a.possible_endings.map((e) => `<p><b>${esc(e.title)}</b><br>${nl(e.description)}<br><span class="muted">If:</span> ${nl(e.conditions)}</p>`).join("")}</div>
        <div class="box"><h3>Replan triggers</h3>${list(a.replan_triggers)}</div>
      </div>`;
  },

  events(s) {
    if (!s.events.length) return pending(s, "director");
    return `<div class="box"><table><tr><th>ID</th><th>When</th><th>Where</th><th>What</th><th>Actors</th><th>Witnesses</th><th>Source</th></tr>
      ${s.events.map((e) => `<tr><td>${esc(e.id)}</td><td>${esc(e.when)}</td><td>${nl(e.where)}</td><td>${nl(e.description)}</td>
        <td>${names(s, e.actor_ids)}</td><td>${names(s, e.witness_ids)}</td><td><span class="chip ${esc(e.provenance)}">${esc(e.provenance)}</span></td></tr>`).join("")}
    </table></div>`;
  },

  trace(s) {
    if (!s.trace.length) return `<div class="empty">No LLM calls yet.</div>`;
    const tot = s.trace.reduce((a, t) => ({ p: a.p + (t.prompt_tokens || 0), c: a.c + (t.completion_tokens || 0), l: a.l + t.latency_s }), { p: 0, c: 0, l: 0 });
    return `<p class="muted">${s.trace.length} calls · ${tot.p.toLocaleString()} prompt + ${tot.c.toLocaleString()} completion tokens · ${tot.l.toFixed(1)} s summed latency (cached calls included)</p>` +
      s.trace.map((t, i) => renderCall(t, `trace-${i}`)).join("");
  },

  json(s) {
    return `<pre>${esc(JSON.stringify(s, null, 2))}</pre>`;
  },
};

function threadTitle(s, id) {
  const t = (s.threads || []).find((x) => x.id === id);
  return t ? `${id} · ${t.title}` : id;
}

function pending(s, stage) {
  const st = s.stages[stage];
  return `<div class="empty">Stage <b>${esc(stage)}</b>: ${esc(st ? st.status : "pending")}${st && st.detail ? " — " + esc(st.detail) : ""}</div>`;
}

function renderRaw(cardId) {
  const c = app.rawCards[cardId];
  if (!c) {
    api(`/api/cards/${encodeURIComponent(cardId)}`).then((data) => { app.rawCards[cardId] = data; if (app.sub === "raw") render(); });
    return `<div class="empty">Loading…</div>`;
  }
  const fields = ["description", "personality", "scenario", "first_mes", "mes_example", "system_prompt", "post_history_instructions", "creator_notes", "depth_prompt"];
  return `<div class="box">${kv([["Card ID", esc(c.card_id)], ["File", esc(c.source_file)], ["Spec", esc(c.spec)], ["Creator", esc(c.creator)], ["Tags", chips(c.tags)]])}</div>` +
    fields.filter((f) => c[f]).map((f) => `<details class="box" data-key="raw-${f}" ${f === "description" ? "open" : ""}><summary><b>${f}</b> (${c[f].length.toLocaleString()} chars)</summary><pre>${esc(c[f])}</pre></details>`).join("") +
    c.alternate_greetings.map((g, i) => `<details class="box" data-key="raw-alt${i}"><summary><b>alternate greeting ${i + 1}</b></summary><pre>${esc(g)}</pre></details>`).join("") +
    c.character_book.map((e, i) => `<details class="box" data-key="raw-lore${i}"><summary><b>lore:</b> ${esc(e.name || e.keys.join(", "))}</summary><pre>${esc(e.content)}</pre></details>`).join("");
}

// --- ingestion / runs ------------------------------------------------------------

function applyStates(states) {
  for (const s of states) app.states[s.card_id] = s;
  if (!app.selected || !app.states[app.selected]) app.selected = states[0]?.card_id ?? app.selected;
  render();
}

function ingestOneButton(cardId) {
  return `<button type="button" class="secondary ingest-one" data-ingest="${esc(cardId)}" ${app.ingesting ? "disabled" : ""}
    title="Ingest only this card for the player in the form (adds to the loaded run if it is the same player)">⟳ Ingest this card</button>`;
}

function setIngesting(on) {
  app.ingesting = on;
  $("#ingest-btn").disabled = on;
  render();
}

async function startIngest(ev, cardIds = null) {
  ev?.preventDefault();
  if (app.ingesting) return;
  const { player, force_refresh } = readPlayerForm();
  setIngesting(true);
  try {
    const r = await postJSON("/api/ingest", { player, force_refresh, card_ids: cardIds, run_id: app.runId });
    if (!r.added_to_run) app.states = {};  // a new run: the old run's cards belong to another player/run
    app.runId = r.run_id;
    app.runPlayer = player;
    updateRunNote();
    $("#global-status").textContent = `Run ${r.run_id}: ingesting${r.added_to_run ? " (adding to this run)" : ""}…`;
    poll(r.job_id);
  } catch (e) {
    $("#global-status").textContent = `Error: ${e.message}`;
    setIngesting(false);
  }
}

async function poll(jobId) {
  clearTimeout(app.pollTimer);
  try {
    const job = await api(`/api/jobs/${jobId}`);
    applyStates(job.states);
    const done = job.states.filter((s) => s.stages.validate.status === "done" || s.error).length;
    $("#global-status").textContent = `Run ${job.run_id}: ${done}/${job.states.length} cards finished${job.done ? "" : "…"}${job.error ? " — " + job.error : ""}`;
    if (job.done) { setIngesting(false); refreshRuns(); return; }
  } catch (e) {
    $("#global-status").textContent = `Polling error: ${e.message}`;
  }
  app.pollTimer = setTimeout(() => poll(jobId), 1500);
}

async function loadRun() {
  const runId = $("#run-select").value;
  if (!runId) return;
  const run = await api(`/api/runs/${encodeURIComponent(runId)}`);
  app.states = {};
  app.runId = runId;
  app.runPlayer = run.player;
  fillPlayerForm(run.player);
  const saved = app.players.find((p) => samePlayer(p.profile, run.player));
  app.playerSlug = saved ? saved.slug : "";
  renderPlayerSelect();
  applyStates(run.states);
  $("#global-status").textContent = `Loaded run ${runId} (player: ${run.player.name})`;
}

// --- events -----------------------------------------------------------------------

document.addEventListener("click", (ev) => {
  const play = ev.target.closest("[data-play]");
  if (play) { startGame(play.dataset.play); return; }
  const one = ev.target.closest("[data-ingest]");
  if (one) { startIngest(null, [one.dataset.ingest]); return; }
  const sub = ev.target.closest("[data-sub]");
  if (sub) { app.sub = sub.dataset.sub; render(); return; }
  const card = ev.target.closest("[data-card]");
  if (card) { app.selected = card.dataset.card; render(); }
});
const report = (e) => { $("#global-status").textContent = e.message; };
$("#player-form").addEventListener("submit", (ev) => startIngest(ev));
$("#player-form").addEventListener("input", updateRunNote);
$("#load-run-btn").addEventListener("click", () => loadRun().catch(report));
$("#player-select").addEventListener("change", (ev) => choosePlayer(ev.target.value).catch(report));
document.addEventListener("change", (ev) => {
  const o = ev.target.closest("[data-opening]");
  if (o) { app.openings[o.dataset.opening] = Number(o.value); render(); }
});
const refreshModelStatus = watchModelStatus(renderModelStatus);
$("#player-save").addEventListener("click", () => savePlayer(false).catch(report));
$("#player-save-new").addEventListener("click", () => savePlayer(true).catch(report));
$("#player-delete").addEventListener("click", () => deletePlayer().catch(report));

(async function init() {
  const draft = storageGet(PLAYER_KEY, null) || DEFAULT_PLAYER;
  fillPlayerForm(draft);
  const [{ cards, errors }] = await Promise.all([api("/api/cards"), refreshPlayers(), refreshRuns()]);
  // with an empty library the form holds the last-used (or default) player, offered as "unsaved" until Save
  const saved = app.players.find((p) => samePlayer(p.profile, draft));
  if (saved) { app.playerSlug = saved.slug; renderPlayerSelect(); }
  app.cards = cards;
  if (Object.keys(errors).length) $("#global-status").textContent = "Card errors: " + Object.entries(errors).map(([f, e]) => `${f}: ${e}`).join("; ");
  app.selected = cards[0]?.card_id ?? null;
  render();
  refreshGames();
})();
