import { useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { ArrowDownLeft, ArrowUpRight, Repeat, Check, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { NetworkPicker } from "@/components/NetworkPicker";
import { api, errMsg } from "@/lib/api";
import { amountFmt, dateFmt, netName, shortAddr } from "@/lib/format";

const DIR = {
  in: { label: "Recebido", Icon: ArrowDownLeft, cls: "text-primary" },
  out: { label: "Enviado", Icon: ArrowUpRight, cls: "text-orange-400" },
  self: { label: "Própria carteira", Icon: Repeat, cls: "text-muted-foreground" },
  other: { label: "Outro", Icon: Repeat, cls: "text-muted-foreground" },
};
const CAT = { external: "Nativo", erc20: "ERC-20", erc721: "NFT (721)", erc1155: "NFT (1155)", transaction: "Transação" };

export const TransfersTable = ({ wallet }) => {
  const isEvm = wallet.chain_type === "evm";
  const isSolana = wallet.chain_type === "solana";
  const unsupported = wallet.chain_type === "tron" || wallet.chain_type === "bitcoin";
  const [nets, setNets] = useState(wallet.networks.slice(0, 5));
  const q = useInfiniteQuery({
    queryKey: ["transfers", wallet.id, nets.join(",")],
    queryFn: ({ pageParam }) => api.transfers(wallet.id, { page_key: pageParam || undefined, limit: 25, networks: isEvm ? nets.join(",") : undefined }),
    getNextPageParam: (last) => last.next_page || undefined,
    enabled: (isEvm && nets.length > 0) || isSolana || unsupported,
  });
  const items = q.data?.pages.flatMap((p) => p.transfers) || [];
  const partial = q.data?.pages.flatMap((p) => p.partial_errors) || [];

  return (
    <div data-testid="transfers-section">
      {isEvm && wallet.networks.length > 1 && (
        <div className="mb-5">
          <p className="mb-2 text-xs text-muted-foreground">Histórico por rede (a Alchemy aceita até 5 redes por consulta)</p>
          <NetworkPicker type="evm" value={nets} onChange={setNets} max={5} allowedIds={wallet.networks} testPrefix="transfers-network" />
        </div>
      )}
      {isSolana && <p className="mb-4 text-xs text-muted-foreground" data-testid="solana-history-note">Solana: a Alchemy retorna a lista de transações (assinatura, data e status). Valores e tokens movimentados não são exibidos.</p>}
      {unsupported && <p className="mb-4 text-xs text-muted-foreground" data-testid="unsupported-history-note">Histórico de movimentações ainda não disponível para {wallet.chain_type === "tron" ? "TRON" : "Bitcoin"} — só o saldo é consultado.</p>}
      {q.isError && <p className="py-6 text-sm text-destructive" data-testid="transfers-error">{errMsg(q.error)}</p>}
      {partial.length > 0 && <p className="mb-3 text-xs text-orange-400" data-testid="transfers-partial">Algumas redes/categorias não retornaram: {[...new Set(partial.map((p) => p.network))].map(netName).join(", ")}</p>}
      {q.isLoading && <p className="py-10 text-center text-sm text-muted-foreground" data-testid="transfers-loading">Consultando a Alchemy…</p>}
      <ul className="divide-y divide-border/60">
        {items.map((t, i) => {
          const d = DIR[t.direction];
          return (
            <li key={`${t.hash}${i}`} data-testid="transfer-row" className="flex flex-wrap items-center justify-between gap-3 py-3.5">
              <div className="flex items-center gap-3">
                {isEvm ? (
                  <span className={`flex h-9 w-9 items-center justify-center rounded-full bg-secondary ${d.cls}`}><d.Icon className="h-4 w-4" /></span>
                ) : (
                  <span className={`flex h-9 w-9 items-center justify-center rounded-full bg-secondary ${t.status === "success" ? "text-primary" : "text-destructive"}`}>
                    {t.status === "success" ? <Check className="h-4 w-4" /> : <X className="h-4 w-4" />}
                  </span>
                )}
                <div>
                  <div className="text-sm font-medium">
                    {isEvm ? d.label : t.status === "success" ? "Transação concluída" : "Transação falhou"}
                    <span className="ml-2 text-xs font-normal text-muted-foreground">{CAT[t.category] || t.category} · {netName(t.network)}</span>
                  </div>
                  <div className="font-mono-num text-xs text-muted-foreground">{shortAddr(t.hash, 10)}</div>
                </div>
              </div>
              <div className="text-right">
                {isEvm && (
                  <div className="font-mono-num text-sm">
                    {t.value ? `${amountFmt(t.value)} ${t.asset || ""}` : t.token_id ? `ID ${t.token_id}` : t.contract ? shortAddr(t.contract, 6) : "—"}
                  </div>
                )}
                <div className="text-xs text-muted-foreground">{dateFmt(t.timestamp)}</div>
              </div>
            </li>
          );
        })}
      </ul>
      {!unsupported && !q.isLoading && !q.isError && items.length === 0 && <p className="py-10 text-center text-sm text-muted-foreground" data-testid="transfers-empty">Nenhuma movimentação encontrada.</p>}
      {q.hasNextPage && (
        <div className="pt-5 text-center">
          <Button variant="outline" className="rounded-full" onClick={() => q.fetchNextPage()} disabled={q.isFetchingNextPage} data-testid="transfers-load-more-button">
            {q.isFetchingNextPage ? "Carregando…" : "Carregar mais"}
          </Button>
        </div>
      )}
    </div>
  );
};
