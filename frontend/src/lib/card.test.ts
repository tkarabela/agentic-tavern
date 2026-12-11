import { expect, test } from "vitest";

import { cardData, depthPrompt, splitList } from "./card";

test("a card's data has every field the form edits, and keeps the others", () => {
  const d = cardData({
    spec: "chara_card_v2",
    spec_version: "2.0",
    data: { name: "Nova", tags: ["a", 3], extensions: { x: 1 }, mystery: true },
  });
  expect(d.name).toBe("Nova");
  expect(d.description).toBe("");
  expect(d.alternate_greetings).toEqual([]);
  expect(d.tags).toEqual(["a"]);
  expect(d.extensions).toEqual({ x: 1 });
  expect(d.character_book).toBeNull();
  expect(d.mystery).toBe(true);
});

test("the depth prompt has SillyTavern's defaults", () => {
  expect(depthPrompt({})).toEqual({ prompt: "", depth: 4, role: "system" });
  expect(depthPrompt({ depth_prompt: { prompt: "p", depth: 2, role: "user" } })).toEqual({
    prompt: "p",
    depth: 2,
    role: "user",
  });
});

test("a comma-separated list", () => {
  expect(splitList(" a, b ,, c ")).toEqual(["a", "b", "c"]);
  expect(splitList("")).toEqual([]);
});
