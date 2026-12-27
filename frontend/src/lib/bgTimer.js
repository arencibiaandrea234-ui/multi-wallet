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
