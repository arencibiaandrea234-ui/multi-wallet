import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger, DialogDescription } from "@/components/ui/dialog";
import { NetworkPicker } from "@/components/NetworkPicker";
import { api, errMsg } from "@/lib/api";

const B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
const isSolKey = (a) => {
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(a)) return false;
  let n = 0n;
  for (const c of a) n = n * 58n + BigInt(B58.indexOf(c));
  const pad = a.length - a.replace(/^1+/, "").length;
  return pad + Math.ceil(n.toString(2).length / 8) === 32;
};
const isBtcAddr = (a) => /^(bc1[a-z0-9]{25,90}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$/.test(a.trim());
const isTronAddr = (a) => /^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(a.trim());
const guessType = (a) => {
  const v = a.trim();
  if (/^0x[0-9a-fA-F]{40}$/.test(v)) return "evm";
  if (isSolKey(v)) return "solana";
  if (isBtcAddr(v)) return "bitcoin";
  if (isTronAddr(v)) return "tron";
  return null;
};

export const AddWalletDialog = () => {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [label, setLabel] = useState("");
  const [address, setAddress] = useState("");
  const [networks, setNetworks] = useState([]);
  const type = guessType(address);

  const reset = () => {
    setLabel("");
    setAddress("");
    setNetworks([]);
  };

  const m = useMutation({
    mutationFn: () => api.createWallet({ label, address: address.trim(), networks }),
    onSuccess: () => {
      toast.success("Carteira adicionada");
      qc.invalidateQueries({ queryKey: ["portfolio"] });
      qc.invalidateQueries({ queryKey: ["wallets-page"] });
      reset();
      setOpen(false);
    },
    onError: (e) => toast.error(errMsg(e)),
  });

  const onAddress = (v) => {
    setAddress(v);
    setNetworks([]);
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button data-testid="add-wallet-open-button" className="rounded-full gap-2">
          <Plus className="h-4 w-4" /> Adicionar carteira
        </Button>
      </DialogTrigger>
      <DialogContent data-testid="add-wallet-dialog" className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Nova carteira</DialogTitle>
          <DialogDescription>Somente endereço público. O saldo é verificado antes de salvar: carteiras sem saldo não são guardadas.</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-5"
          onSubmit={(e) => {
            e.preventDefault();
            m.mutate();
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="wallet-label">Apelido</Label>
            <Input id="wallet-label" data-testid="add-wallet-label-input" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Ex.: Cofre principal" maxLength={60} required />
          </div>
          <div className="space-y-2">
            <Label htmlFor="wallet-address">Endereço</Label>
            <Input id="wallet-address" data-testid="add-wallet-address-input" className="font-mono-num" value={address} onChange={(e) => onAddress(e.target.value)} placeholder="0x…, bc1…, T… ou endereço Solana" required />
          </div>
          <div className="space-y-2">
            <Label>Redes a consultar</Label>
            {type ? (
              <NetworkPicker type={type} value={networks} onChange={setNetworks} testPrefix="add-wallet-network" />
            ) : (
              <p className="text-xs text-muted-foreground" data-testid="add-wallet-network-hint">{address.trim() ? "Endereço não reconhecido." : "Cole o endereço para ver as redes disponíveis."}</p>
            )}
          </div>
          <Button type="submit" data-testid="add-wallet-submit-button" className="w-full rounded-full" disabled={m.isPending || !label.trim() || !type || networks.length === 0}>
            {m.isPending ? "Verificando saldo…" : "Salvar carteira"}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
};
