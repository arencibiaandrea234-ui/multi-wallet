export const usd = (v) =>
  v === null || v === undefined
    ? "—"
    : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: v < 1 ? 6 : 2 }).format(v);

export const shortAddr = (a, n = 6) => (a && a.length > 2 * n + 2 ? `${a.slice(0, n)}…${a.slice(-4)}` : a || "");

export const amountFmt = (s) => {
  if (s === null || s === undefined) return "—";
  const [i, f = ""] = s.split(".");
  const int = i.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return f ? `${int},${f.slice(0, 8)}` : int;
};

export const dateFmt = (iso) =>
  iso ? new Date(iso).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—";

export const NET_NAMES = {
  "eth-mainnet": "Ethereum",
  "base-mainnet": "Base",
  "arb-mainnet": "Arbitrum",
  "opt-mainnet": "Optimism",
  "polygon-mainnet": "Polygon",
  "bnb-mainnet": "BNB Chain",
  "avax-mainnet": "Avalanche",
  "solana-mainnet": "Solana",
};
export const netName = (id) => NET_NAMES[id] || id;
