import { useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Eye, EyeOff, KeyRound, Pause, Play, ShieldAlert, Trash2, Upload, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, errMsg } from "@/lib/api";
import { isValidMnemonic, splitPhraseLines } from "@/lib/mnemonic";
import { deriveIndicesBatch } from "@/lib/deriveBatch";
import { saveAddressPhrases } from "@/lib/seedSession";
import { yieldToEventLoop } from "@/lib/bgTimer";
import { fetchJobsById, summarizeJobs } from "@/lib/multiJobScan";
import { MAX_WALLETS, useImportQueue } from "@/lib/importQueueStore";
import { useAuth } from "@/components/AuthGate";


const POLL_MS = 1200;

function ImportResult({ progress, result, onViewWallets }) {
  if (!progress && !result) return null;
  return (
    <div className="mt-8 space-y-4">
      {progress && (
        <div className="space-y-2" data-testid="import-progress">
          <div className="flex justify-between text-xs text-muted-foreground">
            <span>{progress.label || `${progress.processed || 0} de ${progress.total || 0} verificadas`}</span>
            {progress.with_balance !== undefined && <span>{progress.with_balance} com saldo</span>}
          </div>
          <Progress value={progress.total ? ((progress.processed || 0) / progress.total) * 100 : progress.pct || 0} />
        </div>
      )}
      {result && (
        <div className="rounded-2xl border border-border p-5 text-sm" data-testid="import-result">
          <p>
            {result.queued} carteiras importadas{result.duplicates ? `, ${result.duplicates} já existiam/duplicadas` : ""}
            {result.invalid ? `, ${result.invalid} inválidas ignoradas` : ""}.
          </p>
          <Button variant="outline" className="mt-4 rounded-full" data-testid="import-view-wallets-button" onClick={onViewWallets}>
            Ver carteiras importadas
          </Button>
        </div>
      )}
    </div>
  );
}

const QUEUE_LABELS = {
  queued: "Na fila",
  deriving: "Derivando…",
  checking: "Verificando saldos…",
  done: "Concluído",
  error: "Erro",
  cancelled: "Cancelado",
};

function QueueItemRow({ item, index, onRemove, onTogglePause, onCancel }) {
  const st = item.stats;
  const isDeriving = item.status === "deriving";
  const isChecking = item.status === "checking";
  const pct = isDeriving ? item.progress?.pct || 0 : st?.total ? ((st.processed || 0) / st.total) * 100 : 0;
  const isPaused = isChecking && st?.paused;
  const isWaiting = isChecking && st?.waiting && !isPaused;
  const isActive = !["done", "error", "cancelled"].includes(item.status);
  return (
    <div className="rounded-2xl border border-border p-4" data-testid={`import-queue-item-${index}`}>
      <div className="flex items-center justify-between gap-3">
        <p className="truncate text-sm font-medium" data-testid={`import-queue-item-${index}-name`}>{item.name}</p>
        <div className="flex items-center gap-3">
          <span
            className={`text-xs ${item.status === "error" ? "text-destructive" : item.status === "done" ? "text-emerald-400" : item.status === "cancelled" ? "text-muted-foreground" : isPaused ? "text-amber-400" : "text-muted-foreground"}`}
            data-testid={`import-queue-item-${index}-status`}
          >
            {isPaused ? "Pausado" : isWaiting ? "Aguardando verificação…" : QUEUE_LABELS[item.status] || item.status}
          </span>
          {item.status === "checking" && (
            <button
              type="button"
              onClick={() => onTogglePause(item.id)}
              data-testid={`import-queue-item-${index}-pause-toggle`}
              className="text-muted-foreground transition-colors hover:text-foreground"
              aria-label={isPaused ? "Continuar verificação" : "Pausar verificação"}
            >
              {isPaused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
            </button>
          )}
          {item.status === "checking" && (
            <button
              type="button"
              onClick={() => onCancel(item.id)}
              data-testid={`import-queue-item-${index}-cancel`}
              className="text-muted-foreground transition-colors hover:text-destructive"
              aria-label="Cancelar verificação"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
          {isActive && !isChecking && (
            <button type="button" onClick={() => onRemove(item.id)} data-testid={`import-queue-item-${index}-remove`} className="text-muted-foreground transition-colors hover:text-destructive" aria-label="Remover da fila">
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>
      {(isDeriving || isChecking) && (
        <div className="mt-3 space-y-1.5">
          <div className="flex justify-between text-xs text-muted-foreground">
            <span>
              {isDeriving
                ? `${item.progress?.label || "Lendo frases…"}${st?.total ? ` · ${st.processed || 0} de ${st.total} verificadas` : ""}`
                : isPaused
                  ? `Pausado · ${st?.processed || 0} de ${st?.total || 0} verificadas`
                  : isWaiting
                    ? "Aguardando a vez para verificar saldos"
                    : `${st?.processed || 0} de ${st?.total || 0} verificadas`}
            </span>
            <span>{st?.with_balance || 0} com saldo</span>
          </div>
          <Progress value={pct} />
        </div>
      )}
      {item.status === "done" && item.result && (
        <p className="mt-2 text-xs text-muted-foreground" data-testid={`import-queue-item-${index}-result`}>
          {item.result.queued} enviadas · {item.stats?.with_balance || 0} com saldo{item.result.duplicates ? ` · ${item.result.duplicates} duplicadas` : ""}
          {item.result.invalid ? ` · ${item.result.invalid} inválidas` : ""}.
        </p>
      )}
      {item.status === "cancelled" && (
        <p className="mt-2 text-xs text-muted-foreground" data-testid={`import-queue-item-${index}-cancelled-note`}>Cancelado: nenhuma consulta adicional à Alchemy para este arquivo.</p>
      )}
      {item.status === "error" && item.error && (
        <p className="mt-2 text-xs text-destructive" data-testid={`import-queue-item-${index}-error`}>{item.error}</p>
      )}
    </div>
  );
}

export default function ImportSeed() {
  const nav = useNavigate();
  const { allowedTypes = null, enabledNetworks = [] } = useAuth();
  const initialQueue = useImportQueue().queue;
  const [tab, setTab] = useState(() => (initialQueue.length > 0 ? "bulk" : "single"));

  // single-phrase, multi-account state
  const [phrase, setPhrase] = useState("");
  const [count, setCount] = useState(100);
  const [reveal, setReveal] = useState(false);
  const [busy1, setBusy1] = useState(false);
  const [progress1, setProgress1] = useState(null);
  const [result1, setResult1] = useState(null);

  // multi-file queue, kept in a provider above the router so it survives navigation
  const fileRef = useRef(null);
  const [bulkText, setBulkText] = useState("");
  const [reveal2, setReveal2] = useState(false);
  const { queue, activeQueueCount, addToQueue, removeFromQueue, cancelItem, clearFinishedFromQueue, clearAllQueue, togglePauseItem, allPaused, pauseAllQueue, resumeAllQueue } = useImportQueue();
  const visibleQueue = useMemo(() => {
    const isFin = (it) => it.status === "done" || it.status === "error" || it.status === "cancelled";
    const finishedIds = new Set(queue.filter(isFin).slice(-5).map((it) => it.id));
    const activeIds = new Set(queue.filter((it) => !isFin(it)).slice(0, 30).map((it) => it.id));
    const rows = [];
    queue.forEach((item, idx) => { if (finishedIds.has(item.id) || activeIds.has(item.id)) rows.push({ item, idx }); });
    const fin = queue.filter(isFin).length;
    return { rows, hiddenFinished: fin - finishedIds.size, hiddenActive: queue.length - fin - activeIds.size };
  }, [queue]);
  const clearAll = () => {
    if (activeQueueCount > 0 && !window.confirm(`Ainda há ${activeQueueCount} arquivo(s) na fila ou em andamento. Remover todos da lista?`)) return;
    clearAllQueue();
  };

  const wordCount = phrase.trim().split(/\s+/).filter(Boolean).length;
  const valid = wordCount === 12 && isValidMnemonic(phrase);

  const lines = useMemo(() => splitPhraseLines(bulkText), [bulkText]);
  const { validPhrases, invalidLines, dupPhrases } = useMemo(() => {
    const valid = [];
    const seen = new Set();
    let invalid = 0;
    let dup = 0;
    lines.forEach((l, lineIndex) => {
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
    return { validPhrases: valid, invalidLines: invalid, dupPhrases: dup };
  }, [lines]);
  const overCap = validPhrases.length > MAX_WALLETS;

  const submitSingle = async (e) => {
    e.preventDefault();
    if (!valid) {
      toast.error("Frase inválida: confira as 12 palavras.");
      return;
    }
    setBusy1(true);
    setResult1(null);
    try {
      const indices = Array.from({ length: count }, (_, i) => i);
      const DERIVE_CHUNK = 150;
      const entries = [];
      const phrasesByAddr = new Map();
      let jobIds = [];
      let totalQueued = 0, totalDup = 0, totalInvalid = 0;
      for (let i = 0; i < indices.length; i += DERIVE_CHUNK) {
        const chunk = indices.slice(i, i + DERIVE_CHUNK);
        const results = await deriveIndicesBatch(phrase, chunk, allowedTypes);
        const chunkEntries = [];
        results.forEach((list, k) => {
          for (const en of list) { chunkEntries.push({ address: en.address, chain_type: en.chain_type, derivation_index: chunk[k], label: `Conta ${chunk[k]} ${en.labelTag}` }); phrasesByAddr.set(en.address, phrase); }
        });
        entries.push(...chunkEntries);
        const done = Math.min(i + DERIVE_CHUNK, indices.length);
        setProgress1({ label: `Derivando e enviando ${done} de ${indices.length}…`, pct: (done / indices.length) * 100 });
        if (chunkEntries.length > 0) {
          const { job_id, queued, duplicates, invalid } = await api.bulkImport(chunkEntries);
          jobIds.push(job_id);
          totalQueued += queued;
          totalDup += duplicates;
          totalInvalid += invalid;
        }
        await yieldToEventLoop();
      }
      saveAddressPhrases(entries.map((en) => ({ address: en.address, phrase: phrasesByAddr.get(en.address) })));
      setProgress1({ total: totalQueued, processed: 0, status: totalQueued ? "running" : "done" });
      while (jobIds.length > 0) {
        const byId = await fetchJobsById(jobIds);
        const summary = summarizeJobs(jobIds, byId);
        setProgress1(summary);
        if (summary.status !== "running") break;
        await new Promise((r) => setTimeout(r, POLL_MS));
      }
      setResult1({ queued: totalQueued, duplicates: totalDup, invalid: totalInvalid });
      setPhrase("");
      toast.success("Importação concluída");
    } catch (err) {
      toast.error(errMsg(err));
      setProgress1(null);
    } finally {
      setBusy1(false);
    }
  };

  const onFiles = async (e) => {
    const files = Array.from(e.target.files || []);
    for (const file of files) {
      const text = await file.text();
      addToQueue(file.name, text);
    }
    e.target.value = "";
  };

  const submitBulk = (e) => {
    e.preventDefault();
    if (validPhrases.length === 0) {
      toast.error("Nenhuma frase válida encontrada no texto.");
      return;
    }
    const name = `Texto colado ${new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`;
    addToQueue(name, bulkText);
    setBulkText("");
  };

  return (
    <div className="mx-auto max-w-2xl px-5 pb-24 pt-10 sm:px-8">
      <div className="mb-8 flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-full bg-primary/15 text-primary"><KeyRound className="h-5 w-5" /></span>
        <div>
          <h1 className="text-xl font-semibold">Importar por frase de recuperação</h1>
          <p className="text-xs text-muted-foreground">
            Gera contas a partir de frases de 12 palavras e consulta saldo só nas suas redes habilitadas ({enabledNetworks.length} em Configurações → Minhas redes).
          </p>
        </div>
      </div>

      <div className="mb-6 flex gap-3 rounded-2xl border border-orange-400/30 bg-orange-400/5 p-4 text-xs text-orange-300" data-testid="seed-security-note">
        <ShieldAlert className="h-4 w-4 shrink-0" />
        <p>As frases são processadas só neste navegador: nunca são enviadas nem guardadas no servidor. Ficam disponíveis nesta aba até você fechá-la ou clicar em "Limpar carteiras".</p>
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList data-testid="import-mode-tabs">
          <TabsTrigger value="single" data-testid="import-tab-single">Uma frase, várias contas</TabsTrigger>
          <TabsTrigger value="bulk" data-testid="import-tab-bulk">Várias frases (arquivo .txt)</TabsTrigger>
        </TabsList>

        <TabsContent value="single" className="mt-6">
          <form onSubmit={submitSingle} className="space-y-6">
            <div className="space-y-2">
              <Label htmlFor="seed-phrase">Frase de 12 palavras</Label>
              <div className="relative">
                <Textarea
                  id="seed-phrase"
                  data-testid="import-seed-phrase-input"
                  value={phrase}
                  onChange={(e) => setPhrase(e.target.value)}
                  placeholder="palavra1 palavra2 palavra3 ..."
                  autoComplete="off"
                  spellCheck={false}
                  rows={3}
                  className={`font-mono-num pr-10 ${reveal ? "" : "[-webkit-text-security:disc] [text-security:disc]"}`}
                />
                <button type="button" onClick={() => setReveal((v) => !v)} data-testid="seed-reveal-toggle" className="absolute right-3 top-3 text-muted-foreground transition-colors hover:text-foreground" aria-label="Mostrar frase">
                  {reveal ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
              <p className="text-xs text-muted-foreground" data-testid="seed-word-count">
                {wordCount} / 12 palavras{wordCount === 12 && !isValidMnemonic(phrase) ? " · combinação inválida" : ""}
              </p>
            </div>

            <div className="space-y-2">
              <Label htmlFor="seed-count">Quantas contas verificar nesta frase</Label>
              <Input
                id="seed-count"
                type="number"
                min={1}
                max={MAX_WALLETS}
                data-testid="import-seed-count-input"
                value={count}
                onChange={(e) => setCount(Math.min(MAX_WALLETS, Math.max(1, Number(e.target.value) || 1)))}
              />
              <p className="text-xs text-muted-foreground">Até {MAX_WALLETS.toLocaleString("pt-BR")} contas por importação. Carteiras com saldo zero são descartadas automaticamente após a verificação.</p>
            </div>

            <Button type="submit" className="w-full rounded-full" data-testid="import-seed-submit-button" disabled={!valid || busy1}>
              {busy1 ? "Verificando saldos…" : "Derivar e verificar saldos"}
            </Button>
          </form>
          <ImportResult progress={progress1} result={result1} onViewWallets={() => nav("/")} />
        </TabsContent>

        <TabsContent value="bulk" className="mt-6">
          <form onSubmit={submitBulk} className="space-y-6">
            <div className="space-y-2">
              <Label>Arquivos .txt (uma frase de 12 palavras por linha, cada um)</Label>
              <input ref={fileRef} type="file" accept=".txt" multiple onChange={onFiles} className="hidden" data-testid="import-seed-file-input" />
              <Button type="button" variant="outline" className="w-full rounded-full gap-2" onClick={() => fileRef.current?.click()} data-testid="import-seed-file-button">
                <Upload className="h-4 w-4" /> Carregar arquivos .txt
              </Button>
              <p className="text-xs text-muted-foreground">
                Pode selecionar vários de uma vez, ou ir adicionando aos poucos: assim que um arquivo termina de derivar e enviar, o próximo já começa, enquanto o anterior continua verificando os saldos em segundo plano. A fila continua rodando mesmo se você sair desta página — ao voltar, ela está do jeito que você deixou.
              </p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="bulk-phrases">Ou cole aqui, uma frase por linha (também entra na fila)</Label>
              <div className="relative">
                <Textarea
                  id="bulk-phrases"
                  data-testid="import-bulk-phrases-input"
                  value={bulkText}
                  onChange={(e) => setBulkText(e.target.value)}
                  placeholder={"palavra1 palavra2 ... palavra12\npalavra1 palavra2 ... palavra12"}
                  autoComplete="off"
                  spellCheck={false}
                  rows={6}
                  className={`font-mono-num pr-10 ${reveal2 ? "" : "[-webkit-text-security:disc] [text-security:disc]"}`}
                />
                <button type="button" onClick={() => setReveal2((v) => !v)} data-testid="bulk-reveal-toggle" className="absolute right-3 top-3 text-muted-foreground transition-colors hover:text-foreground" aria-label="Mostrar frases">
                  {reveal2 ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
              <p className="text-xs text-muted-foreground" data-testid="bulk-phrases-summary">
                {lines.length} {lines.length === 1 ? "linha" : "linhas"} · {validPhrases.length} {validPhrases.length === 1 ? "frase válida" : "frases válidas"}
                {invalidLines ? ` · ${invalidLines} ${invalidLines === 1 ? "inválida" : "inválidas"} (ignorada${invalidLines === 1 ? "" : "s"})` : ""}
                {dupPhrases ? ` · ${dupPhrases} ${dupPhrases === 1 ? "repetida" : "repetidas"} (ignorada${dupPhrases === 1 ? "" : "s"})` : ""}
                {overCap ? ` · só as primeiras ${MAX_WALLETS.toLocaleString("pt-BR")} serão importadas` : ""}
              </p>
            </div>
            <Button type="submit" className="w-full rounded-full" data-testid="import-bulk-submit-button" disabled={validPhrases.length === 0}>
              Adicionar {Math.min(validPhrases.length, MAX_WALLETS)} frases à fila
            </Button>
          </form>

          {queue.length > 0 && (
            <div className="mt-8 space-y-3" data-testid="import-queue">
              <div className="flex items-center justify-between">
                <p className="text-xs uppercase tracking-[0.2em] text-muted-foreground">
                  Fila de importação ({activeQueueCount} ativos)
                </p>
                <div className="flex items-center gap-4">
                  <button
                    type="button"
                    onClick={() => (allPaused ? resumeAllQueue() : pauseAllQueue())}
                    data-testid="import-queue-pause-all"
                    className={`flex items-center gap-1.5 text-xs transition-colors ${allPaused ? "text-amber-400 hover:text-amber-300" : "text-muted-foreground hover:text-foreground"}`}
                  >
                    {allPaused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
                    {allPaused ? "Despausar tudo" : "Pausar tudo"}
                  </button>
                  <button type="button" onClick={clearFinishedFromQueue} data-testid="import-queue-clear-finished" className="text-xs text-muted-foreground transition-colors hover:text-foreground">
                    Limpar concluídos
                  </button>
                  <button type="button" onClick={clearAll} data-testid="import-queue-clear-all" className="text-xs text-muted-foreground transition-colors hover:text-destructive">
                    Limpar todos
                  </button>
                </div>
              </div>
              {allPaused && (
                <p className="text-xs text-amber-400" data-testid="import-queue-paused-note">
                  Tudo pausado: nenhuma frase é derivada nem nenhuma consulta é feita à Alchemy. Troque a chave em Configurações e clique em "Despausar tudo" para continuar.
                </p>
              )}
              <p className="text-xs text-muted-foreground" data-testid="import-queue-summary">
                {queue.filter((it) => it.status === "done").length} de {queue.length} arquivos concluídos ·{" "}
                {queue.reduce((a, it) => a + (it.stats?.processed || 0), 0)} de {queue.reduce((a, it) => a + (it.stats?.total || 0), 0)} carteiras verificadas ·{" "}
                <span className="text-emerald-400">{queue.reduce((a, it) => a + (it.stats?.with_balance || 0), 0)} com saldo</span>
              </p>
              {visibleQueue.hiddenFinished > 0 && (
                <p className="text-xs text-muted-foreground" data-testid="import-queue-hidden-finished">{visibleQueue.hiddenFinished} concluídos/com erro ocultos</p>
              )}
              {visibleQueue.rows.map(({ item, idx }) => (
                <QueueItemRow key={item.id} item={item} index={idx} onRemove={removeFromQueue} onTogglePause={togglePauseItem} onCancel={cancelItem} />
              ))}
              {visibleQueue.hiddenActive > 0 && (
                <p className="text-xs text-muted-foreground" data-testid="import-queue-hidden-active">+ {visibleQueue.hiddenActive} aguardando na fila (continuam rodando)</p>
              )}
              {queue.some((it) => it.status === "done") && (
                <Button variant="outline" className="w-full rounded-full" data-testid="import-queue-view-wallets-button" onClick={() => nav("/")}>
                  Ver carteiras importadas
                </Button>
              )}
            </div>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
