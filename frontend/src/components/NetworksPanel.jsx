import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { api, errMsg } from "@/lib/api";
import { useAuth } from "@/components/AuthGate";

export function NetworksPanel() {
  const qc = useQueryClient();
  const auth = useAuth();
  const { data, isLoading } = useQuery({ queryKey: ["profile-networks"], queryFn: api.profileNetworks });
  const [sel, setSel] = useState([]);

  useEffect(() => {
    if (data) setSel(data.enabled);
  }, [data]);

  const m = useMutation({
    mutationFn: () => api.setProfileNetworks(sel),
    onSuccess: (res) => {
      toast.success("Redes salvas no seu perfil");
      setSel(res.enabled);
      qc.invalidateQueries({ queryKey: ["profile-networks"] });
      qc.invalidateQueries({ queryKey: ["networks"] });
      auth?.refreshMe?.();
    },
    onError: (e) => toast.error(errMsg(e)),
  });

  const toggle = (id) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const dirty = data && (sel.length !== data.enabled.length || sel.some((x) => !data.enabled.includes(x)));

  return (
    <div className="space-y-4 rounded-2xl border border-border p-5" data-testid="settings-networks-panel">
      <div>
        <p className="text-xs font-medium uppercase tracking-[0.2em] text-muted-foreground">Minhas redes{auth?.username ? ` · ${auth.username}` : ""}</p>
        <p className="mt-2 text-xs text-muted-foreground">Só estas redes são consultadas ao importar frases, verificar saldos e adicionar carteiras. Vale apenas para o seu usuário.</p>
      </div>
      {isLoading ? (
        <p className="text-sm text-muted-foreground">Carregando…</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {data?.available.map((n) => {
            const on = sel.includes(n.id);
            return (
              <button
                key={n.id}
                type="button"
                onClick={() => toggle(n.id)}
                aria-pressed={on}
                data-testid={`profile-network-chip-${n.id}`}
                className={`rounded-full border px-3 py-1.5 text-xs transition-colors duration-200 ${on ? "border-primary bg-primary text-primary-foreground" : "border-border text-muted-foreground hover:border-primary/60 hover:text-foreground"}`}
              >
                {n.name}
              </button>
            );
          })}
        </div>
      )}
      <Button className="w-full rounded-full" onClick={() => m.mutate()} disabled={m.isPending || !dirty || sel.length === 0} data-testid="profile-networks-save-button">
        {m.isPending ? "Salvando…" : "Salvar redes"}
      </Button>
    </div>
  );
}
