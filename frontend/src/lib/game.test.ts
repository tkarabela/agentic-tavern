import { expect, test } from "vitest";

import type { EntryView, GameView } from "@/api/types";

import { mergeEntries, recentBeats, sceneUpdateLines } from "./game";

const entry = (id: number, text = ""): EntryView => ({
  id,
  seq: id,
  turn: 1,
  kind: "prose",
  text,
  speaker_ids: [],
  streaming: false,
  step: null,
});
const view = (full: boolean, entries: EntryView[]) => ({ full, entries }) as GameView;

test("a delta replaces entries by id and keeps them in order; a full view replaces all", () => {
  const current = [entry(1, "a"), entry(3, "c")];
  expect(mergeEntries(current, view(false, [entry(2, "b"), entry(3, "c2")])).map((e) => e.text)).toEqual([
    "a",
    "b",
    "c2",
  ]);
  expect(mergeEntries(current, view(false, []))).toBe(current);
  expect(mergeEntries(current, view(true, [entry(9)])).map((e) => e.id)).toEqual([9]);
});

test("recent beats pair kinds with pressures from the end (older saves have fewer pressures)", () => {
  expect(recentBeats(["advance", "surprise", "breather"], ["high", "low"])).toEqual([
    "advance",
    "surprise/high",
    "breather/low",
  ]);
  expect(recentBeats(["a", "b", "c"], ["x", "y", "z"], 2)).toEqual(["b/y", "c/z"]);
});

test("scene update lines", () => {
  const lines = sceneUpdateLines(
    {
      place_id: "",
      location: "the docks",
      inside: "p1",
      elapsed: "until",
      until: "dawn",
      atmosphere: "",
      add_present_ids: ["lucy"],
      remove_present_ids: [],
      objects: [],
      ways: [{ to: "p1", state: "blocked", how: "the gate" }],
      player_gains: [
        { id: "", name: "a shard", state: "", concealed: true, assumed: false },
        { id: "i2", name: "a phone", state: "in hand", concealed: false, assumed: false },
      ],
      player_loses: ["i1"],
    },
    (id) => id.toUpperCase(),
  );
  expect(lines).toEqual([
    "location → the docks",
    "inside → p1",
    "elapsed → until (until dawn)",
    "+ LUCY",
    "way → p1 (blocked, the gate)",
    "+ carried: a shard (hidden)",
    "~ carried: [i2] a phone (in hand)",
    "− carried: i1",
  ]);
  // a record from before TASK-042: the adjudicator's own time
  const old = { ...emptyUpdate(), time: "Dawn" } as Parameters<typeof sceneUpdateLines>[0];
  expect(sceneUpdateLines(old, (id) => id)).toEqual(["elapsed → moments", "time → Dawn"]);
});

const emptyUpdate = (): Parameters<typeof sceneUpdateLines>[0] => ({
  place_id: "",
  location: "",
  inside: "",
  elapsed: "moments",
  until: "",
  atmosphere: "",
  add_present_ids: [],
  remove_present_ids: [],
  objects: [],
  ways: [],
  player_gains: [],
  player_loses: [],
});
