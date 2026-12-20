import { useMemo, useState } from "react";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { amountFmt, netName, shortAddr, usd } from "@/lib/format";

const LIMIT = 200;

export const AssetsTable = ({ tokens, showWallet = false, testPrefix = "assets" }) => {
  const [showUnpriced, setShowUnpriced] = useState(false);
  const priced = useMemo(() => tokens.filter((t) => t.value_usd !== null).sort((a, b) => b.value_usd - a.value_usd), [tokens]);
  const unpriced = useMemo(() => tokens.filter((t) => t.value_usd === null), [tokens]);
  const rows = (showUnpriced ? [...priced, ...unpriced] : priced).slice(0, LIMIT);

  return (
    <div data-testid={`${testPrefix}-table-wrap`}>
      {unpriced.length > 0 && (
        <div className="mb-4 flex items-center gap-3">
          <Switch id={`${testPrefix}-unpriced`} checked={showUnpriced} onCheckedChange={setShowUnpriced} data-testid={`${testPrefix}-unpriced-switch`} />
          <Label htmlFor={`${testPrefix}-unpriced`} className="text-sm text-muted-foreground">
            Mostrar {unpriced.length} ativos sem preço na Alchemy
          </Label>
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm" data-testid={`${testPrefix}-table`}>
          <thead>
            <tr className="border-b border-border text-left text-xs uppercase tracking-wider text-muted-foreground">
              <th className="py-3 pr-4 font-medium">Ativo</th>
              {showWallet && <th className="py-3 pr-4 font-medium">Carteira</th>}
              <th className="py-3 pr-4 font-medium">Rede</th>
              <th className="py-3 pr-4 text-right font-medium">Quantidade</th>
              <th className="py-3 pr-4 text-right font-medium">Preço</th>
              <th className="py-3 text-right font-medium">Valor</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((t, i) => (
              <tr key={`${t.wallet_id || ""}${t.network}${t.contract || "native"}${i}`} data-testid={`${testPrefix}-row`} className="border-b border-border/60 transition-colors duration-200 hover:bg-accent/40">
                <td className="py-3 pr-4">
                  <div className="font-medium">{t.symbol || "?"}</div>
                  <div className="text-xs text-muted-foreground">
                    {t.native ? "Nativo" : <span className="font-mono-num">{shortAddr(t.contract, 6)}</span>}
                  </div>
                </td>
                {showWallet && <td className="py-3 pr-4 text-muted-foreground">{t.wallet_label}</td>}
                <td className="py-3 pr-4 text-muted-foreground">{netName(t.network)}</td>
                <td className="py-3 pr-4 text-right font-mono-num">{amountFmt(t.amount)}</td>
                <td className="py-3 pr-4 text-right font-mono-num text-muted-foreground">{usd(t.price_usd)}</td>
                <td className="py-3 text-right font-mono-num font-medium">{usd(t.value_usd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <p className="py-10 text-center text-sm text-muted-foreground" data-testid={`${testPrefix}-empty`}>Nenhum ativo com saldo e preço encontrado.</p>}
      {(showUnpriced ? tokens.length : priced.length) > LIMIT && (
        <p className="pt-4 text-xs text-muted-foreground">Exibindo os {LIMIT} primeiros ativos.</p>
      )}
    </div>
  );
};
