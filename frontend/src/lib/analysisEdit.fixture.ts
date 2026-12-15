// TASK-117: a session state for the edit tests (a card prepared for a player).
import type { SessionState } from "@/api/types";

import { newCharacter } from "./analysisEdit";

/** A card prepared for Kael: step 1 (Lucy) and step 2 (one thread, three milestones). */
export function prepared(): SessionState {
  const stage = { status: "cached" as const, detail: "", seconds: null };
  return {
    card_id: "lucy-1",
    card_name: "Lucy",
    source_file: "lucy.png",
    run_id: "",
    player: {
      name: "Kael",
      pronouns: "he/him",
      appearance: "",
      background: "",
      personality: "",
      motivations: "",
      tone_preferences: "",
      content_boundaries: "",
    },
    greeting: 0,
    stages: {
      parse: stage,
      analyze: stage,
      characters: stage,
      player: stage,
      director: stage,
      validate: stage,
    },
    analysis: {
      card_kind: "single_character",
      setting: { name: "Night City", genre: "", era: "", tone: "", summary: "", world_rules: [] },
      cast: [{ name: "Lucy", role: "primary", summary: "A netrunner." }],
      canon_facts: ["The bar is the Afterlife."],
      places: [],
      things: [],
      factions: [],
      style_directives: [],
      opening_situation: "",
      implied_player_role: "",
      content_notes: [],
    },
    characters: [
      { ...newCharacter("lucy-1", [], "Lucy"), role: "primary", secrets: ["She sold the shard."] },
    ],
    player_integration: {
      in_world_role: "a courier",
      adapted_background: "",
      reason_present: "",
      npc_views: [{ character_id: "lucy", history_with_player: "", stance: "wary", beliefs: [] }],
      hooks: [],
      friction_points: [],
      undecided_player_intent: [],
    },
    threads: [
      { id: "t1", title: "The shard", description: "", stakes: "", involved_character_ids: ["lucy"] },
    ],
    scene: {
      location: "Bar",
      place_id: "",
      time: "",
      atmosphere: "",
      present_character_ids: ["lucy", "player"],
      notable_objects: [],
      active_thread_ids: ["t1"],
      scene_goal: "",
    },
    arc: {
      premise: "p",
      themes: [],
      central_question: "",
      open_questions: [],
      milestones: ["m1", "m2", "m3"].map((id) => ({
        id,
        title: `Step ${id}`,
        summary: "",
        preconditions: [],
        completion_condition: "seen",
        involved_character_ids: [],
        thread_ids: [],
        weight: "main" as const,
      })),
      surprises: [],
      possible_endings: [],
      replan_triggers: [],
      pacing_notes: "",
    },
    events: [],
    validation_warnings: [],
    trace: [],
    error: null,
  };
}
