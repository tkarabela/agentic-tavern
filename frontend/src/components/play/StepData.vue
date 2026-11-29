<script setup lang="ts">
// A step's record, shown by the view for its kind. The v-if chain narrows `data` for each view's props.
import type { StepData } from "@/api/types";

import ActorStep from "./steps/ActorStep.vue";
import AdjudicatorStep from "./steps/AdjudicatorStep.vue";
import ArcPlannerStep from "./steps/ArcPlannerStep.vue";
import AsksStep from "./steps/AsksStep.vue";
import ChronicleStep from "./steps/ChronicleStep.vue";
import CommitStep from "./steps/CommitStep.vue";
import ConsolidateStep from "./steps/ConsolidateStep.vue";
import ContinuityStep from "./steps/ContinuityStep.vue";
import DirectorStep from "./steps/DirectorStep.vue";
import InterpreterStep from "./steps/InterpreterStep.vue";
import KeeperStep from "./steps/KeeperStep.vue";
import NarrationStep from "./steps/NarrationStep.vue";
import OutcomeStep from "./steps/OutcomeStep.vue";
import PromoteStep from "./steps/PromoteStep.vue";
import SchedulerStep from "./steps/SchedulerStep.vue";
import SeedStep from "./steps/SeedStep.vue";
import TimeAwayStep from "./steps/TimeAwayStep.vue";
import ValidateStep from "./steps/ValidateStep.vue";
import WriterStep from "./steps/WriterStep.vue";

defineProps<{ data: StepData }>();
</script>

<template>
  <SeedStep v-if="data.kind === 'seed'" :data="data" />
  <NarrationStep
    v-else-if="data.kind === 'opening' || data.kind === 'chapter_opening' || data.kind === 'epilogue'"
    :data="data"
  />
  <ArcPlannerStep v-else-if="data.kind === 'arc_planner'" :data="data" />
  <OutcomeStep v-else-if="data.kind === 'outcome'" :data="data" />
  <TimeAwayStep v-else-if="data.kind === 'time_away'" :data="data" />
  <InterpreterStep v-else-if="data.kind === 'interpreter'" :data="data" />
  <DirectorStep v-else-if="data.kind === 'director'" :data="data" />
  <SchedulerStep v-else-if="data.kind === 'scheduler'" :data="data" />
  <ActorStep v-else-if="data.kind === 'actor'" :data="data" />
  <AdjudicatorStep v-else-if="data.kind === 'adjudicator'" :data="data" />
  <CommitStep v-else-if="data.kind === 'commit'" :data="data" />
  <WriterStep v-else-if="data.kind === 'writer'" :data="data" />
  <ContinuityStep v-else-if="data.kind === 'continuity'" :data="data" />
  <ValidateStep v-else-if="data.kind === 'validate'" :data="data" />
  <PromoteStep v-else-if="data.kind === 'promote'" :data="data" />
  <AsksStep v-else-if="data.kind === 'asks'" :data="data" />
  <ConsolidateStep v-else-if="data.kind === 'consolidate'" :data="data" />
  <ChronicleStep v-else-if="data.kind === 'chronicle'" :data="data" />
  <KeeperStep v-else-if="data.kind === 'keeper'" :data="data" />
  <pre v-else-if="data.kind === 'raw'">{{ JSON.stringify(data.data, null, 2) }}</pre>
</template>
