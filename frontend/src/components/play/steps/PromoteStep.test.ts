import { mount } from "@vue/test-utils";
import { expect, test } from "vitest";

import type { StepOf } from "@/api/types";

import PromoteStep from "./PromoteStep.vue";

const data = {
  manual: true,
  checked: [],
  brief: "",
  seen_turns: [],
  events: [],
  mentions: [],
  backstory: [],
  error: "",
  character: {
    summary: "A locksmith's apprentice.",
    traits: ["wry"],
    stance_toward_player: "curious",
    goals: { immediate: ["Find the key tonight"], long_term: ["Open her own workshop"] },
    voice: { sample_lines: [] },
  },
} as unknown as StepOf<"promote">;

test("an added person's goals, secrets and past are folded away (TASK-116.3)", () => {
  const added = {
    ...data,
    added: true,
    brief: "My old fence.",
    backstory: ["vera.b1 Vera fenced the shard — known by Lucy, Vera"],
    checked: ["player: 'Kael owes her': not in the description"],
    character: { ...data.character, secrets: ["Sold the player out once"] },
  } as unknown as StepOf<"promote">;
  const w = mount(PromoteStep, { props: { data: added } });
  const open = w.find("dl.kv").text();
  expect(open).toContain("not in the story yet");
  expect(open).toContain("My old fence.");
  for (const hidden of [
    "Find the key tonight",
    "Sold the player out once",
    "Vera fenced the shard",
    "Kael owes her",
  ]) {
    expect(open).not.toContain(hidden);
    expect(w.find("details.spoilers").text()).toContain(hidden);
  }
  expect(w.find("details.spoilers").attributes("open")).toBeUndefined();
});

test("a promotion shows the immediate and the long-term goals apart (TASK-059)", () => {
  const w = mount(PromoteStep, { props: { data } });
  const rows = w.findAll("dt").map((dt) => [dt.text(), dt.element.nextElementSibling?.textContent.trim()]);
  expect(rows).toContainEqual(["Immediate goals", "Find the key tonight"]);
  expect(rows).toContainEqual(["Long-term goals", "Open her own workshop"]);
});
