// @vitest-environment node
import { readFile } from "node:fs/promises";

import { expect, test } from "vitest";

import { generate, OUT } from "./gen-api";

test("src/api/schema.d.ts matches ../openapi.json (run `npm run gen:api`)", async () => {
  const committed = (await readFile(OUT, "utf8")).replace(/\r\n/g, "\n");
  expect(committed).toBe(await generate());
});
