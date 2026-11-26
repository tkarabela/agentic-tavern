// Pure helpers for the game view.
import type { CarriedItem, EntryView, GameView, SceneUpdate } from "@/api/types";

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
    su.objects.length ? `things here → ${su.objects.join("; ")}` : "",
    ...su.ways.map((w) => `way → ${w.to} (${w.state}${w.how ? `, ${w.how}` : ""})`),
    ...su.player_gains.map((o) => (o.id ? `~ carried: [${o.id}] ` : "+ carried: ") + itemLabel(o)),
    ...su.player_loses.map((o) => `− carried: ${o}`),
  ].filter(Boolean);
}

export const sum = (values: Record<string, number>): number =>
  Object.values(values).reduce((a, b) => a + b, 0);
