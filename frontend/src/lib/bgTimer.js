// Timers that keep their pace when the tab is hidden/minimized (main-thread setTimeout gets throttled to ~1/min).
let worker = null;
let seq = 0;
const pending = new Map();

function getWorker() {
  if (worker !== null) return worker || null;
  try {
    const src = "self.onmessage=e=>{const{id,ms}=e.data;setTimeout(()=>self.postMessage(id),ms)}";
    worker = new Worker(URL.createObjectURL(new Blob([src], { type: "application/javascript" })));
    worker.onmessage = (e) => {
      const done = pending.get(e.data);
      if (done) {
        pending.delete(e.data);
        done();
      }
    };
    worker.onerror = worker.onmessageerror = () => {
      worker = false;
      pending.forEach((done) => done());
      pending.clear();
    };
  } catch {
    worker = false;
  }
  return worker || null;
}

export function sleep(ms) {
  const w = getWorker();
  if (!w) return new Promise((r) => setTimeout(r, ms));
  return new Promise((resolve) => {
    const id = ++seq;
    pending.set(id, resolve);
    w.postMessage({ id, ms });
  });
}

// Chrome can fully freeze a background/minimized tab after a while, which stalls the import
// queue (no new file gets derived or submitted) until the user clicks back into it. Holding a Web
// Lock keeps the tab out of that freezing policy, so the queue keeps moving without needing focus.
// An AbortSignal only cancels a lock request that is still pending; once granted, the lock is held until
// the callback's promise settles — so we keep its resolver and settle it on release.
let keepAliveAbort = null;
let keepAliveRelease = null;
export function keepTabAlive() {
  if (keepAliveAbort || !("locks" in navigator)) return;
  keepAliveAbort = new AbortController();
  navigator.locks
    .request("import-queue-keep-alive", { signal: keepAliveAbort.signal }, () => new Promise((resolve) => { keepAliveRelease = resolve; }))
    .catch(() => {});
}
export function releaseTabAlive() {
  if (keepAliveAbort) {
    keepAliveAbort.abort();
    keepAliveAbort = null;
  }
  if (keepAliveRelease) {
    keepAliveRelease();
    keepAliveRelease = null;
  }
}

export function yieldToEventLoop() {
  return new Promise((resolve) => {
    const ch = new MessageChannel();
    ch.port1.onmessage = () => {
      ch.port1.close();
      resolve();
    };
    ch.port2.postMessage(0);
  });
}
