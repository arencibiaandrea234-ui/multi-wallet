import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, Trash2, ArrowUpRight, Download } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { WalletPhraseModal } from "@/components/WalletPhraseModal";
import { api, authApi, errMsg } from "@/lib/api";
import { clearSeedSession } from "@/lib/seedSession";
import { useImportQueue } from "@/lib/importQueueStore";
import { sleep } from "@/lib/bgTimer";
import { shortAddr, usd } from "@/lib/format";

const PAGE_SIZE = 50;
const FILTERS = [
  { id: "all", label: "Todas" },
  { id: "funded", label: "Com saldo" },
  { id: "zero", label: "Zeradas" },
];

export const WalletsList = () => {
  const qc = useQueryClient();
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState("all");
  const [clearOpen, setClearOpen] = useState(false);
  const exportCsv = async () => {
    try {
      const blob = await authApi.exportCsv("funded");
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `carteiras-${new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "")}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast.error(errMsg(e));
    }
  };
  const [phraseWallet, setPhraseWallet] = useState(null);

  const q = useQuery({
    queryKey: ["wallets-page", page, filter],
    queryFn: () => api.wallets({ skip: page * PAGE_SIZE, limit: PAGE_SIZE, sort: "balance_desc", balance: filter }),
  });

  const { clearAllQueue } = useImportQueue();
  const clearM = useMutation({
    mutationFn: api.clearWallets,
    onSuccess: () => {
      clearSeedSession();
      clearAllQueue();
      toast.success("Carteiras removidas");
      qc.invalidateQueries();
      setPage(0);
    },
    onError: (e) => toast.error(errMsg(e)),
  });

  const rescanM = useMutation({
    mutationFn: api.rescan,
    onSuccess: ({ job_id }) => {
      toast.success("Verificação de saldos iniciada");
      const tick = async () => {
        try {
          const job = await api.importJob(job_id);
          if (job.status === "running") sleep(1500).then(tick);
          else {
            qc.invalidateQueries({ queryKey: ["wallets-page"] });
            qc.invalidateQueries({ queryKey: ["portfolio"] });
            toast.success("Saldos atualizados");
          }
        } catch {
          // stop silently; user can retry
        }
      };
      tick();
    },
    onError: (e) => toast.error(errMsg(e)),
  });

  const items = q.data?.items || [];
  const total = q.data?.total || 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const onRowClick = (w) => {
    if (w.balance_usd > 0) setPhraseWallet(w);
    else toast.info("Esta carteira está com saldo zero.");
  };

  const setFilterAndReset = (f) => {
    setFilter(f);
    setPage(0);
  };

  return (
    <div data-testid="wallets-list">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2" data-testid="wallets-filter">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              onClick={() => setFilterAndReset(f.id)}
              data-testid={`wallets-filter-${f.id}`}
              aria-pressed={filter === f.id}
              className={`rounded-full border px-3.5 py-1.5 text-xs transition-colors duration-200 ${
                filter === f.id ? "border-primary bg-primary text-primary-foreground" : "border-border text-muted-foreground hover:border-primary/60 hover:text-foreground"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" className="rounded-full gap-2" onClick={() => rescanM.mutate()} disabled={rescanM.isPending || total === 0} data-testid="wallets-rescan-button">
            <RefreshCw className={`h-4 w-4 ${rescanM.isPending ? "animate-spin" : ""}`} /> Verificar saldos
          </Button>
          <Button variant="outline" className="rounded-full gap-2" onClick={exportCsv} data-testid="wallets-export-csv-button">
            <Download className="h-4 w-4" /> Exportar CSV
          </Button>
          <Button variant="destructive" className="rounded-full gap-2" onClick={() => setClearOpen(true)} disabled={total === 0} data-testid="wallets-clear-button">
            <Trash2 className="h-4 w-4" /> Limpar carteiras
          </Button>
        </div>
      </div>

      <div className="mt-5 overflow-x-auto rounded-2xl border border-border">
        <table className="w-full text-sm" data-testid="wallets-table">
          <thead>
            <tr className="border-b border-border bg-secondary/30 text-left text-xs uppercase tracking-wider text-muted-foreground">
              <th className="py-3 pl-4 pr-3 font-medium">Carteira</th>
              <th className="py-3 pr-3 font-medium">Endereço</th>
              <th className="py-3 pr-4 text-right font-medium">Saldo</th>
            </tr>
          </thead>
          <tbody>
            {q.isLoading &&
              Array.from({ length: 6 }).map((_, i) => (
                <tr key={i}><td colSpan={3} className="p-3"><Skeleton className="h-8 w-full" /></td></tr>
              ))}
            {items.map((w) => (
              <tr
                key={w.id}
                data-testid="wallet-row"
                onClick={() => onRowClick(w)}
                className={`border-b border-border/60 transition-colors duration-200 ${w.balance_usd > 0 ? "cursor-pointer hover:bg-primary/5" : "cursor-default opacity-70 hover:bg-accent/20"}`}
              >
                <td className="py-3 pl-4 pr-3 font-medium">
                  <div className="flex items-center gap-2">
                    {w.label}
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                        { solana: "bg-fuchsia-500/15 text-fuchsia-300", tron: "bg-red-500/15 text-red-300", bitcoin: "bg-amber-500/15 text-amber-300" }[w.chain_type] || "bg-sky-500/15 text-sky-300"
                      }`}
                      data-testid="wallet-row-chain-badge"
                    >
                      {{ solana: "SOL", tron: "TRX", bitcoin: "BTC" }[w.chain_type] || "EVM"}
                    </span>
                  </div>
                </td>
                <td className="py-3 pr-3 font-mono-num text-xs text-muted-foreground">
                  <div className="flex items-center gap-2">
                    {shortAddr(w.address, 8)}
                    <Link to={`/wallets/${w.id}`} onClick={(e) => e.stopPropagation()} data-testid="wallet-row-detail-link" className="text-muted-foreground hover:text-primary"><ArrowUpRight className="h-3.5 w-3.5" /></Link>
                  </div>
                </td>
                <td className="py-3 pr-4 text-right font-mono-num font-medium" data-testid="wallet-row-balance">
                  {w.balance_checked_at ? usd(w.balance_usd) : <span className="text-muted-foreground">verificando…</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!q.isLoading && items.length === 0 && (
          <p className="p-10 text-center text-sm text-muted-foreground" data-testid="wallets-table-empty">Nenhuma carteira nesse filtro.</p>
        )}
      </div>

      {pages > 1 && (
        <div className="mt-5 flex items-center justify-center gap-3 text-sm" data-testid="wallets-pagination">
          <Button variant="outline" size="sm" className="rounded-full" onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={page === 0} data-testid="wallets-prev-page-button">Anterior</Button>
          <span className="text-muted-foreground">{page + 1} / {pages}</span>
          <Button variant="outline" size="sm" className="rounded-full" onClick={() => setPage((p) => Math.min(pages - 1, p + 1))} disabled={page >= pages - 1} data-testid="wallets-next-page-button">Próxima</Button>
        </div>
      )}

      {phraseWallet && <WalletPhraseModal wallet={phraseWallet} open={!!phraseWallet} onOpenChange={(v) => !v && setPhraseWallet(null)} />}

      <AlertDialog open={clearOpen} onOpenChange={setClearOpen}>
        <AlertDialogContent data-testid="clear-wallets-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Limpar todas as carteiras?</AlertDialogTitle>
            <AlertDialogDescription>Remove todas as carteiras cadastradas e a frase guardada nesta aba, para você começar uma nova consulta.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="clear-wallets-cancel-button">Cancelar</AlertDialogCancel>
            <AlertDialogAction data-testid="clear-wallets-confirm-button" onClick={() => clearM.mutate()}>Limpar</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};
