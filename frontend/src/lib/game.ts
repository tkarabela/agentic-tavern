// Pure helpers for the game view.
import type { CarriedItem, Entity, EntryView, GameView, GameWorld, SceneUpdate } from "@/api/types";

/** A carried item as a label: "a phone (in hand) (hidden)". */
export const itemLabel = (i: CarriedItem): string =>
  `${i.name}${i.state ? ` (${i.state})` : ""}${i.concealed ? " (hidden)" : ""}`;

/** A stable hue (0-359) for a character id: their initial's avatar colour. */
export function hue(id: string): number {
  let h = 0;
  for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
}

/** The transcript after a poll: a full view replaces it, a delta's entries replace or extend it by id. */
export function mergeEntries(current: EntryView[], view: GameView): EntryView[] {
  if (view.full) return view.entries;
  if (!view.entries.length) return current;
  const byId = new Map(current.map((e) => [e.id, e]));
  for (const e of view.entries) byId.set(e.id, e);
  return [...byId.values()].sort((a, b) => a.id - b.id);
}

/** The kind/pressure of the last beats; saves from before 0.3.0 kept kinds without pressures (aligned from the end). */
export function recentBeats(kinds: string[], pressures: string[], n = 6): string[] {
  const last = kinds.slice(-n);
  const press = pressures.slice(-last.length);
  const off = last.length - press.length;
  return last.map((k, i) => (i >= off ? `${k}/${press[i - off] ?? ""}` : k));
}

/** An adjudicated scene update as readable lines ("location → the docks", "+ Lucy"). */
export function sceneUpdateLines(su: SceneUpdate, nameOf: (id: string) => string): string[] {
  return [
    su.place_id && `place → ${su.place_id}`,
    su.location && `location → ${su.location}`,
    su.inside && `inside → ${su.inside}`,
    `elapsed → ${su.elapsed}${su.until ? ` (until ${su.until})` : ""}`,
    // a record from before TASK-042 holds the adjudicator's own time
    "time" in su && typeof su.time === "string" && su.time ? `time → ${su.time}` : "",
    su.atmosphere && `atmosphere → ${su.atmosphere}`,
    ...su.add_present_ids.map((i) => `+ ${nameOf(i)}`),
    ...su.remove_present_ids.map((i) => `− ${nameOf(i)}`),
    // TASK-122: heard through a call or the comm, not here in body
    ...su.on_line.map((o) => `~ on the line: ${nameOf(o.character_id)} (${o.how})`),
    su.objects.length ? `things here → ${su.objects.join("; ")}` : "",
    ...su.ways.map((w) => `way → ${w.to} (${w.state}${w.how ? `, ${w.how}` : ""})`),
    ...su.player_gains.map((o) => (o.id ? `~ carried: [${o.id}] ` : "+ carried: ") + itemLabel(o)),
    ...su.player_loses.map((o) => `− carried: ${o}`),
    // TASK-040: what time or the player's action did to a thing (a save from before it loads with none)
    ...su.time_changes.map(
      (c) => `by time: [${c.id}] ${c.now || "gone"}${c.to ? ` → ${c.to}` : ""} (${c.reason})`,
    ),
  ].filter(Boolean);
}

export const sum = (values: Record<string, number>): number =>
  Object.values(values).reduce((a, b) => a + b, 0);

// --- TASK-051: the registry and the clock, for the panels ---

/** An entity's name by id, following a merge; the id itself when it is not in the registry. */
export function entityName(w: GameWorld, id: string): string {
  const cur = w.entity_merges[id] ?? id;
  return w.entities.find((e) => e.id === cur)?.name ?? id;
}

/** The places as a tree by `parent_id`, each with its depth, parents before their parts; a cycle or a missing
 * parent puts a place at the top. */
export function placeTree(entities: readonly Entity[]): { place: Entity; depth: number }[] {
  const places = entities.filter((e) => e.kind === "place");
  const ids = new Set(places.map((p) => p.id));
  const out: { place: Entity; depth: number }[] = [];
  const seen = new Set<string>();
  const visit = (p: Entity, depth: number): void => {
    if (seen.has(p.id)) return;
    seen.add(p.id);
    out.push({ place: p, depth });
    for (const q of places) if (q.parent_id === p.id) visit(q, depth + 1);
  };
  for (const p of places) if (!p.parent_id || !ids.has(p.parent_id) || p.parent_id === p.id) visit(p, 0);
  for (const p of places) visit(p, 0); // what a cycle left out
  return out;
}

/** The places ``pid`` is in, outermost first. */
export function placeChain(entities: readonly Entity[], pid: string): Entity[] {
  const out: Entity[] = [];
  let p = entities.find((e) => e.id === pid);
  while (p?.parent_id && !out.some((q) => q.id === p?.parent_id)) {
    const up = entities.find((e) => e.id === p?.parent_id);
    if (!up) break;
    out.unshift(up);
    p = up;
  }
  return out;
}

/** A clock minute as the time of day: "14:05" (the day is left out). */
export function clockDigits(minute: number): string {
  const m = ((minute % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

/** A span of minutes: "45 min", "2 h 5 min", "1 d 3 h". */
export function span(minutes: number): string {
  const d = Math.floor(minutes / 1440);
  const h = Math.floor((minutes % 1440) / 60);
  const m = minutes % 60;
  if (d) return `${String(d)} d${h ? ` ${String(h)} h` : ""}`;
  if (h) return `${String(h)} h${m ? ` ${String(m)} min` : ""}`;
  return `${String(m)} min`;
}

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
