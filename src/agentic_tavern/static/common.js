"use strict";
// Helpers shared by the inspector (app.js) and the game view (play.js).

const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nl = (v) => esc(v).replace(/\n/g, "<br>");
const list = (items, cls = "plain") => (items && items.length) ? `<ul class="${cls}">${items.map((i) => `<li>${nl(i)}</li>`).join("")}</ul>` : `<span class="muted">—</span>`;
const chips = (items) => (items || []).filter((i) => i !== "" && i != null).map((i) => `<span class="chip">${esc(i)}</span>`).join("") || `<span class="muted">—</span>`;
const kv = (pairs) => `<dl class="kv">${pairs.filter(([, v]) => v !== undefined).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v || '<span class="muted">—</span>'}</dd>`).join("")}</dl>`;
// Minimal, safe Markdown for story text: escape first, then **bold**, *italic* / _italic_, "speech", paragraphs.
function md(v) {
  let s = esc(v).replace(/\r/g, "");
  s = s.replace(/\*\*(?=\S)([^*]*?\S)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*(?=\S)([^*\n]*?\S)\*(?![*\w])/g, "$1<em>$2</em>");
  s = s.replace(/(^|[^_\w])_(?=\S)([^_\n]*?\S)_(?![_\w])/g, "$1<em>$2</em>");
  s = s.replace(/&quot;(?:(?!&quot;|\n\n)[\s\S])*?&quot;|“[^”]*?”/g, (m) => `<span class="speech">${m}</span>`);
  return s.split(/\n{2,}/).filter((p) => p.trim()).map((p) => `<p>${p.trim().replace(/\n/g, "<br>")}</p>`).join("");
}
const knowledge = (items) => (items && items.length)
  ? `<ul class="plain">${items.map((k) => `<li>${nl(k.fact)} <span class="chip ${esc(k.provenance)}">${esc(k.provenance)}</span></li>`).join("")}</ul>`
  : `<span class="muted">—</span>`;

async function api(path, opts) {
  const res = await fetch(path, opts);
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json();
}

function postJSON(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });
}

function storageGet(key, fallback) {
  try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; }
}
function storageSet(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage unavailable */ }
}

// One LLM call, rendered like a Trace row. `key` keeps <details> open-state stable across re-renders.
function renderCall(t, key) {
  return `<details class="trace-row box ${t.ok ? "" : "fail"} ${t.cached ? "cached" : ""}" data-key="${esc(key)}">
    <summary><b>${esc(t.stage)}</b> · ${esc(t.label)} · attempt ${t.attempt} · ${t.ok ? "ok" : "FAILED"}${t.context_warning ? " · ⚠ prompt cut" : ""} · ${t.latency_s}s ·
      ${t.prompt_tokens ?? "?"}/${t.completion_tokens ?? "?"} tok${t.cached_tokens ? ` (${t.cached_tokens} cached)` : ""}${t.reasoning_tokens ? ` · ${t.reasoning_tokens} reasoning` : ""}${t.cached ? " · cached" : ""}
      ${t.model ? `<span class="chip role-${esc(t.role)}">${t.role ? esc(t.role) + ": " : ""}${esc(t.model)}${t.mode ? " · " + esc(t.mode) : ""}</span>` : ""}</summary>
    ${t.error ? `<div class="error-box">${esc(t.error)}</div>` : ""}
    ${t.context_warning ? `<div class="warn">⚠ ${esc(t.context_warning)}</div>` : ""}
    ${t.params && Object.keys(t.params).length ? `<div class="muted">params: <code>${esc(JSON.stringify(t.params))}</code></div>` : ""}
    ${t.messages.map((m, j) => `<details data-key="${esc(key)}-m${j}"><summary>${esc(m.role)} message (${m.content.length.toLocaleString()} chars)</summary><pre>${esc(m.content)}</pre></details>`).join("")}
    <details data-key="${esc(key)}-resp" open><summary>raw response</summary><pre>${esc(t.raw_response)}</pre></details>
  </details>`;
}

// Re-render a container while keeping which <details data-key> were open.
function renderPreservingOpen(container, html) {
  const open = new Set([...container.querySelectorAll("details[open][data-key]")].map((d) => d.dataset.key));
  const closed = new Set([...container.querySelectorAll("details[data-key]:not([open])")].map((d) => d.dataset.key));
  container.innerHTML = html;
  container.querySelectorAll("details[data-key]").forEach((d) => {
    if (open.has(d.dataset.key)) d.open = true;
    else if (closed.has(d.dataset.key)) d.open = false;
  });
}

// --- model online status (planner / writer) ----------------------------------------------
const STATUS_TEXT = { ok: "online", auth_error: "credentials rejected", unreachable: "unreachable", error: "error", unknown: "checking…" };

function statusDot(s) {
  const st = (s && s.status) || "unknown";
  const tip = `${STATUS_TEXT[st] || st}${s && s.message ? ": " + s.message : ""}`;
  return `<span class="status-dot ${esc(st)}" title="${esc(tip)}"></span>`;
}

// Check /api/models/status now and every minute; returns a function that forces a fresh check (after a failure).
function watchModelStatus(onUpdate, intervalMs = 60000) {
  const check = async (refresh) => {
    try { onUpdate(await api(`/api/models/status${refresh ? "?refresh=true" : ""}`)); }
    catch (e) { onUpdate({ error: e.message }); }
  };
  check(false);
  setInterval(() => check(false), intervalMs);
  return () => check(true);
}
