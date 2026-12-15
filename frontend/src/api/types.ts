// Short names for the API's schemas (generated into schema.d.ts by `npm run gen:api`).
import type { components } from "./schema";

type Schemas = components["schemas"];

export type CardSummary = Schemas["CardSummary"];
export type CardDetail = Schemas["CardDetail"];
export type CharacterRecord = Schemas["CharacterRecord-Output"];
export type CommandInfo = Schemas["CommandInfo"]; // TASK-116.1
export type GameSummary = Schemas["GameSummary"];
export type Knowledge = Schemas["Knowledge-Output"];
export type LLMCall = Schemas["LLMCall"];
export type ModelsStatus = Schemas["ModelsStatus"];
export type PlayerEntry = Schemas["PlayerEntry"];
export type PlayerProfile = Schemas["PlayerProfile-Output"];
export type RoleStatus = Schemas["RoleStatus"];
export type RunSummary = Schemas["RunSummary"];
export type SessionState = Schemas["SessionState"];
export type StageStatus = Schemas["StageStatus"];

// the game view
export type AcceptedEvent = Schemas["AcceptedEvent"];
export type BaseView = Schemas["BaseView"];
export type BeatSheet = Schemas["BeatSheet"];
export type Book = Schemas["Book"];
export type BookEntry = Schemas["BookEntry"];
export type CarriedItem = Schemas["CarriedItem"];
export type EntryView = Schemas["EntryView"];
export type EventRecord = Schemas["EventRecord"];
export type GameUsage = Schemas["GameUsage"];
// TASK-056: the fact store's views
export type GameFacts = Schemas["GameFacts"];
export type FactRecord = Schemas["FactRecord"];
export type GameView = Schemas["GameView"];
export type GameWorld = Schemas["GameWorld"];
// TASK-051: the registry, the gauges and what the engine reads from the world
export type Entity = Schemas["Entity"];
export type GaugeDef = Schemas["GaugeDef"];
export type Readout = Schemas["Readout"];
export type GaugeReadout = Schemas["GaugeReadout"];
export type UsageRow = Schemas["UsageRow"];
export type ModelInfo = Schemas["ModelInfo"];
export type ModelsInfo = Schemas["ModelsInfo"];
export type SceneUpdate = Schemas["SceneUpdate"];
export type StepView = Schemas["StepView"];
/** A step's record; `kind` tells which step wrote it. */
export type StepData = Schemas["StepRecord"]["data"];
/** The record of the steps of kind `K` (one model may serve several kinds: the narration plans). */
export type StepOf<K extends StepData["kind"]> = StepData extends infer S
  ? S extends { kind: infer SK }
    ? K extends SK
      ? S
      : never
    : never
  : never;

// TASK-104: cards edited, prepared for a player, jobs, the settings form
export type RawCard = Schemas["RawCard"];
export type CardSaved = Schemas["CardSaved"];
export type CardAnalysisView = Schemas["CardAnalysisView"];
export type PreparedEntry = Schemas["PreparedEntry"];
export type JobStatus = Schemas["JobStatus"];
export type SettingsForm = Schemas["SettingsForm"];
export type SettingField = Schemas["Field"];
export type SettingsSection = Schemas["Section"];
export type SettingsEndpoint = Schemas["Endpoint"];
export type RoleRow = Schemas["RoleRow"];

// TASK-117: what ingestion made of a card, edited on the card screen
export type AnalysisEdit = Schemas["AnalysisEdit"];
export type AnalysisSaved = Schemas["AnalysisSaved"];
export type PreparedEdit = Schemas["PreparedEdit"];
export type EditsDiscarded = Schemas["EditsDiscarded"];
export type EditRefused = Schemas["EditRefused"];
export type StepEdits = Schemas["StepEdits"];
export type CastEntry = Schemas["CastEntry-Output"];
export type NamedEntity = Schemas["NamedEntity-Output"];
export type Relationship = Schemas["Relationship-Output"];
export type Thread = Schemas["Thread-Output"];
export type Milestone = Schemas["Milestone-Output"];
export type Surprise = Schemas["Surprise-Output"];
export type Ending = Schemas["Ending-Output"];
export type SeedEvent = Schemas["SeedEvent-Output"];
export type NPCView = Schemas["NPCView-Output"];
