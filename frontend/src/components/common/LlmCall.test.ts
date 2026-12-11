import { mount } from "@vue/test-utils";
import { expect, test } from "vitest";

import type { LLMCall as Call } from "@/api/types";

import LlmCall from "./LlmCall.vue";

const call: Call = {
  stage: "director",
  label: "Lucy",
  attempt: 2,
  model: "m",
  served_model: "m-0731",
  fingerprint: "",
  host: "llm.test",
  replayed: false,
  role: "planner",
  mode: "json",
  messages: [
    { role: "system", content: "You are the director." },
    { role: "user", content: [{ type: "text", text: "hi" }] },
  ],
  raw_response: '{"ok": true}',
  first_token_s: null,
  ok: false,
  pending: false,
  error: "ValidationError: missing field",
  latency_s: 1.5,
  prompt_tokens: 1200,
  completion_tokens: null,
  cached_tokens: 1000,
  params: { temperature: 0.7 },
  thinking: "",
  reasoning_tokens: null,
  reasoning: "",
  reasoning_estimated: false,
  cached: false,
  context_warning: "",
};

test("a failed call shows its error, messages and raw response", () => {
  const w = mount(LlmCall, { props: { call } });
  expect(w.classes()).toContain("fail");
  const summary = w.find("summary").text().replace(/\s+/g, " "); // rendered HTML collapses whitespace
  expect(summary).toContain("attempt 2 · FAILED");
  expect(summary).toContain("1200 in (1000 cached) / ? out tok");
  expect(summary).not.toContain("reasoning");
  expect(w.find(".chip.role-planner").text()).toBe("planner: m · json");
  expect(w.find(".error-box").text()).toBe("ValidationError: missing field");
  const messages = w.findAll("details details summary").map((s) => s.text());
  expect(messages).toEqual(["system message (21 chars)", "user message (29 chars)", "raw response"]);
  expect(w.text()).toContain('params: {"temperature":0.7}');
});

test("a call's reasoning shows with its token count, marked when estimated", () => {
  const thought = { ...call, ok: true, error: "", completion_tokens: 950, reasoning: "First, the scene." };
  const reported = mount(LlmCall, { props: { call: { ...thought, reasoning_tokens: 600 } } });
  const summary = reported.find("summary").text().replace(/\s+/g, " ");
  expect(summary).toContain("/ 950 out tok (600 reasoning)");
  const shown = reported.findAll("details details summary").map((s) => s.text());
  expect(shown).toContain("reasoning (17 chars)");
  expect(reported.text()).toContain("First, the scene.");
  const estimated = mount(LlmCall, {
    props: { call: { ...thought, reasoning_tokens: 5, reasoning_estimated: true } },
  });
  expect(estimated.find("summary").text().replace(/\s+/g, " ")).toContain("(~5 reasoning)");
});

test("a call still in flight reads as running, not failed", () => {
  const running = {
    ...call,
    pending: true,
    error: "",
    latency_s: 0,
    prompt_tokens: null,
    completion_tokens: null,
  };
  const w = mount(LlmCall, { props: { call: running } });
  expect(w.classes()).not.toContain("fail");
  const summary = w.find("summary").text().replace(/\s+/g, " ");
  expect(summary).toContain("attempt 2 · running");
  expect(summary).not.toContain("FAILED");
  expect(summary).not.toContain("0s");
  expect(summary).not.toContain("tok");
});

test("a finished call reads ok", () => {
  const w = mount(LlmCall, { props: { call: { ...call, ok: true, error: "" } } });
  expect(w.classes()).not.toContain("fail");
  expect(w.find("summary").text().replace(/\s+/g, " ")).toContain("attempt 2 · ok");
});
