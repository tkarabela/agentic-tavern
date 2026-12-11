import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { EntryView, GameView, GameWorld } from "@/api/types";

import { useGameStore } from "./game";

const api = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  client: api,
}));

/** Stands in for the browser's EventSource: the test plays the server. */
class FakeEventSource {
  static all: FakeEventSource[] = [];
  onmessage: ((ev: MessageEvent<string>) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  constructor(readonly url: string) {
    FakeEventSource.all.push(this);
  }
  close(): void {
    this.closed = true;
  }
  emit(v: GameView): void {
    this.onmessage?.({ data: JSON.stringify(v) } as MessageEvent<string>);
  }
}
const latest = (): FakeEventSource => {
  const s = FakeEventSource.all.at(-1);
  if (!s) throw new Error("no stream opened");
  return s;
};

const entry = (id: number, text: string): EntryView => ({
  id,
  seq: id,
  turn: 0,
  kind: "prose",
  text,
  speaker_ids: [],
  streaming: false,
  step: null,
});

function view(over: Partial<GameView> = {}): GameView {
  return {
    game_id: "g",
    epoch: 0,
    seq: 1,
    busy: false,
    current_step: "",
    full: false,
    opening_missing: false,
    entries: [],
    models: { planner: null, writer: null, single_model: true } as unknown as GameView["models"],
    world: null,
    base: null,
    player_portrait: null,
    fork_turns: null,
    readout: null,
    ...over,
  };
}
const world = (turn: number) => ({ turn }) as GameWorld;
const ok = (data: unknown) => Promise.resolve({ data, response: { ok: true, status: 200 } });
const flush = () => new Promise((r) => setTimeout(r, 0));

beforeEach(() => {
  setActivePinia(createPinia());
  FakeEventSource.all = [];
  vi.stubGlobal("EventSource", FakeEventSource);
  api.GET.mockReset().mockImplementation(() => ok({ planner: null, writer: null }));
  api.POST.mockReset();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("events merge into the transcript; the world stays while an event leaves it out", () => {
  const game = useGameStore();
  game.open("g");
  expect(latest().url).toBe("/api/games/g/events?since=0&epoch=-1");
  latest().emit(view({ full: true, seq: 1, entries: [entry(0, "the opening")], world: world(0) }));
  latest().emit(view({ seq: 3, entries: [entry(1, "hello")], world: world(1) }));
  latest().emit(view({ seq: 4, entries: [{ ...entry(1, "hello there"), seq: 4 }] }));
  expect(game.entries.map((e) => e.text)).toEqual(["the opening", "hello there"]);
  expect(game.world?.turn).toBe(1);
});

test("the player portrait flag comes with a full view and stays until the next one", () => {
  const game = useGameStore();
  game.open("g");
  latest().emit(view({ full: true, player_portrait: true, world: world(0) }));
  latest().emit(view({ seq: 2, entries: [entry(1, "hello")] })); // not full: says nothing about the portrait
  expect(game.playerPortrait).toBe(true);
  game.open("h");
  expect(game.playerPortrait).toBe(false);
});

test("the turns a fork can start from come with the world and stay while an event leaves them out", () => {
  const game = useGameStore();
  game.open("g");
  latest().emit(view({ full: true, world: world(3), fork_turns: [0, 2, 3] }));
  latest().emit(view({ seq: 2, entries: [entry(1, "hello")] }));
  expect(game.forkTurns).toEqual([0, 2, 3]);
  game.open("h");
  expect(game.forkTurns).toEqual([]);
});

test("a dropped stream resyncs with a GET, then follows again from where it was", async () => {
  const game = useGameStore();
  game.open("g");
  latest().emit(view({ full: true, epoch: 2, seq: 5, entries: [entry(0, "a")], world: world(0) }));
  const dropped = latest();
  api.GET.mockImplementationOnce(() =>
    ok(view({ epoch: 2, seq: 7, entries: [entry(1, "b")], world: world(1) })),
  );
  dropped.onerror?.();
  await flush();
  expect(dropped.closed).toBe(true);
  expect(api.GET).toHaveBeenCalledWith("/api/games/{game_id}", {
    params: { path: { game_id: "g" }, query: { since: 5, epoch: 2 } },
  });
  expect(game.entries.map((e) => e.text)).toEqual(["a", "b"]);
  expect(latest().url).toBe("/api/games/g/events?since=7&epoch=2");
});

test("a refused stream says why, and is retried", async () => {
  vi.useFakeTimers();
  const game = useGameStore();
  game.open("g");
  api.GET.mockImplementation(() =>
    Promise.resolve({ error: { detail: "unknown game" }, response: { ok: false, status: 404 } }),
  );
  latest().onerror?.();
  await vi.advanceTimersByTimeAsync(0);
  expect(game.connectionError).toBe("404 unknown game");
  await vi.advanceTimersByTimeAsync(2000);
  expect(api.GET).toHaveBeenCalledTimes(2);
  game.close();
});

test("an action is busy until the stream says otherwise, even if it already has", async () => {
  const game = useGameStore();
  game.open("g");
  latest().emit(view({ full: true, world: world(0) }));

  api.POST.mockImplementationOnce(() => ok({ status: "accepted", turn: 1 }));
  expect(await game.send("hello")).toBe(true);
  expect(game.busy).toBe(true);
  latest().emit(view({ seq: 3, entries: [entry(1, "Turn failed: offline")] }));
  expect(game.busy).toBe(false);

  // the turn fails so fast that its last event arrives before the response to the POST
  api.POST.mockImplementationOnce(() => {
    latest().emit(view({ seq: 5, entries: [entry(2, "Turn failed: offline")] }));
    return ok({ status: "accepted", turn: 1 });
  });
  expect(await game.send("again")).toBe(true);
  expect(game.busy).toBe(false);
});

test("undo hands the message of the undone turn back as a draft", async () => {
  const game = useGameStore();
  game.open("g");
  const said = (turn: number, text: string): EntryView => ({ ...entry(turn, text), kind: "player", turn });
  latest().emit(view({ full: true, entries: [said(1, "first"), said(2, "second")], world: world(2) }));
  api.POST.mockImplementation(() => ok({ turn: 1 }));
  expect(await game.undo()).toBe(true);
  expect(api.POST).toHaveBeenCalledWith("/api/games/{game_id}/undo", { params: { path: { game_id: "g" } } });
  expect(game.draft).toBe("second");
});

test("undo with no player message in the turn, or a refused undo, leaves no draft", async () => {
  const game = useGameStore();
  game.open("g");
  latest().emit(view({ full: true, entries: [entry(0, "the opening")], world: world(0) }));
  api.POST.mockImplementation(() => ok({ turn: 0 }));
  await game.undo();
  expect(game.draft).toBeNull();

  latest().emit(view({ seq: 2, entries: [{ ...entry(1, "hi"), kind: "player", turn: 1 }], world: world(1) }));
  api.POST.mockImplementation(() => Promise.reject(new Error("nope")));
  expect(await game.undo()).toBe(false);
  expect(game.draft).toBeNull();
});

test("a cancelled turn hands its message back, even when the stream says it ended first", async () => {
  const game = useGameStore();
  game.open("g");
  latest().emit(view({ full: true, world: world(1) }));
  api.POST.mockImplementationOnce(() => ok({ accepted: true, turn: 2 }));
  expect(await game.send("I wait.")).toBe(true);
  latest().emit(view({ seq: 2, busy: true }));
  // TASK-104.2: the server restores the game and the stream says so before the cancel's answer comes
  api.POST.mockImplementationOnce(() => {
    latest().emit(view({ seq: 3, busy: false }));
    return ok({ accepted: true });
  });
  expect(await game.cancel()).toBe(true);
  expect(api.POST).toHaveBeenLastCalledWith("/api/games/{game_id}/cancel", {
    params: { path: { game_id: "g" } },
  });
  expect(game.draft).toBe("I wait.");
  expect(await game.cancel()).toBe(false); // nothing runs now
});
