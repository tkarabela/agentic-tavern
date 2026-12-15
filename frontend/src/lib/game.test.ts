import { expect, test } from "vitest";

import type { Entity, EntryView, GameView } from "@/api/types";

import {
  clockDigits,
  mergeEntries,
  placeChain,
  placeTree,
  recentBeats,
  sceneUpdateLines,
  span,
} from "./game";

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
      on_line: [{ character_id: "kiwi", how: "on the phone" }],
      objects: [],
      ways: [{ to: "p1", state: "blocked", how: "the gate" }],
      player_gains: [
        { id: "", name: "a shard", state: "", concealed: true, assumed: false },
        { id: "i2", name: "a phone", state: "in hand", concealed: false, assumed: false },
      ],
      player_loses: ["i1"],
      time_changes: [
        { id: "i3", now: "", reason: "dropped to climb out", to: "" },
        { id: "i4", now: "a cold kettle", reason: "four hours", to: "" },
      ],
    },
    (id) => id.toUpperCase(),
  );
  expect(lines).toEqual([
    "location → the docks",
    "inside → p1",
    "elapsed → until (until dawn)",
    "+ LUCY",
    "~ on the line: KIWI (on the phone)",
    "way → p1 (blocked, the gate)",
    "+ carried: a shard (hidden)",
    "~ carried: [i2] a phone (in hand)",
    "− carried: i1",
    "by time: [i3] gone (dropped to climb out)",
    "by time: [i4] a cold kettle (four hours)",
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
  on_line: [],
  objects: [],
  ways: [],
  player_gains: [],
  player_loses: [],
  time_changes: [],
});

test("places as a tree by parent, the chain of a place, clock minutes and spans (TASK-051)", () => {
  const e = (id: string, parent_id = "") =>
    ({ id, kind: "place", name: id.toUpperCase(), parent_id }) as Entity;
  const ents = [e("p3", "p1"), e("p1"), e("p2", "p9"), e("p4", "p3"), { ...e("i1"), kind: "item" } as Entity];
  expect(placeTree(ents).map((n) => `${n.place.id}:${String(n.depth)}`)).toEqual([
    "p1:0",
    "p3:1",
    "p4:2",
    "p2:0",
  ]);
  expect(placeChain(ents, "p4").map((p) => p.id)).toEqual(["p1", "p3"]);
  expect([clockDigits(0), clockDigits(14 * 60 + 5), clockDigits(1440 + 61)]).toEqual([
    "00:00",
    "14:05",
    "01:01",
  ]);
  expect([span(45), span(125), span(120), span(1440 + 180)]).toEqual([
    "45 min",
    "2 h 5 min",
    "2 h",
    "1 d 3 h",
  ]);
});
