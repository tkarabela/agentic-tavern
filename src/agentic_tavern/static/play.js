"use strict";

const INTERNALS_KEY = "tavern.showInternals";
const PANEL_KEY = "tavern.panelTab";
const PANELS = [["scene", "Scene"], ["cast", "Cast"], ["knowledge", "Knowledge"], ["arc", "Arc"], ["ledger", "Ledger"], ["json", "JSON"]];

const game = {
  id: new URLSearchParams(location.search).get("game"),
  seq: 0, epoch: -1, entries: [], world: null, base: null, models: null, busy: false, currentStep: "",
  panel: storageGet(PANEL_KEY, "scene"), timer: null,
};

// --- names / avatars --------------------------------------------------------------

function chars() { return game.base ? game.base.characters : []; }
function charById(id) { return chars().find((c) => c.id === id); }
function nameOf(id) {
  if (id === "player") return game.world ? game.world.player.name : "Player";
  const c = charById(id);
  return c ? c.name : id;
}
const names = (ids) => chips((ids || []).map(nameOf));

function hue(id) { let h = 0; for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) % 360; return h; }
function avatar(id, size = "") {
  const primaries = chars().filter((c) => c.role === "primary");
  if (primaries.length === 1 && primaries[0].id === id) {
    return `<img class="avatar npc-avatar ${size}" src="/api/cards/${encodeURIComponent(game.base.card_id)}/avatar" alt="">`;
  }
  return `<div class="avatar npc-avatar initial ${size}" style="--h:${hue(id)}">${esc(nameOf(id).slice(0, 1))}</div>`;
}

// --- chat ----------------------------------------------------------------------------

function renderEntry(e) {
  switch (e.kind) {
    case "player":
      return `<div class="msg player"><div class="meta">${esc(nameOf("player"))} · turn ${e.turn}</div><div class="bubble">${md(e.text)}</div></div>`;
    case "prose": {
      const speakers = (e.speaker_ids || []).map((id) => `<span class="speaker">${avatar(id, "tiny")}${esc(nameOf(id))}</span>`).join("");
      const fork = e.streaming || game.busy ? "" :
        `<button type="button" class="link-btn fork-btn" data-fork="${e.turn}" title="Copy the game as it stands after turn ${e.turn} into a new game">⑂ fork</button>`;
      return `<div class="msg prose ${e.streaming ? "streaming" : ""}"><div class="meta speakers">${speakers}${fork}</div>
        <div class="bubble">${md(e.text) || `<p class="muted">…</p>`}${e.streaming ? `<span class="caret">▍</span>` : ""}</div></div>`;
    }
    case "narration":  // 0.1.0 saves
      return `<div class="msg narration"><div class="bubble">${md(e.text)}</div></div>`;
    case "dialogue":  // 0.1.0 saves
      return `<div class="msg npc">${avatar(e.speaker_id)}<div class="npc-body">
        <div class="meta"><b>${esc(nameOf(e.speaker_id))}</b> ${e.mood ? `<span class="chip">${esc(e.mood)}</span>` : ""}</div>
        <div class="bubble" style="--h:${hue(e.speaker_id)}">${md(e.text)}</div></div></div>`;
    case "chapter":
      return `<div class="chapter-divider"><span>${esc(e.text)}</span></div>`;
    case "system":
      return `<div class="msg system">${nl(e.text)}</div>`;
    case "step":
      return renderStep(e);
  }
  return "";
}

function renderStep(e) {
  const s = e.step;
  const calls = s.calls.length ? `<h4>LLM calls</h4>${s.calls.map((c, i) => renderCall(c, `step-${e.id}-call-${i}`)).join("")}` : "";
  return `<details class="step ${s.status}" data-key="step-${e.id}">
    <summary><span class="dot ${s.status}">${esc(s.title || s.name)}</span>
      <span class="step-summary">${esc(s.summary)}</span>
      <span class="muted step-time">${s.seconds != null ? `${s.seconds}s` : "…"}</span></summary>
    <div class="step-body">${s.status === "running" ? `<span class="muted">running…</span>` : renderStepData(s)}${calls}</div>
  </details>`;
}

function scoreSum(sc) { return Object.values(sc || {}).reduce((a, b) => a + (Number(b) || 0), 0); }

function eventsTable(events) {
  if (!events || !events.length) return `<span class="muted">—</span>`;
  return `<table><tr><th>Event</th><th>Actors</th><th>Witnesses</th><th></th></tr>${events.map((ev) =>
    `<tr><td>${nl(ev.description)}</td><td>${names(ev.actor_ids)}</td><td>${names(ev.witness_ids)}</td><td>${ev.public ? `<span class="chip">public</span>` : `<span class="chip inferred">private</span>`}</td></tr>`).join("")}</table>`;
}

function beatSheet(b) {
  if (!b) return `<span class="muted">—</span>`;
  const moments = (b.moments || []).map((m) => `<tr><td>${m.who ? esc(nameOf(m.who)) : `<span class="muted">world</span>`}${m.tone ? `<br><span class="chip">${esc(m.tone)}</span>` : ""}</td>
    <td>${nl(m.does)}</td><td>${m.says ? nl(m.says) : ""}${m.key_phrase ? `<div class="quote">“${esc(m.key_phrase)}”</div>` : ""}</td></tr>`).join("");
  return kv([["Outcome", nl(b.outcome)]]) +
    (moments ? `<table><tr><th>Who</th><th>Does</th><th>Says (gist)</th></tr>${moments}</table>` : "") +
    kv([["May state", list(b.may_state)], ["Ends on", nl(b.closing_hook)], ["Length", `<span class="chip">${esc(b.length)}</span>`]]);
}

// a carried item: a string before 0.3.1, {name, concealed} since
const itemLabel = (i) => (typeof i === "string" ? i : `${i.name}${i.concealed ? " (hidden)" : ""}`);

function sceneUpdate(su) {
  const objects = (su.objects || []).length ? [`things here → ${su.objects.join("; ")}`] : [];
  return [su.location && `location → ${su.location}`, su.time && `time → ${su.time}`, su.atmosphere && `atmosphere → ${su.atmosphere}`,
    ...su.add_present_ids.map((i) => `+ ${nameOf(i)}`), ...su.remove_present_ids.map((i) => `− ${nameOf(i)}`), ...objects,
    ...(su.player_gains || []).map((o) => `+ carried: ${itemLabel(o)}`), ...(su.player_loses || []).map((o) => `− carried: ${o}`),
    ...(su.add_objects || []).map((o) => `+ ${o}`), ...(su.remove_objects || []).map((o) => `− ${o}`)].filter(Boolean);  // 0.2.0 saves
}

function deltas(d) {
  return `<h4>Accepted events</h4>${eventsTable(d.accepted_events)}
    <h4>Rejected</h4>${list(d.rejected.map((r) => `${nameOf(r.source)}: ${r.proposal} — ${r.reason}`))}` +
    kv([["Scene", list(sceneUpdate(d.scene_update))], ["Threads", list(d.thread_updates.map((t) => `${t.thread_id} → ${t.status} ${t.note}`))],
        ["Milestones", list(d.milestone_updates.map((m) => `${m.milestone_id} → ${m.status} ${m.note}`))],
        ["NPCs", list(d.npc_updates.map((u) => `${nameOf(u.character_id)}: ${u.mood}${u.stance_toward_player ? " — " + u.stance_toward_player : ""}`))],
        ["Scene closed", d.scene_closed ? nl(d.scene_summary) : ""]]);
}

function narrationPlan(d) {
  return `<h4>Beat sheet</h4>${beatSheet(d.beat_sheet)}
    <h4>NPC updates</h4>${list(d.npc_updates.map((u) => `${nameOf(u.character_id)}: ${u.mood} ${u.stance_toward_player ? "— " + u.stance_toward_player : ""}`))}`;
}

const STEP_RENDERERS = {
  seed(d) {
    const m = d.models;
    return kv([["Seed events", String(d.events.length)], ["Knowledge", Object.entries(d.knowledge).map(([k, v]) => `${esc(nameOf(k))}: ${v.length}`).join(" · ")],
      ["Models", m ? `planner: ${esc(m.planner.model)} · writer: ${esc(m.writer.model)}` : undefined]]);
  },
  opening(d) { return d.beat_sheet ? narrationPlan(d) : `<h4>NPC updates</h4>${list(d.npc_updates.map((u) => `${nameOf(u.character_id)}: ${u.mood}`))}`; },
  chapter_opening: narrationPlan,
  epilogue: narrationPlan,
  arc_planner(d) {
    return kv([["Title", esc(d.title)], ["Previous chapter", nl(d.previous_summary)], ["Time skip", nl(d.time_skip)],
      ["Opens at", nl(`${d.scene.location} — ${d.scene.time}`)], ["Scene goal", nl(d.scene.scene_goal)],
      ["Premise", nl(d.arc.premise)], ["Central question", nl(d.arc.central_question)],
      ["Carried over", (d.carried_over || []).length ? list(d.carried_over) : undefined],
      ["Dropped", (d.dropped || []).length ? list(d.dropped) : undefined],
      ["New threads", list(d.new_threads.map((t) => `${t.id}: ${t.title} — ${t.stakes}`))],
      ["Milestones", list(d.arc.milestones.map((m) => `${m.id}: ${m.title}`))],
      ["Endings", list(d.arc.possible_endings.map((e) => e.title))]]);
  },
  interpreter(d) {
    return kv([
      ["Summary", nl(d.summary)], ["Speech", nl(d.speech)], ["Actions", list(d.physical_actions)],
      ["NPCs perceive", nl(d.observable_by_npcs)], ...(d.private_speech ? [[`Privately, to ${(d.private_to_ids || []).map(nameOf).join(", ")}`, nl(d.private_speech)]] : []), ["Addressed", names(d.addressed_character_ids)], ["Targets", names(d.target_ids)],
      ["Materiality", `<span class="chip">${esc(d.materiality)}</span>${d.leaves_scene ? ` <span class="chip">leaves scene</span>` : ""}`],
      ["OOC", d.ooc_request && d.ooc_request !== "none" ? `<span class="chip">${esc(d.ooc_request)}</span> ${nl(d.ooc_note)}` : nl(d.ooc_note)],
    ]) + `<h4>Attempted world changes</h4>` + (d.proposed_events.length ? `<table>${d.proposed_events.map((p) =>
      `<tr><td>${nl(p.description)}</td><td><span class="chip feas-${esc(p.feasibility)}">${esc(p.feasibility)}</span></td><td>${nl(p.reason)}</td></tr>`).join("")}</table>` : `<span class="muted">—</span>`);
  },
  director(d) {
    if (!d.candidates) return d.pacing ? `<pre>${esc(d.pacing)}</pre>` : "";
    const rows = d.candidates.map((c, i) => `<tr class="${i === d.chosen_index ? "chosen" : ""}">
      <td>${i === d.chosen_index ? "▶ " : ""}<span class="chip">${esc(c.kind)}</span>${c.pressure ? ` <span class="chip pressure-${esc(c.pressure)}">${esc(c.pressure)}</span>` : ""} ${nl(c.description)}<br><span class="muted">${nl(c.rationale)}</span></td>
      <td>${esc(c.thread_id)}${c.surprise_id ? ` / ${esc(c.surprise_id)}` : ""}</td>
      <td>${Object.entries(c.scores).map(([k, v]) => `${esc(k.replace("_", " "))} ${v}`).join("<br>")}</td><td><b>${scoreSum(c.scores)}</b></td></tr>`).join("");
    return kv([["Called because", esc(d.reason)], ["Scene goal", nl(d.scene_goal)], ["Finale ending", d.finale_ending ? nl(d.finale_ending) : undefined],
               ["Pacing", d.pacing ? `<pre>${esc(d.pacing)}</pre>` : undefined]]) +
      `<h4>Candidate beats</h4><table><tr><th>Beat</th><th>Thread</th><th>Scores</th><th>Σ</th></tr>${rows}</table>
      <h4>Private directions</h4>${list(d.actor_directions.map((a) => `${nameOf(a.character_id)}: ${a.note}`))}` +
      kv([["Enter", names(d.enter_character_ids)], ["Exit", names(d.exit_character_ids)], ["Urgent", names(d.urgent_character_ids)],
          ["Milestones", list(d.milestone_updates.map((m) => `${m.milestone_id} → ${m.status} ${m.note}`))],
          ["New threads", (d.new_threads || []).length ? list(d.new_threads.map((t) => `${t.title} — ${t.stakes}`)) : undefined],
          ["Arc revision", d.arc_revision_reason ? `${nl(d.arc_revision_reason)}${list(d.new_milestones.map((m) => `${m.id}: ${m.title}`))}` : ""]]);
  },
  scheduler(d) {
    return `<table><tr><th>Character</th><th>Score</th><th>Breakdown</th></tr>${d.scores.map((s) =>
      `<tr class="${d.picked.includes(s.id) ? "chosen" : ""}"><td>${d.picked.includes(s.id) ? "▶ " : ""}${esc(s.name)}</td><td><b>${s.score}</b></td>
        <td>${Object.entries(s.parts).map(([k, v]) => `${esc(k)} +${v}`).join(", ")}</td></tr>`).join("")}</table>
      <p class="muted">Threshold ${d.threshold}, at most ${d.max_actors} actors.</p>`;
  },
  actor(d) {
    return kv([
      ["Perceived", nl(d.perception)], ["Inner thought", `<span class="secret">${nl(d.inner_thought)}</span>`], ["Intent", nl(d.intent)],
      ["Wants to say", nl(d.speech_intent)], ["Key phrase", d.key_phrase ? `<div class="quote">“${esc(d.key_phrase)}”</div>` : ""],
      ["Dialogue", d.dialogue ? `<div class="quote">${nl(d.dialogue)}</div>` : undefined],  // 0.1.0 saves
      ["Action", nl(d.action)],
      ["Attempts", list(d.proposed_events)], ["Reveals", list(d.reveals.map((r) => `${r.fact} → ${(r.recipient_ids || []).map(nameOf).join(", ")}`))],
      ["Mood", esc(d.mood)],
    ]);
  },
  adjudicator(d) {
    return kv([["Beat status", `<span class="chip st-${esc(d.beat_status)}">${esc(d.beat_status)}</span>`
                 + (d.story_moved === undefined ? "" : d.story_moved ? ` <span class="chip">story moved</span>` : ` <span class="chip inferred">idle turn</span>`)],
               ["Turn summary", nl(d.turn_summary)]]) +
      `<h4>Beat sheet (for the writer)</h4>${beatSheet(d.beat_sheet)}` + deltas(d);
  },
  gm(d) {  // 0.1.0 saves
    return deltas(d);
  },
  writer(d) {
    return kv([["Model", esc(d.model)], ["Purpose", esc(d.purpose)],
               ["Rewrite notes", d.correction ? `<div class="warn">${esc(d.correction)}</div>` : undefined],
               ["Retried because", d.retry_reason ? esc(d.retry_reason) : undefined],  // early 0.2.0 saves
               ["Warnings", d.warnings && d.warnings.length ? list(d.warnings) : undefined]]) +
      `<details data-key="writer-sheet"><summary class="muted">beat sheet it was given</summary>${beatSheet(d.beat_sheet)}</details>`;
  },
  continuity(d) {
    const issues = (d.issues || []).map((i) => `<tr><td><span class="chip">${esc(i.kind)}</span></td>
      <td><div class="quote">${esc(i.quote)}</div>${nl(i.problem)}</td><td>${nl(i.fix)}</td></tr>`).join("");
    return kv([["Verdict", `<span class="chip verdict-${esc(d.verdict)}">${esc(d.verdict)}</span>${d.rewrite ? " → rewrite requested" : ""}${d.final ? " (final check)" : ""}`],
               ["Planner editor", d.llm ? "on" : `<span class="muted">off (TAVERN_CONTINUITY_CHECK=0)</span>`],
               ["Deterministic checks", (d.checks || []).length ? list(d.checks) : `<span class="muted">passed</span>`],
               ["Keyword suspects", (d.suspects || []).length ? list(d.suspects.map((s) => `…${s}… (judged by the editor)`)) : undefined]]) +
      (issues ? `<table><tr><th>Kind</th><th>Where / problem</th><th>Fix for the writer</th></tr>${issues}</table>` : `<p class="muted">No continuity issues.</p>`) +
      (d.notes ? `<h4>Notes sent to the writer</h4><div class="warn">${esc(d.notes)}</div>` : "");
  },
  commit(d) {
    return kv([["Ledger", list(d.events)], ["Reveals", list(d.reveals)], ["Scene", list(d.scene)], ["Threads", list(d.threads)],
               ["Milestones", list(d.milestones)], ["Planned exits", d.planned_exits ? list(d.planned_exits) : undefined], ["Beat", d.beat ? esc(d.beat) : undefined], ["Scene closed", nl(d.scene_closed)],
               ["Arc", d.arc ? `<b>${esc(d.arc)}</b>` : undefined]]);
  },
  validate(d) {
    return d.warnings.length ? d.warnings.map((w) => `<div class="warn">${esc(w)}</div>`).join("") : `<span class="muted">No issues found.</span>`;
  },
};

function renderStepData(s) {
  const r = STEP_RENDERERS[s.name.startsWith("actor:") ? "actor" : s.name];
  if (s.status === "error") return `<div class="error-box">${esc(s.summary)}</div>`;
  if (s.status === "skipped") return `<span class="muted">${esc(s.summary)}</span>` + (r && s.data && Object.keys(s.data).length ? r(s.data) : "");
  try { return r ? r(s.data) : `<pre>${esc(JSON.stringify(s.data, null, 2))}</pre>`; }
  catch (err) { return `<pre>${esc(JSON.stringify(s.data, null, 2))}</pre>`; }
}

// The opening failed (e.g. bad credentials) or never finished: nothing can be played until it is written.
function openingMissing() {
  const w = game.world;
  return !!w && w.turn < 1 && (w.chapter || 1) === 1 &&
    !game.entries.some((e) => (e.kind === "prose" || e.kind === "narration") && e.text && !e.streaming);
}

function swipeBar() {
  // Swipes: alternative outcomes of the latest turn (each a full re-run of the turn from its pre-turn state).
  const w = game.world;
  if (w && !game.busy && openingMissing()) {
    return `<div class="swipe-bar"><button type="button" class="link-btn" data-retry-start title="Start the story over and write its opening again (e.g. after fixing the model settings)">↻ Retry the opening</button></div>`;
  }
  if (!w || game.busy || w.turn < 1) return "";
  const n = w.swipe_count || 1, i = w.swipe_index || 0;
  const arrows = n > 1 ? `<button type="button" class="link-btn" data-swipe="${i - 1}" ${i <= 0 ? "disabled" : ""} title="previous variant">‹</button>
      <span class="muted">${i + 1}/${n}</span>
      <button type="button" class="link-btn" data-swipe="${i + 1}" ${i >= n - 1 ? "disabled" : ""} title="next variant">›</button>` : "";
  return `<div class="swipe-bar">${arrows}
    <button type="button" class="link-btn" data-reroll title="Run turn ${w.turn} again from scratch: new NPC reactions and outcomes. The current outcome stays available as a variant.">↻ reroll turn ${w.turn}</button></div>`;
}

function renderChat() {
  const chat = $("#chat");
  const nearBottom = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 160;
  const streaming = game.entries.some((e) => e.streaming);
  renderPreservingOpen(chat, game.entries.map(renderEntry).join("") + swipeBar() +
    (game.busy && !streaming ? `<div class="msg system typing">${esc(game.currentStep || "working")}…</div>` : ""));
  if (nearBottom) chat.scrollTop = chat.scrollHeight;
}

// --- state panel ----------------------------------------------------------------------

function statusChip(status) { return `<span class="chip st-${esc(status)}">${esc(status)}</span>`; }

function recentBeats(w) {
  // kind/pressure of the last beats; saves from before 0.3.0 have kinds without pressures (aligned from the end)
  const kinds = (w.beat_history || []).slice(-6);
  const press = (w.pressure_history || []).slice(-kinds.length);
  const off = kinds.length - press.length;
  return chips(kinds.map((k, i) => (i >= off ? `${k}/${press[i - off]}` : k)));
}

const PANEL_RENDERERS = {
  scene(w) {
    const sc = w.scene;
    const summaries = Object.entries(w.turn_summaries || {}).filter(([t]) => Number(t) > (w.scene_start_turn || 0))
      .map(([t, s]) => `turn ${t}: ${s}`);
    const beat = w.current_beat;
    return `<div class="box">${kv([["Location", nl(sc.location)], ["Time", nl(sc.time)], ["Atmosphere", nl(sc.atmosphere)],
      ["Present", names(sc.present_character_ids)], ["Here", chips(sc.notable_objects)],
      [`${esc(w.player.name)} carries`, chips((w.inventory || []).map(itemLabel))],
      ["Scene goal", `<span class="secret">${nl(sc.scene_goal)}</span>`],
      ["Current beat", beat ? `<span class="chip">${esc(beat.kind)}</span>${beat.pressure ? ` <span class="chip pressure-${esc(beat.pressure)}">${esc(beat.pressure)}</span>` : ""} ${statusChip(w.beat_status || "in_progress")} ${nl(beat.description)}` : ""],
      ["OOC wishes", (w.ooc_notes || []).length ? list(w.ooc_notes) : undefined]])}</div>
      <div class="box"><h3>This scene</h3>${list(summaries)}</div>
      <div class="box"><h3>Earlier scenes</h3>${list(w.scene_summaries.map((s, i) => `Scene ${i + 1}: ${s}`))}</div>
      ${(w.avoid_phrases || []).length ? `<div class="box"><h3>Writer: avoid repeating</h3>${chips(w.avoid_phrases)}</div>` : ""}`;
  },
  cast(w) {
    const present = new Set(w.scene.present_character_ids);
    return chars().map((c) => {
      const rt = w.npc_state[c.id] || {};
      return `<details class="box" data-key="cast-${esc(c.id)}" open><summary><b>${esc(c.name)}</b> ${present.has(c.id) ? `<span class="chip">present</span>` : `<span class="chip inferred">away</span>`}
        ${rt.mood ? `<span class="chip">${esc(rt.mood)}</span>` : ""}</summary>
        ${kv([["Intent", nl(rt.current_intent)], ["Toward player", nl(rt.stance_toward_player)],
              ["Direction", `<span class="secret">${nl(w.actor_directions[c.id] || "")}</span>`],
              ["Last spoke", rt.last_spoke_turn >= 0 ? `turn ${rt.last_spoke_turn}` : "never"],
              ["Knows", `${(w.knowledge[c.id] || []).length} events`]])}
        <details data-key="cast-${esc(c.id)}-private"><summary class="muted">goals & secrets</summary>
          <h4>Goals</h4>${list([...c.goals.immediate, ...c.goals.long_term])}<h4 class="secret">Secrets</h4>${list(c.secrets)}</details>
      </details>`;
    }).join("");
  },
  knowledge(w) {
    const who = [...chars().map((c) => c.id), "player"];
    return `<p class="muted">Who knows which ledger event first-hand (witnessed, or told via a reveal).</p>
      <div class="matrix-wrap"><table class="matrix"><tr><th>Event</th>${who.map((id) => `<th title="${esc(nameOf(id))}">${esc(nameOf(id).split(" ")[0])}</th>`).join("")}</tr>
      ${w.ledger.map((e) => `<tr><td><span class="muted">${esc(e.id)}</span> ${esc(e.description)}</td>${who.map((id) =>
        `<td class="cell">${(w.knowledge[id] || []).includes(e.id) ? "●" : ""}</td>`).join("")}</tr>`).join("")}</table></div>`;
  },
  arc(w) {
    const a = w.arc;
    const threads = (w.threads && w.threads.length ? w.threads : game.base.threads) || [];
    const stalled = w.turn - (w.last_advance_turn || 0);
    return `<div class="box">${kv([["Chapter", `${w.chapter || 1}${w.chapter_title ? ` · ${esc(w.chapter_title)}` : ""}`],
        ["Arc state", statusChip(w.arc_state || "active") + (w.finale_ending ? ` → ${esc(w.finale_ending)}` : "")],
        ["Premise", nl(a.premise)], ["Central question", nl(a.central_question)],
        ["Pacing", `${w.turn - (w.scene_start_turn || 0)} turns in scene · ${stalled} since anything consequential · ${w.turn - (w.last_arc_turn || 0)} since the arc moved`],
        ["Recent beats", recentBeats(w)]])}</div>
      <h3>Milestones</h3>${a.milestones.map((m) => `<div class="milestone box">${statusChip(w.milestone_status[m.id] || "pending")} <b>${esc(m.id)} · ${esc(m.title)}</b>
        <div class="muted">${nl(m.completion_condition)}</div></div>`).join("")}
      <h3>Possible endings</h3>${list(a.possible_endings.map((e) => `${e.title}: ${e.conditions}`))}
      <h3>Threads</h3>${threads.map((t) => `<div class="box">${statusChip(w.thread_status[t.id] || "open")} <b>${esc(t.id)} · ${esc(t.title)}</b>
        <div class="muted">${nl(t.stakes)}</div></div>`).join("")}
      <h3>Revisions</h3>${list(w.arc_revisions.map((r) => `turn ${r.turn}: ${r.reason} (replaced ${r.replaced_milestones.join(", ") || "—"})`))}
      ${(w.chapters || []).length ? `<h3>Earlier chapters</h3>${(w.chapters).map((c) => `<div class="box"><b>Chapter ${c.number}${c.title ? ` · ${esc(c.title)}` : ""}</b>
        ${c.ending ? `<div>Ending: ${esc(c.ending)}</div>` : ""}<div class="muted">${nl(c.summary)}</div></div>`).join("")}` : ""}`;
  },
  ledger(w) {
    return `<table><tr><th>ID</th><th>Event</th><th>Source</th><th>Witnesses</th></tr>${[...w.ledger].reverse().map((e) =>
      `<tr><td>${esc(e.id)}</td><td>${nl(e.description)}</td><td><span class="chip">${esc(e.source)}</span></td><td>${names(e.witness_ids)}</td></tr>`).join("")}</table>`;
  },
  json(w) {
    return `<pre>${esc(JSON.stringify(w, null, 2))}</pre>`;
  },
};

function renderPanel() {
  $("#state-tabs").innerHTML = PANELS.map(([k, label]) => `<button data-panel="${k}" class="${game.panel === k ? "active" : ""}">${label}</button>`).join("");
  if (!game.world || !game.base) return;
  renderPreservingOpen($("#state-view"), PANEL_RENDERERS[game.panel](game.world));
}

// A model chip; ⚠ when the server's context is below what the engine's prompts need (it would cut them silently).
function modelChip(m, cls, role, icon = "", status = null) {
  const ctx = m.context
    ? `context ${m.context.toLocaleString()} tokens (${m.context_source})`
    : "context size unknown (the server does not report it; set context = N in models.toml)";
  const low = m.context_low
    ? `
⚠ below the recommended ${m.recommended_context.toLocaleString()}: prompts get cut or rejected`
    : "";
  return `<span class="chip ${cls}${m.context_low ? " ctx-low" : ""}" title="${esc(role)} (${esc(m.source)})
${esc(ctx)}${esc(low)}">${statusDot(status)}${icon}${esc(m.model)}${m.context_low ? ` ⚠ ${Math.round(m.context / 1024)}k ctx` : ""}</span>`;
}

function renderHeader() {
  const w = game.world;
  if (!w) return;
  $("#game-title").textContent = w.title;
  document.title = `${w.title} — Agentic Tavern`;
  $("#game-meta").textContent = `chapter ${w.chapter || 1} · turn ${w.turn} · scene ${w.scene_index + 1} · ${w.scene.location}`;
  if (game.models) {
    const m = game.models;
    const st = game.status || {};
    $("#models").innerHTML = m.single_model
      ? modelChip(m.planner, "", "planner and writer are the same model", "", st.planner)
      : modelChip(m.planner, "role-planner", "planner", "🧭 ", st.planner) + modelChip(m.writer, "role-writer", "writer", "✒ ", st.writer);
  }
  const img = $("#game-avatar");
  if (img.hidden) { img.src = `/api/cards/${encodeURIComponent(w.card_id)}/avatar`; img.hidden = false; }
  $("#busy").hidden = !game.busy;
  $("#busy").textContent = game.busy ? `⏳ ${game.currentStep || "working"}…` : "";
  const state = w.arc_state || "active";
  const choosing = state === "awaiting_choice" && !game.busy;
  $("#choice").hidden = !(choosing || state === "ended");
  $("#choice").innerHTML = state === "ended"
    ? `<span>The story has ended. Undo to step back into it.</span>`
    : `<span><b>Chapter ${w.chapter || 1} is complete.</b> How should the story go on?</span>
       <button type="button" data-choice="end" class="secondary">Epilogue &amp; end</button>
       <button type="button" data-choice="continue">Continue story</button>`;
  const locked = game.busy || state === "awaiting_choice" || state === "ended";
  $("#send").disabled = locked || openingMissing();
  $("#input").disabled = state === "awaiting_choice" || state === "ended";
  $("#undo").disabled = game.busy || w.turn < 1;
  $("#fork").disabled = game.busy;
}

function render() { renderHeader(); renderChat(); renderPanel(); }

// --- polling / actions --------------------------------------------------------------------

async function poll() {
  clearTimeout(game.timer);
  try {
    const r = await api(`/api/games/${encodeURIComponent(game.id)}?since=${game.seq}&epoch=${game.epoch}`);
    if (r.full) { game.entries = r.entries; game.base = r.base; }
    else {
      for (const e of r.entries) {
        const i = game.entries.findIndex((x) => x.id === e.id);
        if (i >= 0) game.entries[i] = e; else game.entries.push(e);
      }
      game.entries.sort((a, b) => a.id - b.id);
    }
    const changed = r.full || r.entries.length || r.busy !== game.busy || r.current_step !== game.currentStep;
    if (game.busy && !r.busy && r.entries.some((e) => e.kind === "system" && /failed/i.test(e.text || ""))) refreshModelStatus();
    Object.assign(game, { seq: r.seq, epoch: r.epoch, world: r.world, models: r.models, busy: r.busy, currentStep: r.current_step });
    if (changed) render();
  } catch (err) {
    $("#busy").hidden = false;
    $("#busy").textContent = `⚠ ${err.message}`;
  }
  const streaming = game.entries.some((e) => e.streaming);
  game.timer = setTimeout(poll, streaming ? 500 : game.busy ? 1000 : 5000);
}

async function send(ev) {
  ev?.preventDefault();
  const text = $("#input").value.trim();
  if (!text || game.busy) return;
  try {
    await postJSON(`/api/games/${encodeURIComponent(game.id)}/turn`, { text });
    $("#input").value = "";
    game.busy = true;
    renderHeader();
  } catch (err) {
    alertInline(err.message);
  }
  poll();
}

async function choose(choice) {
  if (game.busy) return;
  try {
    await postJSON(`/api/games/${encodeURIComponent(game.id)}/chapter`, { choice });
    game.busy = true;
    renderHeader();
  } catch (err) {
    alertInline(err.message);
  }
  poll();
}

async function undo() {
  if (game.busy) return;
  try {
    await postJSON(`/api/games/${encodeURIComponent(game.id)}/undo`);
  } catch (err) {
    alertInline(err.message);
  }
  poll();
}

async function reroll() {
  if (game.busy) return;
  try {
    await postJSON(`/api/games/${encodeURIComponent(game.id)}/reroll`);
    game.busy = true;
    renderHeader();
  } catch (err) {
    alertInline(err.message);
  }
  poll();
}

async function retryStart() {
  if (game.busy) return;
  try {
    await postJSON(`/api/games/${encodeURIComponent(game.id)}/retry-start`);
    game.busy = true;
    renderHeader();
  } catch (err) {
    alertInline(err.message);
  }
  poll();
}

async function swipe(index) {
  if (game.busy) return;
  try {
    await postJSON(`/api/games/${encodeURIComponent(game.id)}/swipe`, { index });
  } catch (err) {
    alertInline(err.message);
  }
  poll();
}

async function fork(turn) {
  if (game.busy) return;
  // open the tab synchronously (popup blockers allow it inside the click), then point it at the fork
  const tab = window.open("about:blank", "_blank");
  try {
    const r = await postJSON(`/api/games/${encodeURIComponent(game.id)}/fork`, turn == null ? {} : { turn });
    const url = `/play?game=${encodeURIComponent(r.game_id)}`;
    if (tab) tab.location.href = url; else window.location.href = url;
  } catch (err) {
    if (tab) tab.close();
    alertInline(err.message);
  }
}

function alertInline(message) {
  refreshModelStatus();
  game.entries.push({ id: 1e9 + game.entries.length, kind: "system", text: message, turn: 0 });
  renderChat();
}

function applyInternals() {
  const show = $("#show-internals").checked;
  $("#chat").classList.toggle("hide-internals", !show);
  storageSet(INTERNALS_KEY, show);
}

// --- init ----------------------------------------------------------------------------------

document.addEventListener("click", (ev) => {
  const p = ev.target.closest("[data-panel]");
  if (p) { game.panel = p.dataset.panel; storageSet(PANEL_KEY, game.panel); renderPanel(); }
  const c = ev.target.closest("[data-choice]");
  if (c) choose(c.dataset.choice);
  const s = ev.target.closest("[data-swipe]");
  if (s && !s.disabled) swipe(Number(s.dataset.swipe));
  if (ev.target.closest("[data-reroll]")) reroll();
  if (ev.target.closest("[data-retry-start]")) retryStart();
  const f = ev.target.closest("[data-fork]");
  if (f) fork(f.dataset.fork === "" ? null : Number(f.dataset.fork));
});
$("#composer").addEventListener("submit", send);
$("#input").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); send(); }
});
$("#undo").addEventListener("click", undo);
$("#show-internals").checked = storageGet(INTERNALS_KEY, true);
$("#show-internals").addEventListener("change", applyInternals);
applyInternals();

const refreshModelStatus = watchModelStatus((d) => {
  game.status = d.error ? { planner: { status: "error", message: d.error }, writer: { status: "error", message: d.error } } : d.roles;
  renderHeader();
});

if (!game.id) {
  $("#game-title").textContent = "No game selected";
  $("#chat").innerHTML = `<div class="empty">Start a game from the <a href="/">inspector</a> (▶ Play on a card's Overview).</div>`;
} else {
  poll();
}
