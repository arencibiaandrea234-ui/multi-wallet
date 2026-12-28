import { createContext, useContext, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { validateAndDeriveBatch } from "@/lib/deriveBatch";
import { splitPhraseLines } from "@/lib/mnemonic";
import { useAuth } from "@/components/AuthGate";
import { putText, getText, deleteText, clearAllTexts } from "@/lib/importDB";
import { submitEntriesStreaming, fetchJobsById, summarizeJobs, cancelJobs } from "@/lib/multiJobScan";

import { saveAddressPhrases } from "@/lib/seedSession";
import { sleep, yieldToEventLoop, keepTabAlive, releaseTabAlive } from "@/lib/bgTimer";

export const MAX_WALLETS = 8000;
const STORAGE_KEY = "import_queue_v3";
const PAUSE_ALL_KEY = "import_all_paused_v1";

// Raw file text never lives in this (lightweight) persisted state — see lib/importDB.js. A "queued" item
// just means its text is still in IndexedDB and derivation hasn't produced anything yet.
const loadQueue = () => {
  try {
    const raw = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || "[]");
    return raw.map((it) => {
      if (it.status === "done" || it.status === "error" || it.status === "cancelled") return it;
      if (it.status === "checking") return it; // backend jobs keep running regardless of this tab
      // was mid-derivation on reload: text is still in IndexedDB, restart it (its half-sent jobs get cancelled on mount)
      return { ...it, status: "queued", progress: null, stats: null, jobIds: [], staleJobIds: it.jobIds || [] };
    });
  } catch {
    return [];
  }
};

const saveQueue = (queue) => {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(queue));
  } catch {
    // storage full or unavailable: queue just won't survive a refresh
  }
};

// Used on logout (from outside the provider, which unmounts right away) so a leftover queue from one
// account never resumes and submits/polls using the next account's session in the same tab.
export const clearImportQueueStorage = () => {
  try {
    sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore
  }
  clearAllTexts();
};
const POLL_MS = 1200;
const DERIVE_CHUNK = 150; // phrases per worker round-trip + submit sub-batch
// Derivation and balance checking are independent: derivation flows file after file and only pauses if the
// total backlog of unchecked jobs (all files together, ~150 phrases each) reaches this safety buffer, so
// the server queue and memory can never grow without bound.
const MAX_PENDING_JOBS_TOTAL = 40;
const isFinal = (st) => st === "done" || st === "error" || st === "cancelled";

const ImportQueueContext = createContext(null);

// Lives above <Routes> in App.js so the queue keeps running and keeps its state
// when the user navigates away from /import and comes back later.
export function ImportQueueProvider({ children }) {
  const qc = useQueryClient();
  const { allowedTypes = null } = useAuth() || {};
  const lastRefreshRef = useRef(0);
  const refreshData = (force) => {
    const now = Date.now();
    if (!force && now - lastRefreshRef.current < 5000) return;
    lastRefreshRef.current = now;
    qc.invalidateQueries({ queryKey: ["portfolio"] });
    qc.invalidateQueries({ queryKey: ["wallets-page"] });
  };
  const [queue, setQueue] = useState(loadQueue);
  const queueRef = useRef(queue);
  queueRef.current = queue;
  // "Pausar tudo": freezes derivation (no more CPU/worker work and no new chunks submitted) and pauses
  // every in-flight server job (checking or still waiting its FIFO turn), so the API key stops being used
  // at all — gives the user time to swap a key about to run out of quota without losing queue state.
  const [allPaused, setAllPaused] = useState(() => sessionStorage.getItem(PAUSE_ALL_KEY) === "1");
  const allPausedRef = useRef(allPaused);
  allPausedRef.current = allPaused;
  useEffect(() => { sessionStorage.setItem(PAUSE_ALL_KEY, allPaused ? "1" : "0"); }, [allPaused]);
  const runningRef = useRef(false);
  const activeCountRef = useRef(queue.filter((it) => it.status !== "done" && it.status !== "error" && it.status !== "cancelled").length);
  const cancelledRef = useRef(false); // whole-provider teardown (logout/account switch), not a per-item cancel
  const textCacheRef = useRef(new Map()); // same-session fast path so a just-added file never waits on an IndexedDB round trip
  // The provider unmounts the instant AuthGate logs out, but any derive/submit/poll loop already in
  // flight is a plain async function with no cancellation of its own — without this flag it would keep
  // running and send its next request (bulkImport, importJobs poll) with whichever account logs in next.
  useEffect(() => {
    cancelledRef.current = false;
    return () => { cancelledRef.current = true; releaseTabAlive(); };
  }, []);
  useEffect(() => {
    const t = setTimeout(() => saveQueue(queue), 400);
    return () => clearTimeout(t);
  }, [queue]);

  const pollerRef = useRef(false);
  // One loop for every file with server jobs: a single batched request per tick for all of them.
  const startPoller = async () => {
    if (pollerRef.current) return;
    pollerRef.current = true;
    try {
      while (true) {
        if (cancelledRef.current) break;
        const tracked = queueRef.current.filter((it) => (it.status === "checking" || it.status === "deriving") && it.jobIds?.length);
        if (tracked.length === 0) break;
        const allJobIds = [...new Set(tracked.flatMap((it) => it.jobIds))];
        let byId;
        try {
          byId = await fetchJobsById(allJobIds);
        } catch {
          await sleep(POLL_MS * 3);
          continue;
        }
        const finished = [];
        const requested = new Set(allJobIds);
        const next = (it) => {
          if ((it.status !== "checking" && it.status !== "deriving") || !it.jobIds?.length) return it;
          if (it.jobIds.some((id) => !requested.has(id))) return it; // job submitted after this fetch started: wait for the next tick
          const stats = summarizeJobs(it.jobIds, byId);
          const merged = { ...it, stats };
          if (it.status === "deriving" || stats.status === "running") return merged; // only a fully-submitted file can finish
          if (stats.status === "done") return { ...merged, status: "done" };
          if (stats.status === "cancelled") return { ...merged, status: "cancelled" };
          return { ...merged, status: "error", error: "Não foi possível completar a consulta." };
        };
        tracked.forEach((it) => {
          const after = next(it);
          if (isFinal(after.status)) finished.push(after);
        });
        finished.forEach(() => { activeCountRef.current = Math.max(0, activeCountRef.current - 1); });
        queueRef.current = queueRef.current.map(next);
        setQueue((q) => q.map(next));
        if (finished.length > 0) {
          refreshData(true);
          const ok = finished.filter((it) => it.status === "done");
          if (ok.length === 1) toast.success(`${ok[0].name}: importação concluída`);
          else if (ok.length > 1) toast.success(`${ok.length} arquivos concluídos`);
        } else {
          refreshData(false);
        }
        await sleep(Math.min(5000, POLL_MS + allJobIds.length * 10));
      }
    } finally {
      pollerRef.current = false;
    }
  };

  const updateQueueItem = (id, patch) => {
    if (isFinal(patch.status)) {
      const current = queueRef.current.find((it) => it.id === id);
      if (current && !isFinal(current.status)) {
        activeCountRef.current = Math.max(0, activeCountRef.current - 1);
      }
      refreshData(true);
    }
    queueRef.current = queueRef.current.map((it) => (it.id === id ? { ...it, ...patch } : it));
    setQueue((q) => q.map((it) => (it.id === id ? { ...it, ...patch } : it)));
  };

  const isStopped = (id) => cancelledRef.current || queueRef.current.find((it) => it.id === id) === undefined;

  const processQueueItem = async (item) => {
    const text = textCacheRef.current.get(item.id) ?? (await getText(item.id));
    if (text == null) {
      updateQueueItem(item.id, { status: "error", error: "Arquivo não disponível (dados perdidos ao recarregar). Envie de novo." });
      return;
    }
    updateQueueItem(item.id, { status: "deriving", progress: { label: "Lendo frases…", pct: 0 } });
    const itemLines = splitPhraseLines(text);
    const seen = new Set();
    const toProcess = [];
    let dup = 0;
    for (const l of itemLines) {
      if (toProcess.length >= MAX_WALLETS) break;
      if (seen.has(l)) { dup++; continue; }
      seen.add(l);
      toProcess.push(l);
    }
    if (toProcess.length === 0) {
      textCacheRef.current.delete(item.id);
      deleteText(item.id);
      updateQueueItem(item.id, { status: "error", error: "Nenhuma frase de 12 palavras encontrada neste arquivo." });
      return;
    }
    const batchTag = new Date().toISOString().slice(5, 16).replace("T", " ");
    const phrasesByAddr = new Map();
    const jobIds = [];
    let totalQueued = 0, totalDup = dup, totalInvalid = 0;
    const abort = () => { textCacheRef.current.delete(item.id); };
    const pendingJobs = () => queueRef.current.reduce((n, it) => (it.jobIds?.length && !isFinal(it.status) ? n + (it.stats?.running ?? it.jobIds.length) : n), 0);
    for (let i = 0; i < toProcess.length; i += DERIVE_CHUNK) {
      if (isStopped(item.id)) return abort();
      // "Pausar tudo": hold off deriving/submitting more until the user resumes
      while (allPausedRef.current) {
        if (isStopped(item.id)) return abort();
        await sleep(POLL_MS);
      }
      // only pause if the whole backlog of unchecked jobs hit the safety buffer
      while (pendingJobs() >= MAX_PENDING_JOBS_TOTAL) {
        if (isStopped(item.id)) return abort();
        await sleep(POLL_MS);
      }
      const chunk = toProcess.slice(i, i + DERIVE_CHUNK);
      const results = await validateAndDeriveBatch(chunk, allowedTypes);
      if (isStopped(item.id)) return abort();
      const entries = [];
      results.forEach((list, k) => {
        if (!list) { totalInvalid++; return; }
        for (const e of list) { entries.push({ address: e.address, chain_type: e.chain_type, derivation_index: 0, label: `Frase ${batchTag} L${i + k + 1} ${e.labelTag}` }); phrasesByAddr.set(e.address, chunk[k]); }
      });
      const done = Math.min(i + DERIVE_CHUNK, toProcess.length);
      updateQueueItem(item.id, { progress: { label: `Derivando e enviando ${done} de ${toProcess.length} frases…`, pct: (done / toProcess.length) * 100 } });
      if (entries.length > 0) {
        try {
          const { job_id, queued, duplicates, invalid: invalidCount } = await api.bulkImport(entries);
          if (isStopped(item.id)) { abort(); await api.cancelImportJob(job_id).catch(() => {}); return; }
          if (allPausedRef.current) await api.pauseImportJob(job_id).catch(() => {}); // pause landed while this chunk's bulkImport was in flight
          jobIds.push(job_id);
          totalQueued += queued;
          totalDup += duplicates;
          totalInvalid += invalidCount;
          saveAddressPhrases(entries.map((en) => ({ address: en.address, phrase: phrasesByAddr.get(en.address) })));
          updateQueueItem(item.id, { jobIds: [...jobIds], result: { queued: totalQueued, duplicates: totalDup, invalid: totalInvalid } });
          startPoller(); // verification of what's been sent already runs on the server while the rest is derived
        } catch (err) {
          if (!isStopped(item.id)) {
            if (jobIds.length) cancelJobs(jobIds);
            updateQueueItem(item.id, { status: "error", error: errMsg(err) });
          }
          return abort();
        }
      }
      phrasesByAddr.clear(); // discard this sub-batch's phrases once submitted — never accumulate the whole file in memory
      await yieldToEventLoop();
    }
    abort();
    deleteText(item.id); // fully derived and submitted: no longer needed to resume after a refresh
    const result = { queued: totalQueued, duplicates: totalDup, invalid: totalInvalid };
    if (jobIds.length === 0) {
      updateQueueItem(item.id, { status: "done", result, stats: { total: 0, processed: 0, with_balance: 0, running: 0 } });
    } else {
      updateQueueItem(item.id, { status: "checking", result, progress: null }); // all sent: now just waiting for the server to finish checking
      startPoller();
    }
  };

  const runQueue = async () => {
    if (runningRef.current) return;
    runningRef.current = true;
    try {
      while (true) {
        if (cancelledRef.current) break;
        if (allPausedRef.current) { await sleep(POLL_MS); continue; }
        const next = queueRef.current.find((it) => it.status === "queued");
        if (!next) break;
        await processQueueItem(next); // only derives + submits; balance-checking keeps running in the background
      }
    } finally {
      runningRef.current = false;
    }
  };

  const resumedRef = useRef(false);
  useEffect(() => {
    if (resumedRef.current) return;
    resumedRef.current = true;
    const stale = queueRef.current.flatMap((it) => it.staleJobIds || []);
    if (stale.length) {
      cancelJobs(stale);
      queueRef.current = queueRef.current.map((it) => ({ ...it, staleJobIds: undefined }));
      setQueue(queueRef.current);
    }
    if (queueRef.current.some((it) => it.jobIds?.length && it.status === "checking")) startPoller();
    if (queueRef.current.some((it) => it.status === "queued")) runQueue();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const addToQueue = (name, text) => {
    activeCountRef.current += 1;
    const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    textCacheRef.current.set(id, text);
    putText(id, text);
    const newItem = { id, name, status: "queued", progress: null, stats: null, jobIds: [], result: null, error: null };
    // Keep the ref in sync right away: when called after an await (e.g. file.text()), React may not
    // re-render before the setTimeout below fires, and runQueue would not see the new item.
    queueRef.current = [...queueRef.current, newItem];
    setQueue((q) => [...q, newItem]);
    setTimeout(runQueue, 0);
  };

  const togglePauseItem = async (itemId) => {
    const item = queueRef.current.find((it) => it.id === itemId);
    const jobIds = item?.jobIds;
    if (!jobIds?.length || item.status !== "checking") return;
    const paused = !item.stats?.paused;
    try {
      await Promise.all(jobIds.map((id) => (paused ? api.pauseImportJob(id) : api.resumeImportJob(id)).catch(() => {})));
      updateQueueItem(itemId, { stats: { ...item.stats, paused } });
    } catch (err) {
      toast.error(errMsg(err));
    }
  };

  // Stops this file for good: tells any in-flight derivation loop to stop (no more Alchemy-bound
  // bulkImport calls), cancels every backend job already created for it (stops consuming Alchemy right
  // away), drops its raw text, and removes it from the list.
  const removeFromQueue = async (id) => {
    const item = queueRef.current.find((it) => it.id === id);
    if (!item) return;
    const wasActive = !isFinal(item.status);
    queueRef.current = queueRef.current.filter((it) => it.id !== id);
    setQueue((q) => q.filter((it) => it.id !== id));
    if (wasActive) activeCountRef.current = Math.max(0, activeCountRef.current - 1);
    textCacheRef.current.delete(id);
    deleteText(id);
    if (item.jobIds?.length) cancelJobs(item.jobIds);
  };

  const cancelItem = async (id) => {
    const item = queueRef.current.find((it) => it.id === id);
    if (!item || item.status !== "checking") return;
    await cancelJobs(item.jobIds || []);
    activeCountRef.current = Math.max(0, activeCountRef.current - 1);
    updateQueueItem(id, { status: "cancelled" });
  };

  const clearAllQueue = () => {
    api.cancelAllImportJobs().catch(() => {}); // also stops orphaned jobs from a lost/older queue, not just the ones listed here
    activeCountRef.current = 0;
    queueRef.current = [];
    setQueue([]);
    clearAllTexts();
  };

  const clearFinishedFromQueue = () => {
    queueRef.current = queueRef.current.filter((it) => !isFinal(it.status));
    setQueue(queueRef.current);
  };

  // Pauses every server job already created (checking or still waiting its FIFO turn) and freezes
  // derivation: no Alchemy call happens anywhere in the queue until resumeAllQueue is called.
  const pauseAllQueue = async () => {
    allPausedRef.current = true; // set synchronously so an in-flight bulkImport's post-await check sees it right away
    setAllPaused(true);
    const jobIds = [...new Set(queueRef.current.filter((it) => it.jobIds?.length && !isFinal(it.status)).flatMap((it) => it.jobIds))];
    if (jobIds.length) {
      await Promise.all(jobIds.map((id) => api.pauseImportJob(id).catch(() => {})));
      queueRef.current = queueRef.current.map((it) => (it.jobIds?.length && !isFinal(it.status) && it.stats ? { ...it, stats: { ...it.stats, paused: true } } : it));
      setQueue(queueRef.current);
    }
  };

  const resumeAllQueue = async () => {
    allPausedRef.current = false;
    const jobIds = [...new Set(queueRef.current.filter((it) => it.jobIds?.length && !isFinal(it.status)).flatMap((it) => it.jobIds))];
    if (jobIds.length) await Promise.all(jobIds.map((id) => api.resumeImportJob(id).catch(() => {})));
    setAllPaused(false);
    queueRef.current = queueRef.current.map((it) => (it.jobIds?.length && !isFinal(it.status) && it.stats ? { ...it, stats: { ...it.stats, paused: false } } : it));
    setQueue(queueRef.current);
    runQueue();
  };

  const activeQueueCount = queue.filter((it) => !isFinal(it.status)).length;

  // keep the tab out of Chrome's background-freeze policy while there is anything left to derive/submit/verify
  useEffect(() => {
    if (activeQueueCount > 0) keepTabAlive();
    else releaseTabAlive();
  }, [activeQueueCount]);

  const value = { queue, activeQueueCount, addToQueue, removeFromQueue, cancelItem, clearFinishedFromQueue, clearAllQueue, togglePauseItem, allPaused, pauseAllQueue, resumeAllQueue };
  return <ImportQueueContext.Provider value={value}>{children}</ImportQueueContext.Provider>;
}

export function useImportQueue() {
  const ctx = useContext(ImportQueueContext);
  if (!ctx) throw new Error("useImportQueue must be used within an ImportQueueProvider");
  return ctx;
}
