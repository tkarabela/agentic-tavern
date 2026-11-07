import type { SessionState, StageStatus } from "@/api/types";

export const STAGES = ["parse", "analyze", "characters", "player", "director", "validate"] as const;
export type Stage = (typeof STAGES)[number];

export const stage = (s: SessionState | undefined, name: Stage): StageStatus | undefined => s?.stages[name];

/** A character's display name in an ingested session ("player" is the player character). */
export function charName(s: SessionState, id: string): string {
  if (id === "player") return `${s.player.name} (player)`;
  return s.characters.find((c) => c.id === id)?.name ?? id;
}

export function threadTitle(s: SessionState, id: string): string {
  const t = s.threads.find((x) => x.id === id);
  return t ? `${id} · ${t.title}` : id;
}

/** Ingestion of this card has finished cleanly, so a game can start from it. */
export const playable = (s: SessionState): boolean =>
  !!s.run_id && stage(s, "validate")?.status === "done" && !s.error;
