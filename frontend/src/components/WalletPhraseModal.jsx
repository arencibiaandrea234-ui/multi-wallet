import { useState } from "react";
import { Copy, Eye, EyeOff } from "lucide-react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { derivationPath, solanaDerivationPath, tronDerivationPath, btcLegacyDerivationPath, btcSegwitDerivationPath } from "@/lib/mnemonic";
import { getPhraseForAddress } from "@/lib/seedSession";

const pathFor = (wallet) => {
  if (wallet.chain_type === "solana") return solanaDerivationPath(wallet.derivation_index);
  if (wallet.chain_type === "tron") return tronDerivationPath(wallet.derivation_index);
  if (wallet.chain_type === "bitcoin") return wallet.address?.startsWith("bc1") ? btcSegwitDerivationPath(wallet.derivation_index) : btcLegacyDerivationPath(wallet.derivation_index);
  return derivationPath(wallet.derivation_index);
};

export const WalletPhraseModal = ({ wallet, open, onOpenChange }) => {
  const [reveal, setReveal] = useState(false);
  const phrase = wallet.source === "seed_import" ? getPhraseForAddress(wallet.address) : null;
  const path = pathFor(wallet);
  const copy = (text, label) => navigator.clipboard.writeText(text).then(() => toast.success(`${label} copiado(a)`));

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="wallet-phrase-modal" className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{wallet.label}</DialogTitle>
          <DialogDescription>
            {wallet.source === "seed_import" ? `Conta derivada no caminho ${path}` : "Carteira adicionada manualmente"}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div>
            <p className="mb-1 text-xs text-muted-foreground">Endereço</p>
            <button onClick={() => copy(wallet.address, "Endereço")} data-testid="phrase-modal-copy-address-button" className="font-mono-num flex w-full items-center justify-between gap-2 rounded-lg border border-border bg-secondary/40 p-3 text-left text-xs transition-colors hover:border-primary/50">
              <span className="break-all">{wallet.address}</span>
              <Copy className="h-3.5 w-3.5 shrink-0" />
            </button>
          </div>
          <div>
            <p className="mb-1 text-xs text-muted-foreground">Frase de recuperação (12 palavras)</p>
            {phrase ? (
              <div className="relative">
                <div data-testid="phrase-modal-phrase-text" className={`font-mono-num rounded-lg border border-border bg-secondary/40 p-3 pr-10 text-xs leading-relaxed break-words ${reveal ? "" : "blur-sm select-none"}`}>
                  {phrase}
                </div>
                <button type="button" onClick={() => setReveal((v) => !v)} data-testid="phrase-modal-reveal-toggle" className="absolute right-3 top-3 text-muted-foreground hover:text-foreground">
                  {reveal ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            ) : (
              <p className="text-xs text-muted-foreground" data-testid="phrase-modal-unavailable">
                {wallet.source === "seed_import"
                  ? "Frase não disponível nesta sessão. Reimporte para visualizá-la de novo."
                  : "Esta carteira foi adicionada manualmente; não há frase associada a ela."}
              </p>
            )}
          </div>
          {phrase && reveal && (
            <Button variant="outline" size="sm" className="rounded-full" data-testid="phrase-modal-copy-phrase-button" onClick={() => copy(phrase, "Frase")}>
              <Copy className="mr-2 h-3.5 w-3.5" /> Copiar frase
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
};

