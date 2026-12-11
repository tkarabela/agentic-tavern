import { call, client } from "@/api/client";
import type { JobStatus } from "@/api/types";

const POLL_MS = 800;

/** Follow a background job (ingestion or preparation) until it is done: `onUpdate` gets every status. Resolves with
 * the last one. `stopped()` true ends the following early (the page was left), resolving with what was seen last. */
export async function followJob(
  jobId: string,
  onUpdate: (job: JobStatus) => void,
  stopped: () => boolean = () => false,
): Promise<JobStatus | null> {
  let last: JobStatus | null = null;
  while (!stopped()) {
    last = await call(client.GET("/api/jobs/{job_id}", { params: { path: { job_id: jobId } } }));
    onUpdate(last);
    if (last.done) return last;
    await new Promise((r) => setTimeout(r, POLL_MS));
  }
  return last;
}

export const cancelJob = (jobId: string) =>
  call(client.POST("/api/jobs/{job_id}/cancel", { params: { path: { job_id: jobId } } }));
