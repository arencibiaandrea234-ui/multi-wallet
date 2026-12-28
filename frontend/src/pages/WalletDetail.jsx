import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Copy, Pencil, RefreshCw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { AssetsTable } from "@/components/AssetsTable";
import { TransfersTable } from "@/components/TransfersTable";
import { NetworkPicker } from "@/components/NetworkPicker";
import { api, errMsg } from "@/lib/api";
import { dateFmt, netName, usd } from "@/lib/format";

const EditDialog = ({ wallet, open, onOpenChange }) => {
  const qc = useQueryClient();
  const [label, setLabel] = useState(wallet.label);
  const [nets, setNets] = useState(wallet.networks);
  const m = useMutation({
    mutationFn: () => api.updateWallet(wallet.id, { label, networks: nets }),
    onSuccess: () => {
      toast.success("Carteira atualizada");
      qc.invalidateQueries();
      onOpenChange(false);
    },
    onError: (e) => toast.error(errMsg(e)),
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="edit-wallet-dialog">
        <DialogHeader>
          <DialogTitle>Editar carteira</DialogTitle>
          <DialogDescription>Altere o apelido ou as redes consultadas.</DialogDescription>
        </DialogHeader>
        <div className="space-y-5">
          <Input data-testid="edit-wallet-label-input" value={label} onChange={(e) => setLabel(e.target.value)} maxLength={60} />
          <NetworkPicker type={wallet.chain_type} value={nets} onChange={setNets} testPrefix="edit-wallet-network" />
          <Button className="w-full rounded-full" data-testid="edit-wallet-save-button" disabled={m.isPending || !label.trim() || nets.length === 0} onClick={() => m.mutate()}>
            Salvar
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
};

export default function WalletDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [editOpen, setEditOpen] = useState(false);
  const [delOpen, setDelOpen] = useState(false);
  const walletQ = useQuery({ queryKey: ["wallet", id], queryFn: () => api.wallet(id), retry: false });
  const wallet = walletQ.data;
  const assets = useQuery({ queryKey: ["assets", id], queryFn: () => api.assets(id, false), enabled: !!wallet });

  const del = useMutation({
    mutationFn: () => api.deleteWallet(id),
    onSuccess: () => {
      toast.success("Carteira removida");
      qc.invalidateQueries({ queryKey: ["portfolio"] });
      qc.invalidateQueries({ queryKey: ["wallets"] });
      nav("/");
    },
    onError: (e) => toast.error(errMsg(e)),
  });
  const refreshM = useMutation({
    mutationFn: () => api.assets(id, true),
    onSuccess: (fresh) => {
      qc.setQueryData(["assets", id], fresh);
      qc.invalidateQueries({ queryKey: ["portfolio"] });
      qc.invalidateQueries({ queryKey: ["transfers", id] });
    },
    onError: (e) => toast.error(errMsg(e)),
  });
  const copy = () => navigator.clipboard.writeText(wallet.address).then(() => toast.success("Endereço copiado"));

  if (walletQ.isLoading) return <div className="mx-auto max-w-6xl p-8"><Skeleton className="h-40 rounded-2xl" /></div>;
  if (!wallet) return <div className="mx-auto max-w-6xl p-8 text-sm text-muted-foreground" data-testid="wallet-not-found">Carteira não encontrada. <Link to="/" className="text-primary underline">Voltar</Link></div>;

  const a = assets.data;
  return (
    <div className="mx-auto max-w-6xl px-5 pb-24 pt-8 sm:px-8">
      <Link to="/" data-testid="back-to-overview-link" className="inline-flex items-center gap-2 text-sm text-muted-foreground transition-colors hover:text-foreground">
        <ArrowLeft className="h-4 w-4" /> Todas as carteiras
      </Link>
      <section className="grain mt-5 rounded-3xl border border-border p-6 sm:p-10" data-testid="wallet-header">
        <div className="flex flex-wrap items-start justify-between gap-5">
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold sm:text-3xl" data-testid="wallet-title">{wallet.label}</h1>
            <button onClick={copy} data-testid="wallet-copy-address-button" className="font-mono-num mt-2 flex max-w-full items-center gap-2 break-all text-left text-xs text-muted-foreground transition-colors hover:text-foreground">
              {wallet.address} <Copy className="h-3.5 w-3.5 shrink-0" />
            </button>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {wallet.networks.map((n) => <span key={n} className="rounded-full bg-secondary px-2.5 py-0.5 text-[11px] text-muted-foreground">{netName(n)}</span>)}
            </div>
          </div>
          <div className="flex gap-2">
            <Button variant="outline" size="icon" className="rounded-full" onClick={() => refreshM.mutate()} disabled={refreshM.isPending} data-testid="wallet-refresh-button" aria-label="Atualizar"><RefreshCw className={`h-4 w-4 ${assets.isFetching || refreshM.isPending ? "animate-spin" : ""}`} /></Button>
            <Button variant="outline" size="icon" className="rounded-full" onClick={() => setEditOpen(true)} data-testid="wallet-edit-button" aria-label="Editar"><Pencil className="h-4 w-4" /></Button>
            <Button variant="outline" size="icon" className="rounded-full" onClick={() => setDelOpen(true)} data-testid="wallet-delete-button" aria-label="Remover"><Trash2 className="h-4 w-4" /></Button>
          </div>
        </div>
        <div className="mt-8">
          {assets.isLoading ? <Skeleton className="h-12 w-60" /> : a ? (
            <>
              <div className="font-mono-num text-4xl font-medium sm:text-5xl" data-testid="wallet-total">{usd(a.total_usd)}</div>
              {a.empty && <p className="mt-2 text-xs text-orange-400" data-testid="wallet-empty-notice">Esta carteira está sem saldo nas redes habilitadas e sai da lista na próxima verificação de saldos.</p>}
              <p className="mt-2 text-xs text-muted-foreground">
                {a.tokens.length} ativos com saldo{a.unpriced_count ? ` · ${a.unpriced_count} sem preço (fora do total)` : ""} · dados de {dateFmt(a.fetched_at)}
              </p>
            </>
          ) : <p className="text-sm text-destructive" data-testid="wallet-assets-error">{errMsg(assets.error)}</p>}
        </div>
        {a?.partial_errors?.length > 0 && (
          <p className="mt-3 text-xs text-orange-400" data-testid="wallet-partial-errors">Redes sem resposta: {[...new Set(a.partial_errors.map((p) => p.network))].map(netName).join(", ")}</p>
        )}
        {a?.truncated && <p className="mt-2 text-xs text-orange-400" data-testid="wallet-truncated">Carteira com muitos ativos: lista limitada às primeiras páginas da Alchemy.</p>}
      </section>

      <Tabs defaultValue="assets" className="mt-10">
        <TabsList data-testid="wallet-tabs">
          <TabsTrigger value="assets" data-testid="tab-assets">Ativos</TabsTrigger>
          <TabsTrigger value="transfers" data-testid="tab-transfers">Movimentações</TabsTrigger>
        </TabsList>
        <TabsContent value="assets" className="mt-6">
          {a ? <AssetsTable tokens={a.tokens} testPrefix="wallet-assets" /> : <Skeleton className="h-60 rounded-2xl" />}
        </TabsContent>
        <TabsContent value="transfers" className="mt-6">
          <TransfersTable key={wallet.networks.join(",")} wallet={wallet} />
        </TabsContent>
      </Tabs>

      {editOpen && <EditDialog wallet={wallet} open={editOpen} onOpenChange={setEditOpen} />}
      <AlertDialog open={delOpen} onOpenChange={setDelOpen}>
        <AlertDialogContent data-testid="delete-wallet-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Remover "{wallet.label}"?</AlertDialogTitle>
            <AlertDialogDescription>A carteira deixa de aparecer no painel. Nada é alterado na blockchain.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="delete-wallet-cancel-button">Cancelar</AlertDialogCancel>
            <AlertDialogAction data-testid="delete-wallet-confirm-button" onClick={() => del.mutate()}>Remover</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
