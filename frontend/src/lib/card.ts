// TASK-104.3: a card's raw JSON (SillyTavern's V2 shape) as the card form edits it. Every field the form does not
// show is kept as it was.
import type { RawCard } from "@/api/types";

export interface LoreEntry {
  keys?: string[];
  content?: string;
  name?: string;
  comment?: string;
  enabled?: boolean;
  constant?: boolean;
  [key: string]: unknown;
}

export interface CardData {
  name: string;
  description: string;
  personality: string;
  scenario: string;
  first_mes: string;
  mes_example: string;
  system_prompt: string;
  post_history_instructions: string;
  creator_notes: string;
  creator: string;
  character_version: string;
  alternate_greetings: string[];
  tags: string[];
  extensions: Record<string, unknown>;
  character_book?: { entries?: LoreEntry[]; [key: string]: unknown } | null;
  [key: string]: unknown;
}

/** The text fields of a card, in the order the form shows them, with a short hint each. */
export const TEXT_FIELDS: readonly [keyof CardData & string, string, number][] = [
  ["description", "Who the character is: appearance, history, the world around them.", 8],
  ["personality", "A short summary of their personality.", 3],
  ["scenario", "The situation the story starts from.", 4],
  ["first_mes", "The first message: the story's opening.", 6],
  ["mes_example", "Example dialogue, in <START> blocks.", 5],
  ["system_prompt", "Replaces the system prompt in a chat game (SillyTavern's main prompt).", 3],
  ["post_history_instructions", "Sent after the chat history in a chat game (jailbreak).", 3],
  ["creator_notes", "Notes for whoever uses the card; not sent to the model in a chat game.", 3],
];

const str = (v: unknown): string => (typeof v === "string" ? v : "");
const strs = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x) => typeof x === "string") : []);

/** The card's data with every field the form edits present and of its kind. */
export function cardData(raw: RawCard): CardData {
  const d = raw.data;
  const ext = d.extensions;
  const book = d.character_book;
  return {
    ...d,
    name: str(d.name),
    description: str(d.description),
    personality: str(d.personality),
    scenario: str(d.scenario),
    first_mes: str(d.first_mes),
    mes_example: str(d.mes_example),
    system_prompt: str(d.system_prompt),
    post_history_instructions: str(d.post_history_instructions),
    creator_notes: str(d.creator_notes),
    creator: str(d.creator),
    character_version: str(d.character_version),
    alternate_greetings: strs(d.alternate_greetings),
    tags: strs(d.tags),
    extensions: ext && typeof ext === "object" && !Array.isArray(ext) ? (ext as Record<string, unknown>) : {},
    character_book:
      book && typeof book === "object" && !Array.isArray(book) ? (book as CardData["character_book"]) : null,
  };
}

export interface DepthPrompt {
  prompt: string;
  depth: number;
  role: string;
}

/** The depth prompt (the card's note inserted a few messages from the end), from the extensions. */
export function depthPrompt(ext: Record<string, unknown>): DepthPrompt {
  const d = ext.depth_prompt;
  const o = d && typeof d === "object" ? (d as Record<string, unknown>) : {};
  return {
    prompt: str(o.prompt),
    depth: typeof o.depth === "number" ? o.depth : 4,
    role: typeof o.role === "string" ? o.role : "system",
  };
}

export const splitList = (text: string): string[] =>
  text
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
