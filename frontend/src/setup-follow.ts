// Follows a certificate job until it ends, asking every POLL_MS. An answer that arrives after the
// next job was started, or after the page was left, is dropped (the generation counter).
import { onBeforeUnmount, ref } from "vue";
import { describe } from "./api/client";
import { POLL_MS, type CertificateJob } from "./setup";

export function useJobFollower() {
  const job = ref<CertificateJob | null>(null);
  const failure = ref("");
  let generation = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function stop(): void {
    generation += 1;
    clearTimeout(timer);
    timer = undefined;
  }

  /** Show `first`, then keep asking `ask` about it until it is no longer running. */
  function follow(first: CertificateJob, ask: (jobId: string) => Promise<CertificateJob>): void {
    stop();
    const mine = generation;
    failure.value = "";
    job.value = first;
    const tick = async (): Promise<void> => {
      try {
        const next = await ask(first.id);
        if (mine !== generation) return;
        job.value = next;
        if (next.status !== "running") return;
      } catch (error) {
        if (mine !== generation) return;
        failure.value = describe(error);
        return;
      }
      timer = setTimeout(() => void tick(), POLL_MS);
    };
    if (first.status === "running") timer = setTimeout(() => void tick(), POLL_MS);
  }

  /** Forget the job (a new try starts clean). */
  function clear(): void {
    stop();
    job.value = null;
    failure.value = "";
  }

  onBeforeUnmount(stop);
  return { job, failure, follow, clear };
}
