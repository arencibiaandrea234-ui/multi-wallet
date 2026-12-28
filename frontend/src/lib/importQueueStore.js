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
const STORAGE_KEY = "import_queue_v2";

// Raw file text never lives in this (lightweight) persisted state — see lib/importDB.js. A "queued" item
// just means its text is still in IndexedDB and derivation hasn't produced anything yet.
const loadQueue = () => {
  try {
    const raw = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || "[]");
    return raw.map((it) => {
      if (it.status === "done" || it.status === "error" || it.status === "cancelled") return it;
      if (it.status === "checking") return it; // backend jobs keep running regardless of this tab
      return { ...it, status: "queued", progress: null }; // was mid-derivation on reload: text is still in IndexedDB, restart it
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
  // One loop for every file being checked: a single batched request per tick instead of one request per file/job.
  const startPoller = async () => {
    if (pollerRef.current) return;
    pollerRef.current = true;
    try {
      while (true) {
        if (cancelledRef.current) break;
        const checking = queueRef.current.filter((it) => it.status === "checking" && it.progress?.jobIds?.length);
        if (checking.length === 0) break;
        const allJobIds = [...new Set(checking.flatMap((it) => it.progress.jobIds))];
        let byId;
        try {
          byId = await fetchJobsById(allJobIds);
        } catch {
          await sleep(POLL_MS * 3);
          continue;
        }
        const finished = [];
        const next = (it) => {
          if (it.status !== "checking") return it;
          const summary = summarizeJobs(it.progress.jobIds, byId);
          const merged = { ...it, progress: { ...it.progress, ...summary } };
          if (summary.status === "running") return merged;
          if (summary.status === "done") return { ...merged, status: "done" };
          if (summary.status === "cancelled") return { ...merged, status: "cancelled" };
          return { ...merged, status: "error", error: "Não foi possível completar a consulta." };
        };
        checking.forEach((it) => {
          const after = next(it);
          if (after.status !== "checking") finished.push(after);
        });
        finished.forEach(() => { activeCountRef.current = Math.max(0, activeCountRef.current - 1); });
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
    if (patch.status === "done" || patch.status === "error" || patch.status === "cancelled") {
      const current = queueRef.current.find((it) => it.id === id);
      if (current && current.status !== "done" && current.status !== "error" && current.status !== "cancelled") {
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
    let jobIds = [];
    let totalQueued = 0, totalDup = dup, totalInvalid = 0;
    for (let i = 0; i < toProcess.length; i += DERIVE_CHUNK) {
      if (isStopped(item.id)) { textCacheRef.current.delete(item.id); return; }
      const chunk = toProcess.slice(i, i + DERIVE_CHUNK);
      const results = await validateAndDeriveBatch(chunk, allowedTypes);
      if (isStopped(item.id)) { textCacheRef.current.delete(item.id); return; }
      const entries = [];
      results.forEach((list, k) => {
        if (!list) { totalInvalid++; return; }
        for (const e of list) { entries.push({ address: e.address, chain_type: e.chain_type, derivation_index: 0, label: `Frase ${batchTag} L${i + k + 1} ${e.labelTag}` }); phrasesByAddr.set(e.address, chunk[k]); }
      });
      const done = Math.min(i + DERIVE_CHUNK, toProcess.length);
      updateQueueItem(item.id, { progress: { label: `Derivando e enviando ${done} de ${toProcess.length}…`, pct: (done / toProcess.length) * 100 } });
      if (entries.length > 0) {
        try {
          const { job_id, queued, duplicates, invalid: invalidCount } = await api.bulkImport(entries);
          if (isStopped(item.id)) { textCacheRef.current.delete(item.id); await api.cancelImportJob(job_id).catch(() => {}); return; }
          jobIds.push(job_id);
          totalQueued += queued;
          totalDup += duplicates;
          totalInvalid += invalidCount;
          saveAddressPhrases(entries.map((en) => ({ address: en.address, phrase: phrasesByAddr.get(en.address) })));
          updateQueueItem(item.id, { status: "checking", result: { queued: totalQueued, duplicates: totalDup, invalid: totalInvalid }, progress: { jobIds: [...jobIds], total: totalQueued, processed: 0, with_balance: 0, status: "running", waiting: true } });
          startPoller(); // balance-checking runs on the server and doesn't block the rest of this file's derivation
        } catch (err) {
          if (!isStopped(item.id)) updateQueueItem(item.id, { status: "error", error: errMsg(err) });
          textCacheRef.current.delete(item.id);
          return;
        }
      }
      phrasesByAddr.clear(); // discard this sub-batch's phrases once submitted — never accumulate the whole file in memory
      await yieldToEventLoop();
    }
    textCacheRef.current.delete(item.id);
    deleteText(item.id); // fully derived and submitted: no longer needed to resume after a refresh
    const result = { queued: totalQueued, duplicates: totalDup, invalid: totalInvalid };
    if (jobIds.length === 0) {
      updateQueueItem(item.id, { status: "done", result, progress: { jobIds: [], total: 0, processed: 0, with_balance: 0, status: "done" } });
    }
  };

  const runQueue = async () => {
    if (runningRef.current) return;
    runningRef.current = true;
    try {
      while (true) {
        if (cancelledRef.current) break;
        const next = queueRef.current.find((it) => it.status === "queued");
        if (!next) break;
        await processQueueItem(next); // only derives + submits; balance-checking for this file keeps running in the background
      }
    } finally {
      runningRef.current = false;
    }
  };

  const resumedRef = useRef(false);
  useEffect(() => {
    if (resumedRef.current) return;
    resumedRef.current = true;
    if (queueRef.current.some((it) => it.status === "checking")) startPoller();
    if (queueRef.current.some((it) => it.status === "queued")) runQueue();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const addToQueue = (name, text) => {
    activeCountRef.current += 1;
    const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    textCacheRef.current.set(id, text);
    putText(id, text);
    const newItem = { id, name, status: "queued", progress: null, result: null, error: null };
    // Keep the ref in sync right away: when called after an await (e.g. file.text()), React may not
    // re-render before the setTimeout below fires, and runQueue would not see the new item.
    queueRef.current = [...queueRef.current, newItem];
    setQueue((q) => [...q, newItem]);
    setTimeout(runQueue, 0);
  };

  const togglePauseItem = async (itemId) => {
    const item = queueRef.current.find((it) => it.id === itemId);
    const jobIds = item?.progress?.jobIds;
    if (!jobIds?.length || item.status !== "checking") return;
    const paused = !item.progress?.paused;
    try {
      await Promise.all(jobIds.map((id) => (paused ? api.pauseImportJob(id) : api.resumeImportJob(id))));
      updateQueueItem(itemId, { progress: { ...item.progress, paused } });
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
    const wasActive = item.status !== "done" && item.status !== "error" && item.status !== "cancelled";
    queueRef.current = queueRef.current.filter((it) => it.id !== id);
    setQueue((q) => q.filter((it) => it.id !== id));
    if (wasActive) activeCountRef.current = Math.max(0, activeCountRef.current - 1);
    textCacheRef.current.delete(id);
    deleteText(id);
    const jobIds = item.progress?.jobIds;
    if (jobIds?.length) cancelJobs(jobIds);
  };

  const cancelItem = async (id) => {
    const item = queueRef.current.find((it) => it.id === id);
    if (!item || item.status !== "checking") return;
    const jobIds = item.progress?.jobIds || [];
    await cancelJobs(jobIds);
    activeCountRef.current = Math.max(0, activeCountRef.current - 1);
    updateQueueItem(id, { status: "cancelled" });
  };

  const clearAllQueue = () => {
    const jobIds = queueRef.current.flatMap((it) => it.progress?.jobIds || []);
    if (jobIds.length) cancelJobs(jobIds);
    activeCountRef.current = 0;
    queueRef.current = [];
    setQueue([]);
    clearAllTexts();
  };

  const clearFinishedFromQueue = () => setQueue((q) => q.filter((it) => !["done", "error", "cancelled"].includes(it.status)));

  const activeQueueCount = queue.filter((it) => !["done", "error", "cancelled"].includes(it.status)).length;

  // keep the tab out of Chrome's background-freeze policy while there is anything left to derive/submit/verify
  useEffect(() => {
    if (activeQueueCount > 0) keepTabAlive();
    else releaseTabAlive();
  }, [activeQueueCount]);

  const value = { queue, activeQueueCount, addToQueue, removeFromQueue, cancelItem, clearFinishedFromQueue, clearAllQueue, togglePauseItem };
  return <ImportQueueContext.Provider value={value}>{children}</ImportQueueContext.Provider>;
}

export function useImportQueue() {
  const ctx = useContext(ImportQueueContext);
  if (!ctx) throw new Error("useImportQueue must be used within an ImportQueueProvider");
  return ctx;
}
