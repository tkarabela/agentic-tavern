// Generate src/api/schema.d.ts from the backend's openapi.json: `npm run gen:api`.
// scripts/gen-api.test.ts runs the same generation and fails when the committed file is out of date.
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

import openapiTS, { astToString } from "openapi-typescript";
import { format, resolveConfig } from "prettier";

export const SPEC = new URL("../../openapi.json", import.meta.url);
export const OUT = new URL("../src/api/schema.d.ts", import.meta.url);

const BANNER =
  "// Generated from ../openapi.json by `npm run gen:api` (scripts/gen-api.ts). Do not edit.\n\n";

export async function generate(): Promise<string> {
  const spec: unknown = JSON.parse(await readFile(SPEC, "utf8"));
  const ast = await openapiTS(spec as Parameters<typeof openapiTS>[0]);
  const config = await resolveConfig(fileURLToPath(OUT));
  return format(BANNER + astToString(ast), { ...config, parser: "typescript" });
}

if (import.meta.main) {
  await writeFile(OUT, await generate());
  console.log(`wrote ${fileURLToPath(OUT)}`);
}
