import { createContext, useContext, useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { LogOut, Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { authApi, clearAppToken, errMsg, getAppToken, setAppToken } from "@/lib/api";
import { clearSeedSession } from "@/lib/seedSession";
import { clearSettingsToken } from "@/lib/settingsSession";
import { clearImportQueueStorage } from "@/lib/importQueueStore";

const AuthCtx = createContext(null);

// Wipes everything this tab kept about whoever was previously signed in: the token, the revealed-seed-phrase
// map, the import queue, the settings-page session and the React Query cache. Without this, switching
// accounts in the same tab could resume one user's import queue (or show its cached data) under the next
// user's session.
const wipeLocalSession = (qc) => {
  clearAppToken();
  clearImportQueueStorage();
  clearSeedSession();
  clearSettingsToken();
  qc.clear();
};

const LoginScreen = ({ onLoggedIn }) => {
  const qc = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const { token } = await authApi.login(username, password);
      wipeLocalSession(qc); // in case a previous account was left signed in on this same tab
      setAppToken(token);
      onLoggedIn();
    } catch (err) {
      setError(errMsg(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center px-5">
      <form onSubmit={submit} className="w-full max-w-sm space-y-5 rounded-2xl border border-border p-8" data-testid="login-form">
        <div className="flex items-center gap-2.5 text-sm font-semibold tracking-wide">
          <span className="h-2.5 w-2.5 rounded-full bg-primary" /> CARTEIRAS
        </div>
        <div className="flex items-center gap-2 text-muted-foreground text-sm">
          <Lock className="h-4 w-4" /> Acesso restrito
        </div>
        <Input placeholder="Usuário" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} data-testid="login-username-input" />
        <Input type="password" placeholder="Senha" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} data-testid="login-password-input" />
        {error && <p className="text-sm text-destructive" data-testid="login-error">{error}</p>}
        <Button type="submit" className="w-full rounded-full" disabled={busy || !username || !password} data-testid="login-submit-button">
          {busy ? "Entrando…" : "Entrar"}
        </Button>
      </form>
    </div>
  );
};

export const AuthGate = ({ children }) => {
  const qc = useQueryClient();
  const [state, setState] = useState(getAppToken() ? "checking" : "out");
  const [me, setMe] = useState(null);

  useEffect(() => {
    if (state !== "checking") return;
    authApi.me().then((data) => { setMe(data); setState("in"); }).catch(() => { wipeLocalSession(qc); setState("out"); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  useEffect(() => {
    const h = () => { wipeLocalSession(qc); setState("out"); };
    window.addEventListener("app-logout", h);
    return () => window.removeEventListener("app-logout", h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const logout = async () => {
    try { await authApi.logout(); } catch { /* ignore */ }
    wipeLocalSession(qc);
    setState("out");
  };

  if (state === "checking") return null;
  if (state === "out") return <LoginScreen onLoggedIn={() => setState("checking")} />;
  const refreshMe = () => authApi.me().then(setMe).catch(() => {});
  return <AuthCtx.Provider value={{ logout, refreshMe, allowedTypes: me?.allowed_chain_types, enabledNetworks: me?.enabled_networks, username: me?.username }}>{children}</AuthCtx.Provider>;
};

export const useAuth = () => useContext(AuthCtx);

export const LogoutButton = () => {
  const ctx = useContext(AuthCtx);
  if (!ctx) return null;
  return (
    <button type="button" onClick={ctx.logout} aria-label="Sair" title="Sair" className="text-muted-foreground transition-colors hover:text-foreground" data-testid="app-logout-button">
      <LogOut className="h-4.5 w-4.5" />
    </button>
  );
};
