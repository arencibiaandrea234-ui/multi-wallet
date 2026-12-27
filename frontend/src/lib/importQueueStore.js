import { createContext, useContext, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { deriveBatch } from "@/lib/deriveBatch";
import { isValidMnemonic, splitPhraseLines } from "@/lib/mnemonic";
import { useAuth } from "@/components/AuthGate";

const ALLOWED_TYPES_BY_SCOPE = { btc_eth: ["evm", "bitcoin"] };
import { saveAddressPhrases } from "@/lib/seedSession";
import { sleep, yieldToEventLoop, keepTabAlive, releaseTabAlive } from "@/lib/bgTimer";

export const MAX_WALLETS = 8000;
export const PAUSE_SECONDS = 15;
const STORAGE_KEY = "import_queue_v1";

const loadQueue = () => {
  try {
    const raw = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || "[]");
    return raw.map((it) => {
      if (it.status === "done" || it.status === "error") return it;
      if (it.status === "checking" && it.progress?.id) return it;
      if (!it.text) return { ...it, status: "error", progress: null, error: "Interrompido ao recarregar a página. Envie o arquivo de novo (o que já foi enviado não duplica)." };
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

// Used on logout (from outside the provider, which unmounts right away) so a leftover queue from one
// account never resumes and submits/polls using the next account's session in the same tab.
export const clearImportQueueStorage = () => {
  try {
    sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore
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
  const cancelledRef = useRef(false);
  // The provider unmounts the instant AuthGate logs out, but any derive/submit/poll loop already in
  // flight is a plain async function with no cancellation of its own — without this flag it would keep
  // running and send its next request (bulkImport, importJobs poll) with whichever account logs in next.
  // Reset on (re)mount: React StrictMode (dev) runs mount -> cleanup -> mount, and refs survive that
  // cycle, so without this the flag stayed true forever and no queued item ever started.
  useEffect(() => {
    cancelledRef.current = false;
    return () => { cancelledRef.current = true; releaseTabAlive(); };
  }, []);
  useEffect(() => {
    const t = setTimeout(() => saveQueue(queue), 800);
    return () => clearTimeout(t);
  }, [queue]);

  const pollerRef = useRef(false);
  // One loop for every file being checked: a single batched request per tick instead of one request per file.
  const startPoller = async () => {
    if (pollerRef.current) return;
    pollerRef.current = true;
    try {
      while (true) {
        if (cancelledRef.current) break;
        const checking = queueRef.current.filter((it) => it.status === "checking" && it.progress?.id);
        if (checking.length === 0) break;
        const byId = {};
        try {
          for (let i = 0; i < checking.length; i += 100) {
            const jobs = await api.importJobs(checking.slice(i, i + 100).map((it) => it.progress.id));
            jobs.forEach((j) => { byId[j.id] = j; });
          }
        } catch {
          await sleep(POLL_MS * 3);
          continue;
        }
        const finished = [];
        const polled = new Set(checking.map((it) => it.progress.id));
        const next = (it) => {
          if (it.status !== "checking" || !it.progress?.id || !polled.has(it.progress.id)) return it;
          const job = byId[it.progress.id];
          if (!job) return { ...it, status: "error", error: "Importação não encontrada." };
          if (job.status === "running") return { ...it, progress: job };
          if (job.status === "done") return { ...it, status: "done", progress: job };
          return { ...it, status: "error", progress: job, error: "Não foi possível completar a consulta." };
        };
        checking.forEach((it) => {
          const after = next(it);
          if (after.status !== "checking") finished.push(after);
        });
        finished.forEach((it) => { activeCountRef.current = Math.max(0, activeCountRef.current - 1); });
        setQueue((q) => q.map(next));
        if (finished.length > 0) {
          refreshData(true);
          const ok = finished.filter((it) => it.status === "done");
          if (ok.length === 1) toast.success(`${ok[0].name}: importação concluída`);
          else if (ok.length > 1) toast.success(`${ok.length} arquivos concluídos`);
        } else {
          refreshData(false);
        }
        await sleep(Math.min(5000, POLL_MS + checking.length * 15));
      }
    } finally {
      pollerRef.current = false;
    }
  };

  const updateQueueItem = (id, patch) => {
    if (patch.status === "done" || patch.status === "error") {
      const current = queueRef.current.find((it) => it.id === id);
      if (current && current.status !== "done" && current.status !== "error") {
        activeCountRef.current = Math.max(0, activeCountRef.current - 1);
      }
      refreshData(true);
    }
    queueRef.current = queueRef.current.map((it) => (it.id === id ? { ...it, ...patch } : it));
    setQueue((q) => q.map((it) => (it.id === id ? { ...it, ...patch } : it)));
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
    const CHUNK = 120;
    for (let i = 0; i < toProcess.length; i += CHUNK) {
      if (cancelledRef.current) return;
      const chunk = toProcess.slice(i, i + CHUNK);
      const results = await deriveBatch(chunk.map((c) => c.phrase), allowedTypes);
      if (cancelledRef.current) return;
      results.forEach((list, k) => {
        for (const e of list) entries.push({ ...e, phrase: chunk[k].phrase, lineNumber: chunk[k].lineNumber });
      });
      const done = Math.min(i + CHUNK, toProcess.length);
      updateQueueItem(item.id, { progress: { label: `Derivando ${done} de ${toProcess.length}…`, pct: (done / toProcess.length) * 100 } });
      await yieldToEventLoop();
    }
    if (cancelledRef.current) return;
    updateQueueItem(item.id, { status: "importing", text: "", progress: { label: `Enviando ${entries.length} carteiras…`, pct: 100 } });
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
      if (!cancelledRef.current) updateQueueItem(item.id, { status: "error", error: errMsg(err) });
      return;
    }
    if (cancelledRef.current) return; // account switched mid-submit: don't leak phrases/state into the next account
    saveAddressPhrases(entries.map((en) => ({ address: en.address, phrase: en.phrase })));
    const totalInvalid = invalidCount + invalid;
    const totalDup = duplicates + dup;
    const result = { queued, duplicates: totalDup, invalid: totalInvalid };
    if (!queued) {
      updateQueueItem(item.id, { status: "done", result, progress: { id: job_id, total: 0, processed: 0, status: "done" } });
      return;
    }
    updateQueueItem(item.id, { status: "checking", result, progress: { id: job_id, total: queued, processed: 0, status: "running", waiting: true } });
    startPoller(); // balance-checking runs on the server and doesn't block the next file's derivation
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

  // keep the tab out of Chrome's background-freeze policy while there is anything left to derive/submit/verify
  useEffect(() => {
    if (activeQueueCount > 0) keepTabAlive();
    else releaseTabAlive();
  }, [activeQueueCount]);

  const value = { queue, pauseSecondsLeft, activeQueueCount, addToQueue, removeFromQueue, clearFinishedFromQueue, clearAllQueue, togglePauseItem };
  return <ImportQueueContext.Provider value={value}>{children}</ImportQueueContext.Provider>;
}

export function useImportQueue() {
  const ctx = useContext(ImportQueueContext);
  if (!ctx) throw new Error("useImportQueue must be used within an ImportQueueProvider");
  return ctx;
}
