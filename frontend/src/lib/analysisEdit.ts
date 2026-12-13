// TASK-117: what ingestion made of a card, edited on the card screen. Step 1 is the card alone (its analysis and the
// characters' records); step 2 is per player and opening (the player's integration, the opening scene, the threads,
// the arc and the seed events). The tabs edit a draft session state; what is sent is the step's part of it.
import { ApiError, errorMessage } from "@/api/client";
import type { AnalysisEdit, CharacterRecord, PreparedEdit, SessionState } from "@/api/types";

/** A stage's detail when its output was edited on the card screen (the server sets it on step 2). */
export const EDITED = "edited on the card screen";

/** Which step is edited: step 1 of the card, or step 2 for a player (by key) and an opening. */
export type EditTarget = { step: 1 } | { step: 2; playerKey: string; greeting: number };

/** A list of lines as the text box shows it: one per line. */
export const toLines = (items: readonly string[]): string => items.join("\n");

/** The lines of a text box, each trimmed, empty ones left out. */
export const fromLines = (text: string): string[] =>
  text
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l !== "");

/** The step's part of a session state: what a save sends. */
export function editPayload(s: SessionState, step: 1): AnalysisEdit;
export function editPayload(s: SessionState, step: 2): PreparedEdit;
export function editPayload(s: SessionState, step: 1 | 2): AnalysisEdit | PreparedEdit;
export function editPayload(s: SessionState, step: 1 | 2): AnalysisEdit | PreparedEdit {
  if (step === 1) {
    if (!s.analysis) throw new Error("the card has no analysis to edit");
    return { analysis: s.analysis, characters: s.characters };
  }
  if (!s.player_integration || !s.scene || !s.arc) throw new Error("the card is not prepared");
  return {
    player_integration: s.player_integration,
    scene: s.scene,
    threads: s.threads,
    arc: s.arc,
    events: s.events,
  };
}

const STEP_KEYS = {
  1: ["analysis", "characters"],
  2: ["player_integration", "scene", "threads", "arc", "events"],
} as const;

/** `s` with the step's part replaced by `parsed` (the JSON tab's text, parsed); an Error naming what is missing.
 * The fields inside are checked by the server when it is saved. */
export function withPayload(s: SessionState, step: 1 | 2, parsed: unknown): SessionState {
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("not a JSON object");
  const missing = STEP_KEYS[step].filter((k) => !(k in parsed));
  if (missing.length) throw new Error(`missing ${missing.join(", ")}`);
  const extra = Object.keys(parsed).filter((k) => !(STEP_KEYS[step] as readonly string[]).includes(k));
  if (extra.length) throw new Error(`not part of step ${String(step)}: ${extra.join(", ")}`);
  return { ...s, ...(parsed as Partial<SessionState>) };
}

/** What a refused save says: the problems ingestion's checks found, the fields that do not read as the models
 * (FastAPI's 422), or the error's message. */
export function problemsOf(e: unknown): string[] {
  if (e instanceof ApiError && e.body && typeof e.body === "object") {
    const body = e.body as { problems?: unknown; detail?: unknown };
    if (Array.isArray(body.problems)) return body.problems.map(String);
    if (Array.isArray(body.detail))
      return body.detail.map((d: { loc?: unknown[]; msg?: string }) => {
        const loc = (d.loc ?? []).filter((x) => x !== "body").join(" › ");
        return loc ? `${loc}: ${d.msg ?? ""}` : (d.msg ?? JSON.stringify(d));
      });
  }
  return [errorMessage(e)];
}

/** The next free id with `prefix` ("m" → m4 after m1..m3). */
export function nextId(prefix: string, ids: readonly string[]): string {
  let n = ids.length + 1;
  while (ids.includes(`${prefix}${String(n)}`)) n += 1;
  return `${prefix}${String(n)}`;
}

/** An id for a new character from its name, as ingestion makes them (lower case, `_` for spaces), not taken. */
export function characterId(name: string, taken: readonly string[]): string {
  const base =
    name
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, "_")
      .replace(/^_+|_+$/g, "") || "char";
  let id = base;
  for (let n = 2; taken.includes(id) || id === "player"; n++) id = `${base}_${String(n)}`;
  return id;
}

/** A new, empty character record of the card. */
export function newCharacter(
  cardId: string,
  taken: readonly string[],
  name = "New character",
): CharacterRecord {
  return {
    id: characterId(name, taken),
    name,
    source_card_id: cardId,
    role: "secondary",
    summary: "",
    appearance: "",
    traits: [],
    voice: { speech_patterns: [], vocabulary: "", sample_lines: [] },
    backstory: "",
    goals: { immediate: [], long_term: [] },
    fears: [],
    secrets: [],
    knowledge: [],
    knowledge_limits: [],
    relationships: [],
    boundaries: [],
    stance_toward_player: "",
    history_with_player: "",
    beliefs_about_player: [],
  };
}
