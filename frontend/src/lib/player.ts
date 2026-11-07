import type { PlayerProfile } from "@/api/types";

export const PLAYER_FIELDS = [
  "name",
  "pronouns",
  "appearance",
  "background",
  "personality",
  "motivations",
  "tone_preferences",
  "content_boundaries",
] as const satisfies readonly (keyof PlayerProfile)[];

export const DEFAULT_PLAYER: PlayerProfile = {
  name: "Kael",
  pronouns: "he/him",
  appearance:
    "Early thirties, lean, weathered face, shaggy dark hair and stubble, a scar running from his brow down across his right eye to the cheek, a travel-worn brown leather coat.",
  background:
    "Former courier who lost everything when a job went wrong; now drifts from place to place, taking odd jobs and avoiding old debts.",
  personality: "Dry humour, observant, slow to trust but loyal once he does.",
  motivations: "Wants to pay off a dangerous debt and find somewhere he belongs.",
  tone_preferences: "Grounded, character-driven drama with moments of humour; slow-burn tension.",
  content_boundaries: "Keep violence non-gratuitous; fade to black on explicit content.",
};

/** A complete profile from partial data (a stored draft, an older run's player.json). */
export function toProfile(data: Partial<PlayerProfile>): PlayerProfile {
  return Object.fromEntries(PLAYER_FIELDS.map((k) => [k, data[k] ?? ""])) as PlayerProfile;
}

export function trimmed(p: PlayerProfile): PlayerProfile {
  return Object.fromEntries(PLAYER_FIELDS.map((k) => [k, p[k].trim()])) as PlayerProfile;
}

export const samePlayer = (
  a: PlayerProfile | null | undefined,
  b: PlayerProfile | null | undefined,
): boolean => !!a && !!b && PLAYER_FIELDS.every((k) => a[k].trim() === b[k].trim());

/** Same rule as players.slugify on the server. */
export const slugify = (name: string): string =>
  name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || "player";

/** A slug for ``name`` that no saved player uses yet (kael, kael-2, …). */
export function freeSlug(name: string, taken: readonly string[]): string {
  const base = slugify(name);
  let slug = base;
  for (let n = 2; taken.includes(slug); n++) slug = `${base}-${String(n)}`;
  return slug;
}
