import { mount } from "@vue/test-utils";
import { expect, test } from "vitest";

import type { StepOf } from "@/api/types";

import PromoteStep from "./PromoteStep.vue";

const data = {
  manual: true,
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

test("a promotion shows the immediate and the long-term goals apart (TASK-059)", () => {
  const w = mount(PromoteStep, { props: { data } });
  const rows = w.findAll("dt").map((dt) => [dt.text(), dt.element.nextElementSibling?.textContent.trim()]);
  expect(rows).toContainEqual(["Immediate goals", "Find the key tonight"]);
  expect(rows).toContainEqual(["Long-term goals", "Open her own workshop"]);
});
