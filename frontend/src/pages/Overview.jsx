import { Link } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { RefreshCw, KeyRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { AddWalletDialog } from "@/components/AddWalletDialog";
import { AssetsTable } from "@/components/AssetsTable";
import { WalletsList } from "@/components/WalletsList";
import { api, errMsg } from "@/lib/api";
import { dateFmt, usd } from "@/lib/format";

export default function Overview() {
  const { data, isLoading, isError } = useQuery({ queryKey: ["portfolio"], queryFn: api.portfolio });
  const rescanM = useMutation({
    mutationFn: api.rescan,
    onSuccess: () => toast.success("Verificação de saldos iniciada em segundo plano"),
    onError: (e) => toast.error(errMsg(e)),
  });
  const maxNet = Math.max(1, ...(data?.by_network || []).map((n) => n.value_usd));

  return (
    <div className="mx-auto max-w-6xl px-5 pb-24 pt-10 sm:px-8">
      <section className="grain rounded-3xl border border-border p-6 sm:p-10" data-testid="portfolio-summary">
        <div className="flex flex-wrap items-start justify-between gap-6">
          <div>
            <p className="text-xs uppercase tracking-[0.2em] text-muted-foreground">Patrimônio consolidado</p>
            {isLoading ? (
              <Skeleton className="mt-3 h-14 w-72" />
            ) : (
              <h1 className="font-mono-num mt-3 text-4xl font-medium sm:text-5xl lg:text-6xl" data-testid="portfolio-total">{usd(data?.total_usd ?? 0)}</h1>
            )}
            <p className="mt-3 max-w-md text-xs text-muted-foreground" data-testid="portfolio-note">
              {data?.total_wallets ?? 0} carteiras · {data?.with_balance ?? 0} com saldo{data?.pending ? ` · ${data.pending} ainda não verificadas` : ""}.
              {data?.oldest_fetch ? ` Dados de ${dateFmt(data.oldest_fetch)}.` : ""}
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <Button variant="outline" className="rounded-full gap-2" onClick={() => rescanM.mutate()} disabled={rescanM.isPending || !data?.total_wallets} data-testid="portfolio-refresh-button">
              <RefreshCw className={`h-4 w-4 ${rescanM.isPending ? "animate-spin" : ""}`} /> Atualizar
            </Button>
            <Button variant="outline" asChild className="rounded-full gap-2" data-testid="portfolio-import-seed-link">
              <Link to="/import"><KeyRound className="h-4 w-4" /> Importar por frase</Link>
            </Button>
            <AddWalletDialog />
          </div>
        </div>
        {data?.by_network?.length > 0 && (
          <div className="mt-8 space-y-2.5" data-testid="network-breakdown">
            {data.by_network.map((n) => (
              <div key={n.network} className="flex items-center gap-3 text-xs" data-testid={`network-row-${n.network}`}>
                <span className="w-24 shrink-0 text-muted-foreground">{n.name}</span>
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-secondary">
                  <div className="h-full rounded-full bg-primary transition-all duration-700" style={{ width: `${Math.max(2, (n.value_usd / maxNet) * 100)}%` }} />
                </div>
                <span className="font-mono-num w-28 text-right">{usd(n.value_usd)}</span>
              </div>
            ))}
          </div>
        )}
      </section>

      {isError && <p className="mt-8 text-sm text-destructive" data-testid="portfolio-error">Não foi possível carregar o painel.</p>}

      <section className="mt-12">
        <h2 className="mb-5 text-lg font-semibold">Carteiras</h2>
        <WalletsList />
      </section>

      {data?.top_holdings?.length > 0 && (
        <section className="mt-14" data-testid="top-holdings">
          <h2 className="mb-5 text-lg font-semibold">Maiores posições</h2>
          <AssetsTable tokens={data.top_holdings} showWallet testPrefix="top-holdings" />
        </section>
      )}
    </div>
  );
}
