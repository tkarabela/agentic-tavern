import { expect, test } from "vitest";

import { DEFAULT_PLAYER, freeSlug, samePlayer, slugify, toProfile, trimmed } from "./player";

test("slugs follow the server's rule and avoid taken ones", () => {
  expect(slugify("Kael the Wanderer!")).toBe("kael-the-wanderer");
  expect(slugify("???")).toBe("player");
  expect(freeSlug("Kael", ["kael", "kael-2"])).toBe("kael-3");
  expect(freeSlug("V", [])).toBe("v");
});

test("players compare by trimmed fields", () => {
  const padded = { ...DEFAULT_PLAYER, name: "  Kael " };
  expect(samePlayer(padded, DEFAULT_PLAYER)).toBe(true);
  expect(samePlayer({ ...DEFAULT_PLAYER, pronouns: "they/them" }, DEFAULT_PLAYER)).toBe(false);
  expect(samePlayer(null, DEFAULT_PLAYER)).toBe(false);
  expect(trimmed(padded).name).toBe("Kael");
});

test("partial profiles are completed with empty fields", () => {
  const p = toProfile({ name: "V" });
  expect(p.name).toBe("V");
  expect(p.background).toBe("");
  expect(Object.keys(p)).toHaveLength(8);
});
