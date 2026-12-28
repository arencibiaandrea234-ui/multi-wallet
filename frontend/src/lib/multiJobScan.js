import { api } from "./api";

// Each bulk-import call stays well under the backend's cap and keeps the in-memory candidate list small;
// a big file is submitted as several independent server-side jobs instead of one giant array held in JS.
export const SUBMIT_CHUNK = 4000;

// Submits entries in sequential chunks, discarding each chunk from memory as soon as it's sent. Calls
// onBatch after every chunk so the caller can show live progress and a growing jobIds list without
// waiting for the whole file to finish deriving first.
export async function submitEntriesStreaming(entries, onBatch) {
  const jobIds = [];
  let totalQueued = 0;
  let totalDup = 0;
  let totalInvalid = 0;
  for (let i = 0; i < entries.length; i += SUBMIT_CHUNK) {
    const chunk = entries.slice(i, i + SUBMIT_CHUNK);
    const { job_id, queued, duplicates, invalid } = await api.bulkImport(chunk);
    jobIds.push(job_id);
    totalQueued += queued;
    totalDup += duplicates;
    totalInvalid += invalid;
    onBatch?.({ jobIds: [...jobIds], totalQueued, totalDup, totalInvalid });
  }
  return { jobIds, totalQueued, totalDup, totalInvalid };
}

// Pure aggregation (no network): combines the backend's per-job counters into one summary for an item
// that may have submitted several jobs. "byId" is a Map of job_id -> job, already fetched by the caller.
export function summarizeJobs(jobIds, byId) {
  if (jobIds.length === 0) return { total: 0, processed: 0, with_balance: 0, status: "done", paused: false, waiting: false, running: 0 };
  let total = 0, processed = 0, with_balance = 0, paused = false, waiting = false, running = 0;
  let anyRunning = false, anyCancelled = false, anyMissing = false;
  for (const id of jobIds) {
    const j = byId.get(id);
    if (!j) { anyMissing = true; continue; }
    total += j.total || 0;
    processed += j.processed || 0;
    with_balance += j.with_balance || 0;
    if (j.status === "running") { anyRunning = true; running++; }
    if (j.status === "cancelled") anyCancelled = true;
    if (j.paused) paused = true;
    if (j.waiting) waiting = true;
  }
  const status = anyRunning ? "running" : anyMissing ? "error" : anyCancelled ? "cancelled" : "done";
  return { total, processed, with_balance, status, paused, waiting, running };
}

export async function fetchJobsById(jobIds) {
  const byId = new Map();
  for (let i = 0; i < jobIds.length; i += 100) {
    const jobs = await api.importJobs(jobIds.slice(i, i + 100));
    jobs.forEach((j) => byId.set(j.id, j));
  }
  return byId;
}

export async function cancelJobs(jobIds) {
  await Promise.all(jobIds.map((id) => api.cancelImportJob(id).catch(() => {})));
}
