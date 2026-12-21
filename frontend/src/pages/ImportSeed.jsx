import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Eye, EyeOff, KeyRound, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { api, errMsg } from "@/lib/api";
import { deriveEvmAddresses, isValidMnemonic } from "@/lib/mnemonic";
import { saveSeedSession } from "@/lib/seedSession";

const MAX_WALLETS = 2000;
const POLL_MS = 1200;

export default function ImportSeed() {
  const nav = useNavigate();
  const [phrase, setPhrase] = useState("");
  const [count, setCount] = useState(100);
  const [reveal, setReveal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(null);
  const [result, setResult] = useState(null);

  const wordCount = phrase.trim().split(/\s+/).filter(Boolean).length;
  const valid = wordCount === 12 && isValidMnemonic(phrase);

  const poll = (jobId) =>
    new Promise((resolve) => {
      const tick = async () => {
        const job = await api.importJob(jobId);
        setProgress(job);
        if (job.status === "running") setTimeout(tick, POLL_MS);
        else resolve(job);
      };
      tick();
    });

  const submit = async (e) => {
    e.preventDefault();
    if (!valid) {
      toast.error("Frase inválida: confira as 12 palavras.");
      return;
    }
    setBusy(true);
    setResult(null);
    try {
      const derived = deriveEvmAddresses(phrase, count);
      const { job_id, queued, duplicates, invalid } = await api.bulkImport(
        derived.map((d) => ({ address: d.address, derivation_index: d.index }))
      );
      saveSeedSession(phrase, 12);
      setProgress({ total: queued, processed: 0, status: queued ? "running" : "done" });
      const job = queued ? await poll(job_id) : await api.importJob(job_id);
      setProgress(job);
      setResult({ queued, duplicates, invalid, job });
      toast.success("Importação concluída");
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl px-5 pb-24 pt-10 sm:px-8">
      <div className="mb-8 flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-full bg-primary/15 text-primary"><KeyRound className="h-5 w-5" /></span>
        <div>
          <h1 className="text-xl font-semibold">Importar por frase de recuperação</h1>
          <p className="text-xs text-muted-foreground">Gera contas EVM (Ethereum, Base, Arbitrum, Optimism, Polygon, BNB, Avalanche) a partir da sua frase de 12 palavras.</p>
        </div>
      </div>

      <div className="mb-6 flex gap-3 rounded-2xl border border-orange-400/30 bg-orange-400/5 p-4 text-xs text-orange-300" data-testid="seed-security-note">
        <ShieldAlert className="h-4 w-4 shrink-0" />
        <p>A frase é processada só neste navegador: nunca é enviada nem guardada no servidor. Ela fica disponível nesta aba até você fechá-la ou clicar em "Limpar carteiras".</p>
      </div>

      <form onSubmit={submit} className="space-y-6">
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
          <Label htmlFor="seed-count">Quantas carteiras verificar</Label>
          <Input
            id="seed-count"
            type="number"
            min={1}
            max={MAX_WALLETS}
            data-testid="import-seed-count-input"
            value={count}
            onChange={(e) => setCount(Math.min(MAX_WALLETS, Math.max(1, Number(e.target.value) || 1)))}
          />
          <p className="text-xs text-muted-foreground">Até {MAX_WALLETS.toLocaleString("pt-BR")} por importação. Carteiras com saldo zero também aparecem na lista.</p>
        </div>

        <Button type="submit" className="w-full rounded-full" data-testid="import-seed-submit-button" disabled={!valid || busy}>
          {busy ? "Verificando saldos…" : "Derivar e verificar saldos"}
        </Button>
      </form>

      {progress && (
        <div className="mt-8 space-y-2" data-testid="import-progress">
          <div className="flex justify-between text-xs text-muted-foreground">
            <span>{progress.processed || 0} de {progress.total || 0} verificadas</span>
            <span>{progress.with_balance || 0} com saldo</span>
          </div>
          <Progress value={progress.total ? ((progress.processed || 0) / progress.total) * 100 : 0} />
        </div>
      )}

      {result && (
        <div className="mt-6 rounded-2xl border border-border p-5 text-sm" data-testid="import-result">
          <p>{result.queued} carteiras importadas{result.duplicates ? `, ${result.duplicates} já existiam` : ""}{result.invalid ? `, ${result.invalid} inválidas ignoradas` : ""}.</p>
          <Button variant="outline" className="mt-4 rounded-full" data-testid="import-view-wallets-button" onClick={() => nav("/wallets")}>
            Ver carteiras importadas
          </Button>
        </div>
      )}
    </div>
  );
}
