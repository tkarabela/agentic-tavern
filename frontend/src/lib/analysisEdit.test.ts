import { expect, test } from "vitest";

import { ApiError } from "@/api/client";

import {
  characterId,
  editPayload,
  fromLines,
  newCharacter,
  nextId,
  problemsOf,
  toLines,
  withPayload,
} from "./analysisEdit";
import { prepared } from "./analysisEdit.fixture";

test("a list is edited one item per line, empty lines left out", () => {
  expect(toLines(["a", "b"])).toBe("a\nb");
  expect(fromLines(" a \n\n b\n")).toEqual(["a", "b"]);
  expect(fromLines("")).toEqual([]);
});

test("a save sends the step's part of the state", () => {
  const s = prepared();
  expect(Object.keys(editPayload(s, 1))).toEqual(["analysis", "characters"]);
  expect(Object.keys(editPayload(s, 2))).toEqual(["player_integration", "scene", "threads", "arc", "events"]);
  expect(() => editPayload({ ...s, analysis: null }, 1)).toThrow("no analysis");
  expect(() => editPayload({ ...s, arc: null }, 2)).toThrow("not prepared");
});

test("the JSON tab replaces the step's part, and says what is wrong with it", () => {
  const s = prepared();
  const payload = editPayload(s, 1);
  const edited = withPayload(s, 1, { ...payload, analysis: { ...payload.analysis, canon_facts: ["new"] } });
  expect(edited.analysis?.canon_facts).toEqual(["new"]);
  expect(edited.threads).toBe(s.threads); // step 2's part is untouched
  expect(() => withPayload(s, 1, [])).toThrow("not a JSON object");
  expect(() => withPayload(s, 1, { analysis: {} })).toThrow("missing characters");
  expect(() => withPayload(s, 1, { ...payload, arc: null })).toThrow("not part of step 1: arc");
});

test("a refused save's problems: ingestion's checks, or the fields that do not read", () => {
  const refused = new ApiError(400, "400 Not saved", {
    detail: "Not saved",
    problems: ["Two threads have the id 't1'."],
  });
  expect(problemsOf(refused)).toEqual(["Two threads have the id 't1'."]);
  const unreadable = new ApiError(422, "422", {
    detail: [{ loc: ["body", "characters", 0, "role"], msg: "Input should be 'primary'" }],
  });
  expect(problemsOf(unreadable)).toEqual(["characters › 0 › role: Input should be 'primary'"]);
  expect(problemsOf(new Error("offline"))).toEqual(["offline"]);
});

test("new rows take ids not yet used", () => {
  expect(nextId("m", ["m1", "m2", "m3"])).toBe("m4");
  expect(nextId("t", ["t2"])).toBe("t3");
  expect(nextId("t", ["t1", "t3"])).toBe("t4");
  expect(characterId("Mr. Kiwi", ["mr_kiwi"])).toBe("mr_kiwi_2");
  expect(characterId("", [])).toBe("char");
  expect(characterId("Player", [])).toBe("player_2");
  const c = newCharacter("lucy-1", ["lucy"], "Lucy");
  expect(c.id).toBe("lucy_2");
  expect(c.source_card_id).toBe("lucy-1");
});
