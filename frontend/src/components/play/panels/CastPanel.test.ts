import { mount } from "@vue/test-utils";
import { expect, test } from "vitest";

import type { CharacterRecord, GameWorld } from "@/api/types";

import CastPanel from "./CastPanel.vue";

const character = {
  id: "ana",
  name: "Ana",
  role: "secondary",
  goals: { immediate: ["Find the key tonight"], long_term: ["Open her own workshop"] },
  secrets: ["She broke the lock"],
} as CharacterRecord;

const world = {
  extras: [],
  scene: { present_character_ids: ["ana"] },
  npc_state: {},
  actor_directions: {},
  knowledge: {},
  last_seen: {},
  asks: {},
} as unknown as GameWorld;

test("the goals show as immediate and long-term, each under its own label (TASK-059)", () => {
  const w = mount(CastPanel, { props: { world, characters: [character], busy: false } });
  const rows = w.findAll("dt").map((dt) => [dt.text(), dt.element.nextElementSibling?.textContent.trim()]);
  expect(rows).toContainEqual(["Immediate", "Find the key tonight"]);
  expect(rows).toContainEqual(["Long-term", "Open her own workshop"]);
});
