"use strict";

const STAGES = ["parse", "analyze", "characters", "player", "director", "validate"];
const SUBTABS = [
  ["overview", "Overview"], ["cast", "Cast"], ["player", "Player"], ["arc", "Director arc"],
  ["events", "Events"], ["raw", "Raw card"], ["trace", "Trace"], ["json", "JSON"],
];
const PLAYER_KEY = "tavern.player";

const app = { cards: [], states: {}, selected: null, sub: "overview", rawCards: {}, pollTimer: null };

// --- helpers -----------------------------------------------------------------

const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nl = (v) => esc(v).replace(/\n/g, "<br>");
const list = (items, cls = "plain") => (items && items.length) ? `<ul class="${cls}">${items.map((i) => `<li>${nl(i)}</li>`).join("")}</ul>` : `<span class="muted">—</span>`;
const chips = (items) => (items || []).map((i) => `<span class="chip">${esc(i)}</span>`).join("") || `<span class="muted">—</span>`;
const kv = (pairs) => `<dl class="kv">${pairs.filter(([, v]) => v !== undefined).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v || '<span class="muted">—</span>'}</dd>`).join("")}</dl>`;
const knowledge = (items) => (items && items.length)
  ? `<ul class="plain">${items.map((k) => `<li>${nl(k.fact)} <span class="chip ${esc(k.provenance)}">${esc(k.provenance)}</span></li>`).join("")}</ul>`
  : `<span class="muted">—</span>`;

async function api(path, opts) {
  const res = await fetch(path, opts);
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json();
}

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

function loadPlayerForm() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(PLAYER_KEY) || "null"); } catch { /* storage unavailable */ }
  const data = saved || DEFAULT_PLAYER;
  const form = $("#player-form");
  for (const [k, v] of Object.entries(data)) if (form.elements[k] && k !== "force_refresh") form.elements[k].value = v;
}

function readPlayerForm() {
  const form = $("#player-form");
  const player = {};
  for (const k of Object.keys(DEFAULT_PLAYER)) player[k] = form.elements[k].value.trim();
  try { localStorage.setItem(PLAYER_KEY, JSON.stringify(player)); } catch { /* ignore */ }
  return { player, force_refresh: form.elements.force_refresh.checked };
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

async function refreshRuns() {
  const runs = await api("/api/runs");
  $("#run-select").innerHTML = `<option value="">— select a run —</option>` +
    runs.map((r) => `<option value="${esc(r.run_id)}">${esc(r.run_id)} · ${esc(r.player_name)} · ${r.cards} cards</option>`).join("");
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
  else if (!state) body = `<div class="empty">Not ingested yet in this session/run.</div>`;
  else body = (state.error ? `<div class="error-box"><b>Error:</b> ${esc(state.error)}</div>` : "") + RENDERERS[app.sub](state);
  // keep <details> open-state across re-renders during polling
  const open = new Set([...view.querySelectorAll("details[open]")].map((d) => d.dataset.key));
  view.innerHTML = subs + body;
  view.querySelectorAll("details[data-key]").forEach((d) => { if (open.has(d.dataset.key)) d.open = true; });
}

const RENDERERS = {
  overview(s) {
    const a = s.analysis;
    if (!a) return pending(s, "analyze");
    const set = a.setting;
    const sc = s.scene;
    return `<div class="grid">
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
      s.trace.map((t, i) => `<details class="trace-row box ${t.ok ? "" : "fail"} ${t.cached ? "cached" : ""}" data-key="trace-${i}">
        <summary><b>${esc(t.stage)}</b> · ${esc(t.label)} · attempt ${t.attempt} · ${t.ok ? "ok" : "FAILED"} · ${t.latency_s}s ·
          ${t.prompt_tokens ?? "?"}/${t.completion_tokens ?? "?"} tok${t.cached ? " · cached" : ""}</summary>
        ${t.error ? `<div class="error-box">${esc(t.error)}</div>` : ""}
        ${t.messages.map((m, j) => `<details data-key="trace-${i}-m${j}"><summary>${esc(m.role)} message (${m.content.length.toLocaleString()} chars)</summary><pre>${esc(m.content)}</pre></details>`).join("")}
        <details data-key="trace-${i}-resp" open><summary>raw response</summary><pre>${esc(t.raw_response)}</pre></details>
      </details>`).join("");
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

async function startIngest(ev) {
  ev.preventDefault();
  const { player, force_refresh } = readPlayerForm();
  $("#ingest-btn").disabled = true;
  app.states = {};
  try {
    const { job_id, run_id } = await api("/api/ingest", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ player, force_refresh }),
    });
    $("#global-status").textContent = `Run ${run_id}: ingesting…`;
    poll(job_id);
  } catch (e) {
    $("#global-status").textContent = `Error: ${e.message}`;
    $("#ingest-btn").disabled = false;
  }
}

async function poll(jobId) {
  clearTimeout(app.pollTimer);
  try {
    const job = await api(`/api/jobs/${jobId}`);
    applyStates(job.states);
    const done = job.states.filter((s) => s.stages.validate.status === "done" || s.error).length;
    $("#global-status").textContent = `Run ${job.run_id}: ${done}/${job.states.length} cards finished${job.done ? "" : "…"}${job.error ? " — " + job.error : ""}`;
    if (job.done) { $("#ingest-btn").disabled = false; refreshRuns(); return; }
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
  const form = $("#player-form");
  for (const k of Object.keys(DEFAULT_PLAYER)) form.elements[k].value = run.player[k] ?? "";
  applyStates(run.states);
  $("#global-status").textContent = `Loaded run ${runId} (player: ${run.player.name})`;
}

// --- events -----------------------------------------------------------------------

document.addEventListener("click", (ev) => {
  const sub = ev.target.closest("[data-sub]");
  if (sub) { app.sub = sub.dataset.sub; render(); return; }
  const card = ev.target.closest("[data-card]");
  if (card) { app.selected = card.dataset.card; render(); }
});
$("#player-form").addEventListener("submit", startIngest);
$("#load-run-btn").addEventListener("click", () => loadRun().catch((e) => { $("#global-status").textContent = e.message; }));

(async function init() {
  loadPlayerForm();
  const { cards, errors } = await api("/api/cards");
  app.cards = cards;
  if (Object.keys(errors).length) $("#global-status").textContent = "Card errors: " + Object.entries(errors).map(([f, e]) => `${f}: ${e}`).join("; ");
  app.selected = cards[0]?.card_id ?? null;
  render();
  refreshRuns();
})();
