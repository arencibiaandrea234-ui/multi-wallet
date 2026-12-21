import "@/App.css";
import { BrowserRouter, Routes, Route, Link, Navigate } from "react-router-dom";
import { Settings as SettingsIcon } from "lucide-react";
import { Toaster } from "@/components/ui/sonner";
import Overview from "@/pages/Overview";
import WalletDetail from "@/pages/WalletDetail";
import ImportSeed from "@/pages/ImportSeed";
import Settings from "@/pages/Settings";
import { ImportQueueProvider } from "@/lib/importQueueStore";
import { AuthGate, LogoutButton } from "@/components/AuthGate";
import { ImportIndicator } from "@/components/ImportIndicator";

export default function App() {
  return (
    <BrowserRouter>
      <AuthGate>
      <ImportQueueProvider>
        <header className="border-b border-border">
          <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-4 sm:px-8">
            <Link to="/" data-testid="app-logo-link" className="flex items-center gap-2.5 text-sm font-semibold tracking-wide">
              <span className="h-2.5 w-2.5 rounded-full bg-primary" /> CARTEIRAS
            </Link>
            <ImportIndicator />
            <div className="flex items-center gap-4">
              <Link to="/settings" data-testid="app-settings-link" className="text-muted-foreground transition-colors hover:text-foreground" aria-label="Configurações">
                <SettingsIcon className="h-4.5 w-4.5" />
              </Link>
              <LogoutButton />
            </div>
          </div>
        </header>
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/wallets" element={<Navigate to="/" replace />} />
          <Route path="/wallets/:id" element={<WalletDetail />} />
          <Route path="/import" element={<ImportSeed />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
        <Toaster theme="dark" />
      </ImportQueueProvider>
      </AuthGate>
    </BrowserRouter>
  );
}
