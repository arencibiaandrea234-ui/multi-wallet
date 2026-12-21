import { useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Eye, EyeOff, KeyRound, ShieldAlert, Upload } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, errMsg } from "@/lib/api";
import { deriveEvmAddresses, deriveEvmAddressAt, isValidMnemonic, splitPhraseLines } from "@/lib/mnemonic";
import { saveAddressPhrases } from "@/lib/seedSession";

const MAX_WALLETS = 2000;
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

export default function ImportSeed() {
  const nav = useNavigate();
  const [tab, setTab] = useState("single");

  // single-phrase, multi-account state
  const [phrase, setPhrase] = useState("");
  const [count, setCount] = useState(100);
  const [reveal, setReveal] = useState(false);
  const [busy1, setBusy1] = useState(false);
  const [progress1, setProgress1] = useState(null);
  const [result1, setResult1] = useState(null);

  // multi-phrase file state
  const fileRef = useRef(null);
  const [bulkText, setBulkText] = useState("");
  const [reveal2, setReveal2] = useState(false);
  const [busy2, setBusy2] = useState(false);
  const [progress2, setProgress2] = useState(null);
  const [result2, setResult2] = useState(null);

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

  const poll = (jobId, onTick) =>
    new Promise((resolve, reject) => {
      const tick = async () => {
        try {
          const job = await api.importJob(jobId);
          onTick(job);
          if (job.status === "running") setTimeout(tick, POLL_MS);
          else resolve(job);
        } catch (err) {
          reject(err);
        }
      };
      tick();
    });

  const onFile = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setBulkText(text);
    e.target.value = "";
  };

  const submitSingle = async (e) => {
    e.preventDefault();
    if (!valid) {
      toast.error("Frase inválida: confira as 12 palavras.");
      return;
    }
    setBusy1(true);
    setResult1(null);
    try {
      await new Promise((r) => setTimeout(r, 0));
      const derived = deriveEvmAddresses(phrase, count);
      const { job_id, queued, duplicates, invalid } = await api.bulkImport(
        derived.map((d) => ({ address: d.address, derivation_index: d.index }))
      );
      saveAddressPhrases(derived.map((d) => ({ address: d.address, phrase })));
      setProgress1({ total: queued, processed: 0, status: queued ? "running" : "done" });
      const job = queued ? await poll(job_id, setProgress1) : await api.importJob(job_id);
      setProgress1(job);
      setResult1({ queued, duplicates, invalid, job });
      setPhrase("");
      toast.success("Importação concluída");
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy1(false);
    }
  };

  const submitBulk = async (e) => {
    e.preventDefault();
    if (validPhrases.length === 0) {
      toast.error("Nenhuma frase válida encontrada no texto/arquivo.");
      return;
    }
    setBusy2(true);
    setResult2(null);
    try {
      const toProcess = validPhrases.slice(0, MAX_WALLETS);
      const batchTag = new Date().toISOString().slice(5, 16).replace("T", " ");
      const entries = [];
      for (let i = 0; i < toProcess.length; i++) {
        entries.push({ phrase: toProcess[i].phrase, lineNumber: toProcess[i].lineNumber, address: deriveEvmAddressAt(toProcess[i].phrase, 0) });
        if (i % 40 === 0) {
          setProgress2({ label: `Derivando ${i + 1} de ${toProcess.length}…`, pct: (i / toProcess.length) * 100 });
          await new Promise((r) => setTimeout(r, 0));
        }
      }
      setProgress2({ label: `Enviando ${entries.length} carteiras…`, pct: 100 });
      const { job_id, queued, duplicates, invalid } = await api.bulkImport(
        entries.map((en) => ({ address: en.address, derivation_index: 0, label: `Frase ${batchTag} L${en.lineNumber}` }))
      );
      saveAddressPhrases(entries.map((en) => ({ address: en.address, phrase: en.phrase })));
      const totalInvalid = invalid + invalidLines;
      const totalDup = duplicates + dupPhrases;
      setProgress2({ total: queued, processed: 0, status: queued ? "running" : "done" });
      const job = queued ? await poll(job_id, setProgress2) : await api.importJob(job_id);
      setProgress2(job);
      setResult2({ queued, duplicates: totalDup, invalid: totalInvalid, job });
      setBulkText("");
      toast.success("Importação concluída");
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy2(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl px-5 pb-24 pt-10 sm:px-8">
      <div className="mb-8 flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-full bg-primary/15 text-primary"><KeyRound className="h-5 w-5" /></span>
        <div>
          <h1 className="text-xl font-semibold">Importar por frase de recuperação</h1>
          <p className="text-xs text-muted-foreground">Gera contas EVM (Ethereum, Base, Arbitrum, Optimism, Polygon, BNB, Avalanche) a partir de frases de 12 palavras.</p>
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
              <p className="text-xs text-muted-foreground">Até {MAX_WALLETS.toLocaleString("pt-BR")} contas por importação. Carteiras com saldo zero também aparecem na lista.</p>
            </div>

            <Button type="submit" className="w-full rounded-full" data-testid="import-seed-submit-button" disabled={!valid || busy1}>
              {busy1 ? "Verificando saldos…" : "Derivar e verificar saldos"}
            </Button>
          </form>
          <ImportResult progress={progress1} result={result1} onViewWallets={() => nav("/wallets")} />
        </TabsContent>

        <TabsContent value="bulk" className="mt-6">
          <form onSubmit={submitBulk} className="space-y-6">
            <div className="space-y-2">
              <Label>Arquivo .txt (uma frase de 12 palavras por linha)</Label>
              <input ref={fileRef} type="file" accept=".txt" onChange={onFile} className="hidden" data-testid="import-seed-file-input" />
              <Button type="button" variant="outline" className="w-full rounded-full gap-2" onClick={() => fileRef.current?.click()} data-testid="import-seed-file-button">
                <Upload className="h-4 w-4" /> Carregar arquivo .txt
              </Button>
            </div>
            <div className="space-y-2">
              <Label htmlFor="bulk-phrases">Ou cole aqui, uma frase por linha</Label>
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
            <Button type="submit" className="w-full rounded-full" data-testid="import-bulk-submit-button" disabled={validPhrases.length === 0 || busy2}>
              {busy2 ? "Verificando saldos…" : `Importar ${Math.min(validPhrases.length, MAX_WALLETS)} frases`}
            </Button>
          </form>
          <ImportResult progress={progress2} result={result2} onViewWallets={() => nav("/wallets")} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
