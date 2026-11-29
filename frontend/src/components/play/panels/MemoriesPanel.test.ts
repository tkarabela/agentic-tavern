import { mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, expect, test } from "vitest";

import type { GameWorld } from "@/api/types";

import MemoriesPanel from "./MemoriesPanel.vue";

beforeEach(() => {
  setActivePinia(createPinia());
});

const memory = (character_id: string, text: string, extra = {}) => ({
  id: `M0.${character_id}.1`,
  character_id,
  scene: 0,
  turn: 3,
  text,
  importance: 7,
  source_event_ids: ["T2.1"],
  about: [],
  claim_by: "",
  ...extra,
});

const world = {
  ledger: [{ id: "T2.1", description: "Ana promises the key by dawn" }],
  memories: [memory("ana", "Ana promised the key by dawn."), memory("bo", "Bo saw the promise.")],
  dropped_memories: [
    {
      character_id: "ana",
      scene: 0,
      turn: 3,
      text: "Ana knows the code 4471.",
      source_event_ids: ["T2.1"],
      reasons: ["“4471” occurs only in events the character does not know (T2.2): leave it out"],
    },
  ],
} as unknown as GameWorld;

test("one character's memories show with their sources, and the dropped ones with why (TASK-055)", async () => {
  const w = mount(MemoriesPanel, { props: { world } });
  expect(w.text()).toContain("Ana promised the key by dawn.");
  expect(w.text()).toContain("T2.1 Ana promises the key by dawn");
  expect(w.text()).not.toContain("Bo saw the promise.");
  expect(w.text()).toContain("“4471” occurs only in events the character does not know");
  await w.findAll("nav button")[1]?.trigger("click");
  expect(w.text()).toContain("Bo saw the promise.");
  expect(w.text()).not.toContain("Dropped by the checks");
});

test("without memories the tab says how to get them", () => {
  const w = mount(MemoriesPanel, {
    props: { world: { ledger: [], memories: [], dropped_memories: [] } as unknown as GameWorld },
  });
  expect(w.text()).toContain("[memory] consolidation");
});
