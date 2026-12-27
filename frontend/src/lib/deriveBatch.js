import { deriveAllChainsAtAsync } from "./mnemonic";

let pool = null;
let seq = 0;
const pending = new Map();

function getPool() {
  if (pool !== null) return pool || null;
  try {
    const n = Math.max(1, Math.min(6, (navigator.hardwareConcurrency || 4) - 1));
    pool = Array.from({ length: n }, () => {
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
  } catch {
    pool = false;
  }
  return pool || null;
}

const runOn = (w, phrases, allowedTypes) =>
  new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    w.postMessage({ id, phrases, allowedTypes });
  });

// Derives all chains for each phrase, spread across background threads; returns one address list per phrase (same order).
export async function deriveBatch(phrases, allowedTypes) {
  const workers = getPool();
  if (workers) {
    try {
      const size = Math.ceil(phrases.length / workers.length);
      const parts = [];
      for (let i = 0; i < phrases.length; i += size) parts.push(phrases.slice(i, i + size));
      const out = await Promise.all(parts.map((part, k) => runOn(workers[k % workers.length], part, allowedTypes)));
      return out.flat();
    } catch {
      /* fall through to main thread */
    }
  }
  return Promise.all(phrases.map((p) => deriveAllChainsAtAsync(p, 0, allowedTypes)));
}
