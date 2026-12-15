import { mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, expect, test, vi } from "vitest";
import { nextTick } from "vue";

import ArcEdit from "@/components/cards/analysis/edit/ArcEdit.vue";
import CastEdit from "@/components/cards/analysis/edit/CastEdit.vue";
import JsonEdit from "@/components/cards/analysis/edit/JsonEdit.vue";
import LinesField from "@/components/cards/analysis/edit/LinesField.vue";
import { prepared } from "@/lib/analysisEdit.fixture";

import { useAnalysisEditStore } from "./analysisEdit";

const api = vi.hoisted(() => ({ PUT: vi.fn(), DELETE: vi.fn() }));
vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  client: api,
}));

const ok = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });

beforeEach(() => {
  setActivePinia(createPinia());
  api.PUT.mockReset();
  api.DELETE.mockReset();
});

test("an edit of step 1 is saved with the step's part, and says how many preparations went with it", async () => {
  const edit = useAnalysisEditStore();
  const s = prepared();
  edit.start("lucy-1", { step: 1 }, s);
  expect(edit.dirty).toBe(false);
  edit.draft?.characters[0]?.secrets.push("SECRET-edited");
  expect(edit.dirty).toBe(true);
  expect(s.characters[0]?.secrets).toEqual(["She sold the shard."]); // the shown state is not touched

  api.PUT.mockReturnValueOnce(ok({ analysis: {}, prepared_removed: 2 }));
  expect(await edit.save()).toEqual({ removed: 2 });
  const [path, opts] = api.PUT.mock.calls[0] as [
    string,
    { params: unknown; body: { characters: unknown[] } },
  ];
  expect(path).toBe("/api/cards/{card_id}/analysis");
  expect(opts.params).toEqual({ path: { card_id: "lucy-1" } });
  expect(opts.body.characters).toEqual([
    expect.objectContaining({ secrets: ["She sold the shard.", "SECRET-edited"] }),
  ]);
  expect(Object.keys(opts.body)).toEqual(["analysis", "characters"]);
  expect(edit.draft).toBeNull(); // the edit is over
});

test("a refused save keeps the draft and shows the server's problems", async () => {
  const edit = useAnalysisEditStore();
  edit.start("lucy-1", { step: 2, playerKey: "abc", greeting: 1 }, prepared());
  const arc = edit.draft?.arc;
  if (!arc) throw new Error("no arc");
  arc.milestones[0]?.thread_ids.push("t9");
  api.PUT.mockReturnValueOnce(
    Promise.resolve({
      error: {
        detail: "Not saved: 1 problem to fix first.",
        problems: ["Milestone m1 references unknown thread id 't9'."],
      },
      response: new Response(null, { status: 400 }),
    }),
  );
  expect(await edit.save()).toBeNull();
  expect(edit.problems).toEqual(["Milestone m1 references unknown thread id 't9'."]);
  expect(edit.draft?.arc?.milestones[0]?.thread_ids).toEqual(["t9"]);
  const [path, opts] = api.PUT.mock.calls[0] as [string, { params: unknown; body: object }];
  expect(path).toBe("/api/cards/{card_id}/prepared/{player_key}/{greeting}");
  expect(opts.params).toEqual({ path: { card_id: "lucy-1", player_key: "abc", greeting: 1 } });
  expect(Object.keys(opts.body)).toEqual(["player_integration", "scene", "threads", "arc", "events"]);
  edit.cancel();
  expect(edit.draft).toBeNull();
  expect(edit.problems).toEqual([]);
});

test("JSON that does not parse holds the save until it does", async () => {
  const edit = useAnalysisEditStore();
  edit.start("lucy-1", { step: 1 }, prepared());
  edit.setJson("{ not json");
  expect(edit.jsonError).toMatch(/^JSON: /);
  expect(await edit.save()).toBeNull();
  expect(api.PUT).not.toHaveBeenCalled();
  const payload = { analysis: { ...edit.draft?.analysis, canon_facts: ["FACT-edited"] }, characters: [] };
  edit.setJson(JSON.stringify(payload));
  expect(edit.jsonError).toBe("");
  expect(edit.draft?.analysis?.canon_facts).toEqual(["FACT-edited"]);
  expect(edit.draft?.characters).toEqual([]);
});

test("discarding a step's edits", async () => {
  const edit = useAnalysisEditStore();
  api.DELETE.mockReturnValue(ok({ discarded: true, prepared_removed: 1 }));
  expect(await edit.discard("lucy-1", { step: 1 })).toEqual({ discarded: true, prepared_removed: 1 });
  await edit.discard("lucy-1", { step: 2, playerKey: "abc", greeting: 0 });
  expect(api.DELETE.mock.calls.map((c) => c[0] as string)).toEqual([
    "/api/cards/{card_id}/analysis/edits",
    "/api/cards/{card_id}/prepared/{player_key}/{greeting}/edits",
  ]);
});

// --- the forms ------------------------------------------------------------------------------------------------------

test("a list's text box gives one item per line", async () => {
  const w = mount(LinesField, { props: { label: "Secrets", modelValue: ["a"] } });
  await w.find("textarea").setValue("a\n\n b \n");
  expect(w.emitted("update:modelValue")?.at(-1)).toEqual([["a", "b"]]);
  await w.setProps({ modelValue: ["c"] }); // changed elsewhere (the JSON tab): the box follows
  expect((w.find("textarea").element as HTMLTextAreaElement).value).toBe("c");
});

test("the Cast form edits a character's secret and adds a character", async () => {
  const edit = useAnalysisEditStore();
  edit.start("lucy-1", { step: 1 }, prepared());
  const w = mount(CastEdit);
  const secrets = w
    .findAll("label.field")
    .find((l) => l.text().startsWith("Secrets"))
    ?.find("textarea");
  if (!secrets) throw new Error("no secrets box");
  await secrets.setValue("SECRET-she-works-for-arasaka.");
  expect(edit.draft?.characters[0]?.secrets).toEqual(["SECRET-she-works-for-arasaka."]);
  const add = w.findAll("button").find((b) => b.text() === "+ Character");
  await add?.trigger("click");
  expect(edit.draft?.characters.map((c) => c.id)).toEqual(["lucy", "new_character"]);
});

test("the arc form renames the climax and moves a milestone", async () => {
  const edit = useAnalysisEditStore();
  edit.start("lucy-1", { step: 2, playerKey: "abc", greeting: 0 }, prepared());
  const w = mount(ArcEdit);
  const climax = w.findAll("label.field").find((l) => l.text().startsWith("Title (the climax)"));
  await climax?.find("input").setValue("CLIMAX-the-bar-burns");
  expect(edit.draft?.arc?.milestones[2]?.title).toBe("CLIMAX-the-bar-burns");
  const later = w
    .findAll(".milestone-edit")[1]
    ?.findAll("button")
    .find((b) => b.text().includes("Later"));
  await later?.trigger("click");
  expect(edit.draft?.arc?.milestones.map((m) => m.id)).toEqual(["m1", "m3", "m2"]);
  const add = w.findAll("button").find((b) => b.text() === "+ Milestone");
  await add?.trigger("click");
  expect(edit.draft?.arc?.milestones.at(-1)?.id).toBe("m4");
});

test("the JSON tab shows the step's part and edits it", async () => {
  const edit = useAnalysisEditStore();
  edit.start("lucy-1", { step: 2, playerKey: "abc", greeting: 0 }, prepared());
  const w = mount(JsonEdit);
  const box = w.find("textarea");
  const shown = JSON.parse((box.element as HTMLTextAreaElement).value) as Record<string, unknown>;
  expect(Object.keys(shown)).toEqual(["player_integration", "scene", "threads", "arc", "events"]);
  await box.setValue(JSON.stringify({ ...shown, threads: [] }));
  await nextTick();
  expect(edit.draft?.threads).toEqual([]);
  await box.setValue("{");
  expect(edit.jsonError).not.toBe("");
});
