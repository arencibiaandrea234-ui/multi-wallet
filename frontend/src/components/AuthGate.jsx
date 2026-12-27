import { createContext, useContext, useEffect, useState } from "react";
import { LogOut, Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { authApi, clearAppToken, errMsg, getAppToken, setAppToken } from "@/lib/api";

const AuthCtx = createContext(null);

const LoginScreen = ({ onLoggedIn }) => {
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
  const [state, setState] = useState(getAppToken() ? "checking" : "out");
  const [me, setMe] = useState(null);

  useEffect(() => {
    if (state !== "checking") return;
    authApi.me().then((data) => { setMe(data); setState("in"); }).catch(() => { clearAppToken(); setState("out"); });
  }, [state]);

  useEffect(() => {
    const h = () => setState("out");
    window.addEventListener("app-logout", h);
    return () => window.removeEventListener("app-logout", h);
  }, []);

  const logout = async () => {
    try { await authApi.logout(); } catch { /* ignore */ }
    clearAppToken();
    setState("out");
  };

  if (state === "checking") return null;
  if (state === "out") return <LoginScreen onLoggedIn={() => setState("checking")} />;
  return <AuthCtx.Provider value={{ logout, networkScope: me?.network_scope, username: me?.username }}>{children}</AuthCtx.Provider>;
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
