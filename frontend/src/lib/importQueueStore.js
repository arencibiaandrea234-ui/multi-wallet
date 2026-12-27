import { createContext, useContext, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { deriveAllChainsAt, isValidMnemonic, splitPhraseLines } from "@/lib/mnemonic";
import { useAuth } from "@/components/AuthGate";

const ALLOWED_TYPES_BY_SCOPE = { btc_eth: ["evm", "bitcoin"] };
import { saveAddressPhrases } from "@/lib/seedSession";
import { sleep, yieldToEventLoop } from "@/lib/bgTimer";

export const MAX_WALLETS = 8000;
export const PAUSE_SECONDS = 15;
const STORAGE_KEY = "import_queue_v1";

const loadQueue = () => {
  try {
    const raw = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || "[]");
    return raw.map((it) => {
      if (it.status === "done" || it.status === "error") return it;
      if (it.status === "checking" && it.progress?.id) return it;
      return { ...it, status: "queued", progress: null };
    });
  } catch {
    return [];
  }
};

const saveQueue = (queue) => {
  try {
    const slim = queue.map((it) => (it.status === "done" || it.status === "error" ? { ...it, text: "" } : it));
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(slim));
  } catch {
    // storage full or unavailable: queue just won't survive a refresh
  }
};
const POLL_MS = 1200;

const ImportQueueContext = createContext(null);

// Lives above <Routes> in App.js so the queue keeps running and keeps its state
// when the user navigates away from /import and comes back later.
export function ImportQueueProvider({ children }) {
  const qc = useQueryClient();
  const { networkScope } = useAuth() || {};
  const allowedTypes = ALLOWED_TYPES_BY_SCOPE[networkScope] || null;
  const lastRefreshRef = useRef(0);
  const refreshData = (force) => {
    const now = Date.now();
    if (!force && now - lastRefreshRef.current < 5000) return;
    lastRefreshRef.current = now;
    qc.invalidateQueries({ queryKey: ["portfolio"] });
    qc.invalidateQueries({ queryKey: ["wallets-page"] });
  };
  const [queue, setQueue] = useState(loadQueue);
  const [pauseSecondsLeft, setPauseSecondsLeft] = useState(null);
  const queueRef = useRef(queue);
  queueRef.current = queue;
  const runningRef = useRef(false);
  const activeCountRef = useRef(queue.filter((it) => it.status !== "done" && it.status !== "error").length);
  useEffect(() => saveQueue(queue), [queue]);

  const poll = (jobId, onTick) =>
    new Promise((resolve, reject) => {
      const tick = async () => {
        try {
          const job = await api.importJob(jobId);
          onTick(job);
          if (job.status === "running") sleep(POLL_MS).then(tick);
          else resolve(job);
        } catch (err) {
          reject(err);
        }
      };
      tick();
    });

  const updateQueueItem = (id, patch) => {
    if (patch.status === "done" || patch.status === "error") {
      const current = queueRef.current.find((it) => it.id === id);
      if (current && current.status !== "done" && current.status !== "error") {
        activeCountRef.current = Math.max(0, activeCountRef.current - 1);
      }
      refreshData(true);
    }
    setQueue((q) => q.map((it) => (it.id === id ? { ...it, ...patch } : it)));
  };

  const pauseBeforeNext = async () => {
    const end = Date.now() + PAUSE_SECONDS * 1000;
    while (Date.now() < end && queueRef.current.some((it) => it.status === "queued")) {
      setPauseSecondsLeft(Math.ceil((end - Date.now()) / 1000));
      await sleep(Math.min(1000, Math.max(50, end - Date.now())));
    }
    setPauseSecondsLeft(null);
  };

  const processQueueItem = async (item) => {
    updateQueueItem(item.id, { status: "deriving", progress: { label: "Lendo frases…" } });
    const itemLines = splitPhraseLines(item.text);
    const seen = new Set();
    const valid = [];
    let invalid = 0;
    let dup = 0;
    itemLines.forEach((l, lineIndex) => {
      const w = l.split(" ").length;
      if (w !== 12 || !isValidMnemonic(l)) {
        invalid++;
        return;
      }
      if (seen.has(l)) {
        dup++;
        return;
      }
      seen.add(l);
      valid.push({ phrase: l, lineNumber: lineIndex + 1 });
    });
    if (valid.length === 0) {
      updateQueueItem(item.id, { status: "error", error: "Nenhuma frase válida de 12 palavras encontrada neste arquivo." });
      return;
    }
    const toProcess = valid.slice(0, MAX_WALLETS);
    const batchTag = new Date().toISOString().slice(5, 16).replace("T", " ");
    const entries = [];
    for (let i = 0; i < toProcess.length; i++) {
      const phrase = toProcess[i].phrase;
      const lineNumber = toProcess[i].lineNumber;
      for (const e of deriveAllChainsAt(phrase, 0, allowedTypes)) entries.push({ ...e, phrase, lineNumber });
      if (i % 40 === 0) {
        updateQueueItem(item.id, { progress: { label: `Derivando ${i + 1} de ${toProcess.length}…`, pct: (i / toProcess.length) * 100 } });
        await yieldToEventLoop();
      }
    }
    updateQueueItem(item.id, { status: "importing", progress: { label: `Enviando ${entries.length} carteiras…`, pct: 100 } });
    let job_id, queued, duplicates, invalidCount;
    try {
      ({ job_id, queued, duplicates, invalid: invalidCount } = await api.bulkImport(
        entries.map((en) => ({
          address: en.address,
          chain_type: en.chain_type,
          derivation_index: 0,
          label: `Frase ${batchTag} L${en.lineNumber} ${en.labelTag}`,
        }))
      ));
    } catch (err) {
      updateQueueItem(item.id, { status: "error", error: errMsg(err) });
      return;
    }
    saveAddressPhrases(entries.map((en) => ({ address: en.address, phrase: en.phrase })));
    const totalInvalid = invalidCount + invalid;
    const totalDup = duplicates + dup;
    const result = { queued, duplicates: totalDup, invalid: totalInvalid };
    updateQueueItem(item.id, { status: "checking", result, progress: { id: job_id, total: queued, processed: 0, status: queued ? "running" : "done" } });
    await watchJob(item, job_id, queued, result);
  };

  const watchJob = async (item, jobId, queued, result) => {
    try {
      const job = queued ? await poll(jobId, (p) => { updateQueueItem(item.id, { progress: p }); refreshData(false); }) : await api.importJob(jobId);
      updateQueueItem(item.id, { status: "done", progress: job, result });
      toast.success(`${item.name}: importação concluída`);
    } catch (err) {
      updateQueueItem(item.id, { status: "error", error: errMsg(err) });
    }
  };

  const runQueue = async () => {
    if (runningRef.current) return;
    runningRef.current = true;
    try {
      while (true) {
        const next = queueRef.current.find((it) => it.status === "queued");
        if (!next) break;
        await processQueueItem(next);
        if (queueRef.current.some((it) => it.status === "queued")) await pauseBeforeNext();
      }
    } finally {
      runningRef.current = false;
    }
  };

  const resumedRef = useRef(false);
  useEffect(() => {
    if (resumedRef.current) return;
    resumedRef.current = true;
    const checking = queueRef.current.filter((it) => it.status === "checking");
    if (checking.length === 0 && !queueRef.current.some((it) => it.status === "queued")) return;
    (async () => {
      runningRef.current = true;
      try {
        for (const it of checking) await watchJob(it, it.progress.id, it.result?.queued ?? it.progress.total, it.result);
        if (checking.length && queueRef.current.some((it) => it.status === "queued")) await pauseBeforeNext();
      } finally {
        runningRef.current = false;
      }
      runQueue();
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const addToQueue = (name, text) => {
    activeCountRef.current += 1;
    const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const newItem = { id, name, text, status: "queued", progress: null, result: null, error: null };
    // Keep the ref in sync right away: when called after an await (e.g. file.text()), React may not
    // re-render before the setTimeout below fires, and runQueue would not see the new item.
    queueRef.current = [...queueRef.current, newItem];
    setQueue((q) => [...q, newItem]);
    setTimeout(runQueue, 0);
  };

  const togglePauseItem = async (itemId) => {
    const item = queueRef.current.find((it) => it.id === itemId);
    const jobId = item?.progress?.id;
    if (!jobId || item.status !== "checking") return;
    const paused = !item.progress?.paused;
    try {
      const job = paused ? await api.pauseImportJob(jobId) : await api.resumeImportJob(jobId);
      updateQueueItem(itemId, { progress: job });
    } catch (err) {
      toast.error(errMsg(err));
    }
  };

  const removeFromQueue = (id) => {
    const item = queueRef.current.find((it) => it.id === id);
    if (item && item.status !== "done" && item.status !== "error") {
      activeCountRef.current = Math.max(0, activeCountRef.current - 1);
    }
    setQueue((q) => q.filter((it) => it.id !== id));
  };

  const clearAllQueue = () => {
    activeCountRef.current = 0;
    queueRef.current = [];
    setQueue([]);
  };

  const clearFinishedFromQueue = () => setQueue((q) => q.filter((it) => it.status !== "done" && it.status !== "error"));

  const activeQueueCount = queue.filter((it) => it.status !== "done" && it.status !== "error").length;

  const value = { queue, pauseSecondsLeft, activeQueueCount, addToQueue, removeFromQueue, clearFinishedFromQueue, clearAllQueue, togglePauseItem };
  return <ImportQueueContext.Provider value={value}>{children}</ImportQueueContext.Provider>;
}

export function useImportQueue() {
  const ctx = useContext(ImportQueueContext);
  if (!ctx) throw new Error("useImportQueue must be used within an ImportQueueProvider");
  return ctx;
}
