import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Eye, EyeOff, KeyRound, Lock, LogOut, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { settingsApi, errMsg } from "@/lib/api";
import { getDeriveConcurrency, setDeriveConcurrency } from "@/lib/deriveBatch";
import { NetworksPanel } from "@/components/NetworksPanel";
import { getSettingsToken, saveSettingsToken, clearSettingsToken } from "@/lib/settingsSession";

function CreatePasswordForm({ onCreated }) {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const m = useMutation({
    mutationFn: () => settingsApi.createPassword(password),
    onSuccess: () => {
      toast.success("Senha de configurações criada");
      onCreated();
    },
    onError: (e) => toast.error(errMsg(e)),
  });

  const submit = (e) => {
    e.preventDefault();
    if (password.length < 4) return toast.error("Use ao menos 4 caracteres.");
    if (password !== confirm) return toast.error("As senhas não coincidem.");
    m.mutate();
  };

  return (
    <form onSubmit={submit} className="space-y-5" data-testid="settings-create-password-form">
      <p className="text-xs text-muted-foreground">
        Esta área guarda sua chave da Alchemy. Crie uma senha para protegê-la — ela é pedida toda vez que alguém abrir as configurações.
      </p>
      <div className="space-y-2">
        <Label htmlFor="settings-new-password">Nova senha</Label>
        <Input id="settings-new-password" type="password" data-testid="settings-create-password-input" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
      </div>
      <div className="space-y-2">
        <Label htmlFor="settings-confirm-password">Confirmar senha</Label>
        <Input id="settings-confirm-password" type="password" data-testid="settings-create-password-confirm-input" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" />
      </div>
      <Button type="submit" className="w-full rounded-full" data-testid="settings-create-password-submit" disabled={m.isPending}>
        {m.isPending ? "Criando…" : "Criar senha"}
      </Button>
    </form>
  );
}

function LoginForm({ onLoggedIn }) {
  const [password, setPassword] = useState("");
  const [reveal, setReveal] = useState(false);
  const m = useMutation({
    mutationFn: () => settingsApi.login(password),
    onSuccess: (data) => {
      saveSettingsToken(data.token);
      onLoggedIn();
    },
    onError: (e) => toast.error(errMsg(e)),
  });

  const submit = (e) => {
    e.preventDefault();
    m.mutate();
  };

  return (
    <form onSubmit={submit} className="space-y-5" data-testid="settings-login-form">
      <div className="space-y-2">
        <Label htmlFor="settings-login-password">Senha das configurações</Label>
        <div className="relative">
          <Input
            id="settings-login-password"
            type={reveal ? "text" : "password"}
            data-testid="settings-login-password-input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            className="pr-10"
          />
          <button type="button" onClick={() => setReveal((v) => !v)} data-testid="settings-login-reveal-toggle" className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground transition-colors hover:text-foreground" aria-label="Mostrar senha">
            {reveal ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
          </button>
        </div>
      </div>
      <Button type="submit" className="w-full rounded-full" data-testid="settings-login-submit" disabled={m.isPending || !password}>
        {m.isPending ? "Entrando…" : "Entrar"}
      </Button>
    </form>
  );
}

function AlchemyKeyPanel({ token, onUnauthorized }) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["settings-alchemy-key"],
    queryFn: () => settingsApi.getAlchemyKey(token),
    retry: false,
  });
  const [apiKey, setApiKey] = useState("");
  const [reveal, setReveal] = useState(false);

  useEffect(() => {
    if (isError && error?.response?.status === 401) onUnauthorized();
  }, [isError, error, onUnauthorized]);

  const m = useMutation({
    mutationFn: () => settingsApi.setAlchemyKey(token, apiKey.trim()),
    onSuccess: () => {
      toast.success("Chave da Alchemy atualizada e já em uso");
      setApiKey("");
    },
    onError: (e) => {
      if (e?.response?.status === 401) onUnauthorized();
      else toast.error(errMsg(e));
    },
  });

  const submit = (e) => {
    e.preventDefault();
    if (!apiKey.trim()) return toast.error("Informe a chave.");
    m.mutate();
  };

  return (
    <div className="space-y-6" data-testid="settings-alchemy-panel">
      <div className="rounded-2xl border border-border p-5">
        <p className="text-xs uppercase tracking-[0.2em] text-muted-foreground">Chave da Alchemy em uso</p>
        {isLoading ? (
          <p className="mt-2 text-sm text-muted-foreground">Verificando…</p>
        ) : (
          <p className="font-mono-num mt-2 text-lg" data-testid="settings-alchemy-key-preview">
            {data?.configured ? data.preview : "Nenhuma chave configurada"}
          </p>
        )}
      </div>

      <form onSubmit={submit} className="space-y-3">
        <Label htmlFor="settings-alchemy-input">Nova chave da Alchemy</Label>
        <div className="relative">
          <Input
            id="settings-alchemy-input"
            type={reveal ? "text" : "password"}
            data-testid="settings-alchemy-key-input"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder="cole a nova chave aqui"
            autoComplete="off"
            spellCheck={false}
            className="pr-10 font-mono-num"
          />
          <button type="button" onClick={() => setReveal((v) => !v)} data-testid="settings-alchemy-reveal-toggle" className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground transition-colors hover:text-foreground" aria-label="Mostrar chave">
            {reveal ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
          </button>
        </div>
        <p className="text-xs text-muted-foreground">A chave é testada na Alchemy antes de ser salva. Ela passa a valer na hora, sem precisar reiniciar nada.</p>
        <Button type="submit" className="w-full rounded-full" data-testid="settings-alchemy-key-submit" disabled={m.isPending}>
          {m.isPending ? "Validando…" : "Salvar chave"}
        </Button>
      </form>
    </div>
  );
}

function ScanConfigPanel({ token, onUnauthorized }) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["settings-scan-config"],
    queryFn: () => settingsApi.getScanConfig(token),
    retry: false,
  });
  const [concurrency, setConcurrency] = useState(5);
  const [deriveConcurrency, setLocalDerive] = useState(getDeriveConcurrency());

  useEffect(() => {
    if (isError && error?.response?.status === 401) onUnauthorized();
  }, [isError, error, onUnauthorized]);
  useEffect(() => {
    if (data) setConcurrency(data.concurrency);
  }, [data]);

  const m = useMutation({
    mutationFn: () => settingsApi.setScanConfig(token, concurrency),
    onSuccess: () => toast.success("Configuração de verificação salva"),
    onError: (e) => {
      if (e?.response?.status === 401) onUnauthorized();
      else toast.error(errMsg(e));
    },
  });

  return (
    <div className="space-y-5 rounded-2xl border border-border p-5" data-testid="settings-scan-config-panel">
      <p className="text-xs font-medium uppercase tracking-[0.2em] text-muted-foreground">Velocidade das consultas</p>
      <div className="space-y-2">
        <Label htmlFor="scan-concurrency">Consultas simultâneas na Alchemy (1-10)</Label>
        <Input
          id="scan-concurrency"
          type="number"
          min={1}
          max={10}
          data-testid="settings-scan-concurrency-input"
          value={isLoading ? "" : concurrency}
          onChange={(e) => setConcurrency(Math.min(10, Math.max(1, Number(e.target.value) || 1)))}
          disabled={isLoading}
        />
        <p className="text-xs text-muted-foreground">Mais simultâneas verifica mais rápido, mas aumenta a chance de limite de taxa (429) na sua chave.</p>
        <Button className="w-full rounded-full" onClick={() => m.mutate()} disabled={m.isPending || isLoading} data-testid="settings-scan-concurrency-save">
          {m.isPending ? "Salvando…" : "Salvar"}
        </Button>
      </div>
      <div className="space-y-2 border-t border-border pt-4">
        <Label htmlFor="derive-concurrency">Lotes em paralelo ao derivar frases (2-4, só este navegador)</Label>
        <Input
          id="derive-concurrency"
          type="number"
          min={2}
          max={4}
          data-testid="settings-derive-concurrency-input"
          value={deriveConcurrency}
          onChange={(e) => {
            const v = Math.min(4, Math.max(2, Number(e.target.value) || 2));
            setLocalDerive(v);
            setDeriveConcurrency(v);
            toast.success("Aplicado às próximas importações nesta aba");
          }}
        />
        <p className="text-xs text-muted-foreground">Mais paralelo deriva mais rápido, mas usa mais CPU do navegador.</p>
      </div>
    </div>
  );
}

function ChangePasswordForm({ token, onUnauthorized }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const m = useMutation({
    mutationFn: () => settingsApi.changePassword(token, current, next),
    onSuccess: () => {
      toast.success("Senha alterada. Faça login novamente.");
      clearSettingsToken();
      onUnauthorized();
    },
    onError: (e) => {
      if (e?.response?.status === 401 && !current) onUnauthorized();
      else toast.error(errMsg(e));
    },
  });

  const submit = (e) => {
    e.preventDefault();
    if (next.length < 4) return toast.error("Use ao menos 4 caracteres na nova senha.");
    m.mutate();
  };

  return (
    <form onSubmit={submit} className="space-y-3 rounded-2xl border border-border p-5" data-testid="settings-change-password-form">
      <p className="text-xs font-medium uppercase tracking-[0.2em] text-muted-foreground">Trocar senha das configurações</p>
      <div className="space-y-2">
        <Label htmlFor="settings-current-password">Senha atual</Label>
        <Input id="settings-current-password" type="password" data-testid="settings-current-password-input" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" />
      </div>
      <div className="space-y-2">
        <Label htmlFor="settings-next-password">Nova senha</Label>
        <Input id="settings-next-password" type="password" data-testid="settings-new-password-input" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" />
      </div>
      <Button type="submit" variant="outline" className="w-full rounded-full" data-testid="settings-change-password-submit" disabled={m.isPending}>
        {m.isPending ? "Salvando…" : "Trocar senha"}
      </Button>
    </form>
  );
}

export default function Settings() {
  const queryClient = useQueryClient();
  const [token, setToken] = useState(() => getSettingsToken());
  const { data: status, isLoading } = useQuery({ queryKey: ["settings-status"], queryFn: settingsApi.status });

  const handleUnauthorized = () => {
    clearSettingsToken();
    setToken(null);
    queryClient.invalidateQueries({ queryKey: ["settings-status"] });
  };

  const logout = () => {
    if (token) settingsApi.logout(token).catch(() => {});
    clearSettingsToken();
    setToken(null);
  };

  return (
    <div className="mx-auto max-w-md px-5 pb-24 pt-10 sm:px-8">
      <div className="mb-8 flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-full bg-primary/15 text-primary"><KeyRound className="h-5 w-5" /></span>
        <div>
          <h1 className="text-xl font-semibold">Configurações</h1>
          <p className="text-xs text-muted-foreground">Suas redes e a chave da Alchemy deste usuário.</p>
        </div>
      </div>

      <div className="mb-8"><NetworksPanel /></div>

      {isLoading && <p className="text-sm text-muted-foreground">Carregando…</p>}

      {!isLoading && status && !status.password_set && (
        <CreatePasswordForm onCreated={() => queryClient.invalidateQueries({ queryKey: ["settings-status"] })} />
      )}

      {!isLoading && status?.password_set && !token && <LoginForm onLoggedIn={() => setToken(getSettingsToken())} />}

      {!isLoading && status?.password_set && token && (
        <div className="space-y-8" data-testid="settings-authenticated">
          <div className="flex items-center justify-between gap-3 rounded-2xl border border-emerald-400/30 bg-emerald-400/5 p-4 text-xs text-emerald-300">
            <span className="flex items-center gap-2"><ShieldCheck className="h-4 w-4" /> Sessão ativa nesta aba</span>
            <button type="button" onClick={logout} data-testid="settings-logout-button" className="flex items-center gap-1.5 text-muted-foreground transition-colors hover:text-foreground">
              <LogOut className="h-3.5 w-3.5" /> Sair
            </button>
          </div>
          <AlchemyKeyPanel token={token} onUnauthorized={handleUnauthorized} />
          <ScanConfigPanel token={token} onUnauthorized={handleUnauthorized} />
          <ChangePasswordForm token={token} onUnauthorized={handleUnauthorized} />
        </div>
      )}

      <p className="mt-10 flex items-start gap-2 text-xs text-muted-foreground">
        <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0" /> A senha fica só neste app (criptografada no banco). A sessão some ao fechar a aba.
      </p>
    </div>
  );
}
