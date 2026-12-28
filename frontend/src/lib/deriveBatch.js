import { deriveAllChainsAtAsync, isValidMnemonic } from "./mnemonic";

const CONCURRENCY_KEY = "derive_concurrency_v1";
const MIN_CONCURRENCY = 2;
const MAX_CONCURRENCY = 4;

const clamp = (n) => Math.min(MAX_CONCURRENCY, Math.max(MIN_CONCURRENCY, n));

export function getDeriveConcurrency() {
  const raw = Number(localStorage.getItem(CONCURRENCY_KEY));
  return clamp(raw || MIN_CONCURRENCY + 1);
}

let pool = null;
let poolSize = 0;
let seq = 0;
const pending = new Map();

function destroyPool() {
  if (pool) pool.forEach((w) => w.terminate());
  pool = null;
  poolSize = 0;
}

// User-configurable concurrency (2-4 parallel worker threads doing derivation). Changing it tears down
// and recreates the pool so the new limit takes effect on the next batch, without restarting the page.
export function setDeriveConcurrency(n) {
  const next = clamp(n);
  localStorage.setItem(CONCURRENCY_KEY, String(next));
  if (pool && poolSize !== next) destroyPool();
}

function getPool() {
  const wanted = getDeriveConcurrency();
  if (pool && poolSize === wanted) return pool;
  if (pool) destroyPool();
  try {
    pool = Array.from({ length: wanted }, () => {
      const w = new Worker(new URL("./derive.worker.js", import.meta.url));
      w.onmessage = (e) => {
        const p = pending.get(e.data.id);
        if (!p) return;
        pending.delete(e.data.id);
        if (e.data.error) p.reject(new Error(e.data.error));
        else p.resolve(e.data.results);
      };
      w.onerror = () => {
        pool = false;
        pending.forEach((p) => p.reject(new Error("worker")));
        pending.clear();
      };
      return w;
    });
    poolSize = wanted;
  } catch {
    pool = false;
  }
  return pool || null;
}

const runOnLines = (w, lines, allowedTypes) =>
  new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    w.postMessage({ id, lines, allowedTypes });
  });

const runOnIndices = (w, phrase, indices, allowedTypes) =>
  new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    w.postMessage({ id, phrase, indices, allowedTypes });
  });

// Validates (bip39 checksum) and derives every chain for each raw line, split across 2-4 background
// worker threads (never the main thread). Returns one entry per line: null for an invalid phrase, or
// the list of derived chain entries. Caller is responsible for exact-duplicate dedup before calling.
export async function validateAndDeriveBatch(lines, allowedTypes) {
  const workers = getPool();
  if (workers) {
    try {
      const size = Math.ceil(lines.length / workers.length);
      const parts = [];
      for (let i = 0; i < lines.length; i += size) parts.push(lines.slice(i, i + size));
      const out = await Promise.all(parts.map((part, k) => runOnLines(workers[k % workers.length], part, allowedTypes)));
      return out.flat();
    } catch {
      /* fall through to main thread */
    }
  }
  return Promise.all(
    lines.map(async (line) => {
      const words = line.split(" ");
      if (words.length !== 12 || !isValidMnemonic(line)) return null;
      return deriveAllChainsAtAsync(line, 0, allowedTypes);
    })
  );
}

// Derives many account indices of a single, already-validated phrase (the "uma frase, várias contas" tab),
// split across the same worker pool instead of looping synchronously on the main thread.
export async function deriveIndicesBatch(phrase, indices, allowedTypes) {
  const workers = getPool();
  if (workers) {
    try {
      const size = Math.ceil(indices.length / workers.length);
      const parts = [];
      for (let i = 0; i < indices.length; i += size) parts.push(indices.slice(i, i + size));
      const out = await Promise.all(parts.map((part, k) => runOnIndices(workers[k % workers.length], phrase, part, allowedTypes)));
      return out.flat();
    } catch {
      /* fall through to main thread */
    }
  }
  return Promise.all(indices.map((idx) => deriveAllChainsAtAsync(phrase, idx, allowedTypes)));
}
