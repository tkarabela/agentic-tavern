import { defineStore } from "pinia";
import { computed, ref } from "vue";

import { call, client } from "@/api/client";
import type { EditsDiscarded, SessionState } from "@/api/types";
import { type EditTarget, editPayload, problemsOf, withPayload } from "@/lib/analysisEdit";

/** TASK-117: the card screen's edit of what ingestion made of a card: a draft of one step, saved or cancelled. The
 * tabs' edit forms change `draft` in place; the JSON tab replaces the step's part of it. */
export const useAnalysisEditStore = defineStore("analysisEdit", () => {
  const cardId = ref("");
  const target = ref<EditTarget | null>(null);
  const draft = ref<SessionState | null>(null);
  const original = ref("");
  const problems = ref<string[]>([]); // the server's, after a refused save
  const jsonError = ref(""); // the JSON tab's text does not parse: nothing to save until it does
  const saving = ref(false);

  const step = computed<1 | 2>(() => target.value?.step ?? 1);
  const dirty = computed(
    () => !!draft.value && JSON.stringify(editPayload(draft.value, step.value)) !== original.value,
  );

  function start(card: string, t: EditTarget, state: SessionState): void {
    cardId.value = card;
    target.value = t;
    const copy = JSON.parse(JSON.stringify(state)) as SessionState;
    original.value = JSON.stringify(editPayload(copy, t.step));
    draft.value = copy;
    problems.value = [];
    jsonError.value = "";
  }

  function cancel(): void {
    draft.value = null;
    target.value = null;
    problems.value = [];
    jsonError.value = "";
  }

  /** The JSON tab's text: the step's part of the draft when it parses, else `jsonError`. */
  function setJson(text: string): void {
    if (!draft.value) return;
    try {
      draft.value = withPayload(draft.value, step.value, JSON.parse(text));
      jsonError.value = "";
    } catch (e) {
      jsonError.value = `JSON: ${e instanceof Error ? e.message : String(e)}`;
    }
  }

  /** Save the draft. Saved: how many of the card's preparations were removed with it (step 1), and the edit ends;
   * refused: null, and `problems` says why (nothing was written). */
  async function save(): Promise<{ removed: number } | null> {
    const d = draft.value;
    const t = target.value;
    if (!d || !t || jsonError.value || saving.value) return null;
    saving.value = true;
    problems.value = [];
    try {
      let removed = 0;
      if (t.step === 1) {
        const saved = await call(
          client.PUT("/api/cards/{card_id}/analysis", {
            params: { path: { card_id: cardId.value } },
            body: editPayload(d, 1),
          }),
        );
        removed = saved.prepared_removed;
      } else {
        await call(
          client.PUT("/api/cards/{card_id}/prepared/{player_key}/{greeting}", {
            params: { path: { card_id: cardId.value, player_key: t.playerKey, greeting: t.greeting } },
            body: editPayload(d, 2),
          }),
        );
      }
      cancel();
      return { removed };
    } catch (e) {
      problems.value = problemsOf(e);
      return null;
    } finally {
      saving.value = false;
    }
  }

  /** Drop a step's edits on the server: ingestion's own is used again (step 1 takes the card's preparations made
   * from the edited one with it). */
  async function discard(card: string, t: EditTarget): Promise<EditsDiscarded> {
    if (t.step === 1)
      return call(
        client.DELETE("/api/cards/{card_id}/analysis/edits", { params: { path: { card_id: card } } }),
      );
    return call(
      client.DELETE("/api/cards/{card_id}/prepared/{player_key}/{greeting}/edits", {
        params: { path: { card_id: card, player_key: t.playerKey, greeting: t.greeting } },
      }),
    );
  }

  return {
    cardId,
    target,
    draft,
    problems,
    jsonError,
    saving,
    step,
    dirty,
    start,
    cancel,
    setJson,
    save,
    discard,
  };
});
