import { mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, expect, test } from "vitest";

import type { FactRecord, GameFacts } from "@/api/types";

import FactsView from "./FactsView.vue";

beforeEach(() => {
  setActivePinia(createPinia());
});

const fact = (id: string, text: string, extra: Partial<FactRecord> = {}): FactRecord => ({
  id,
  subject_id: "i9",
  subject_name: "",
  predicate: "held_by",
  object_id: "ana",
  value: "",
  text,
  valid_from: 1,
  valid_to: null,
  closed_by: "",
  event_id: "T1.1",
  kind: "established",
  speaker: "",
  provenance: "saw",
  ...extra,
});

const old = fact("F1.1", "the key held_by Ana", { valid_to: 2, closed_by: "F2.1" });
const moved = fact("F2.1", "the key held_by Bo", { valid_from: 2, event_id: "T2.1", object_id: "bo" });

const facts = {
  now: [{ fact: moved, holders: ["ana", "bo"] }],
  held: {
    ana: [
      { fact: old, status: "past", closed_by: moved },
      { fact: moved, status: "current", closed_by: null },
    ],
    cy: [{ fact: old, status: "outdated", closed_by: null }],
  },
  outdated: [{ fact: old, closed_by: moved, holders: ["cy"] }],
  refused: [
    { turn: 2, unit: "t2", raw: { predicate: "promise" }, reason: "predicate “promise” is not in the list" },
  ],
} as unknown as GameFacts;

test("what holds now, who holds an old version, and one character's facts with the stale ones marked (TASK-056)", async () => {
  const w = mount(FactsView, { props: { facts } });
  expect(w.text()).toContain("the key held_by Bo");
  expect(w.text()).toContain("Held in an old version");
  expect(w.text()).toContain("predicate “promise” is not in the list");
  await w.findAll("nav button")[2]?.trigger("click"); // cy
  expect(w.text()).toContain("outdated: it missed the change");
  expect(w.text()).not.toContain("Held in an old version");
  await w.findAll("nav button")[1]?.trigger("click"); // ana
  expect(w.text()).toContain("no longer holds (T2: the key held_by Bo)");
});

test("without facts the tab says how to get them", () => {
  const w = mount(FactsView, {
    props: { facts: { now: [], held: {}, outdated: [], refused: [] } as unknown as GameFacts },
  });
  expect(w.text()).toContain("[facts] enabled");
});
