<script setup lang="ts">
import { reactive } from "vue";

import type { CharacterRecord, GameWorld } from "@/api/types";
import KvRow from "@/components/common/KvRow.vue";
import PlainList from "@/components/common/PlainList.vue";
import { entityName } from "@/lib/game";

import StatusChip from "../StatusChip.vue";

const props = defineProps<{ world: GameWorld; characters: CharacterRecord[]; busy: boolean }>();
const emit = defineEmits<{ "make-actor": [characterId: string, brief: string] }>();

/** The "Make actor" brief being written, per person introduced in play. */
const briefs = reactive<Record<string, string>>({});

const introduced = (cid: string) => props.world.extras.some((x) => x.id === cid);
const voiced = (c: CharacterRecord) => introduced(c.id) && c.role === "mentioned";

function makeActor(cid: string): void {
  emit("make-actor", cid, (briefs[cid] ?? "").trim());
  briefs[cid] = "";
}
</script>

<template>
  <details v-for="c in characters" :key="c.id" class="box" open>
    <summary>
      <b>{{ `${c.name} ` }}</b>
      <template v-if="introduced(c.id)">
        <span v-if="voiced(c)" class="chip inferred" title="introduced in play; voiced by the adjudicator">
          introduced</span
        >
        <span v-else class="chip" title="introduced in play, now an actor">introduced · actor</span>{{ " " }}
      </template>
      <span v-if="world.scene.present_character_ids.includes(c.id)" class="chip">present</span>
      <span v-else class="chip inferred">away</span>{{ " " }}
      <span v-if="world.npc_state[c.id]?.mood" class="chip">{{ world.npc_state[c.id]?.mood }}</span>
    </summary>
    <dl class="kv">
      <KvRow v-if="introduced(c.id)" label="Who" :text="c.summary" />
      <KvRow label="Intent" :text="world.npc_state[c.id]?.current_intent" />
      <KvRow label="Toward player" :text="world.npc_state[c.id]?.stance_toward_player" />
      <KvRow label="Direction">
        <span class="secret nl">{{ world.actor_directions[c.id] }}</span>
      </KvRow>
      <KvRow
        label="Last spoke"
        :text="
          (world.npc_state[c.id]?.last_spoke_turn ?? -1) >= 0
            ? `turn ${String(world.npc_state[c.id]?.last_spoke_turn)}`
            : 'never'
        "
      />
      <KvRow label="Knows" :text="`${String(world.knowledge[c.id]?.length ?? 0)} events`" />
      <KvRow
        v-if="world.last_seen[c.id]"
        label="Last seen in"
        :text="`${entityName(world, world.last_seen[c.id] ?? '')} [${world.last_seen[c.id] ?? ''}]`"
      />
      <KvRow v-if="world.asks[c.id]?.length" label="Asks">
        <div v-for="(a, i) in world.asks[c.id]" :key="i">
          <StatusChip :status="a.status" /> {{ a.what }}
          <span class="muted"
            >· T{{ a.first_turn }}{{ a.times_since ? `, put ${String(a.times_since)} more times` : ""
            }}{{ a.outcome ? ` → ${a.outcome}` : "" }}</span
          >
        </div>
      </KvRow>
      <KvRow
        v-if="introduced(c.id) && world.npc_state[c.id]?.seen_turns.length"
        label="Seen"
        :text="`${String(world.npc_state[c.id]?.seen_turns.length)} turns: ${world.npc_state[c.id]?.seen_turns.map((t) => `T${String(t)}`).join(', ') ?? ''}`"
      />
      <KvRow
        v-if="(world.npc_state[c.id]?.promotion_failed_turn ?? -1) >= 0"
        label="Promotion"
        :text="`failed at T${String(world.npc_state[c.id]?.promotion_failed_turn)}`"
      />
    </dl>
    <details v-if="!voiced(c)">
      <summary class="muted">goals &amp; secrets</summary>
      <h4>Goals</h4>
      <dl class="kv">
        <KvRow label="Immediate"><PlainList :items="c.goals.immediate" /></KvRow>
        <KvRow label="Long-term"><PlainList :items="c.goals.long_term" /></KvRow>
      </dl>
      <h4 class="secret">Secrets</h4>
      <PlainList :items="c.secrets" />
    </details>
    <details v-else class="make-actor">
      <summary class="muted">make actor…</summary>
      <p class="muted">
        Give {{ c.name }} an actor of their own now: a full character record, their view of you and a
        backstory, built like a card character's. Anything you write here is canon; leave it empty to build
        them from the story.
      </p>
      <textarea
        v-model="briefs[c.id]"
        rows="4"
        maxlength="4000"
        :placeholder="`Who is ${c.name}? Personality, past, ties to the others, what they want…`"
      ></textarea>
      <button :disabled="busy" @click="makeActor(c.id)">Make actor</button>
    </details>
  </details>
</template>

<style scoped>
.make-actor textarea {
  display: block;
  width: 100%;
  box-sizing: border-box;
  margin: 0.3rem 0;
  font: inherit;
}
</style>
