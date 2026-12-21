import "@/App.css";
import { BrowserRouter, Routes, Route, Link } from "react-router-dom";
import { Toaster } from "@/components/ui/sonner";
import Overview from "@/pages/Overview";
import WalletDetail from "@/pages/WalletDetail";
import ImportSeed from "@/pages/ImportSeed";
import WalletsTable from "@/pages/WalletsTable";

export default function App() {
  return (
    <BrowserRouter>
      <header className="border-b border-border">
        <div className="mx-auto flex max-w-6xl items-center px-5 py-4 sm:px-8">
          <Link to="/" data-testid="app-logo-link" className="flex items-center gap-2.5 text-sm font-semibold tracking-wide">
            <span className="h-2.5 w-2.5 rounded-full bg-primary" /> CARTEIRAS
          </Link>
        </div>
      </header>
      <Routes>
        <Route path="/" element={<Overview />} />
        <Route path="/wallets" element={<WalletsTable />} />
        <Route path="/wallets/:id" element={<WalletDetail />} />
        <Route path="/import" element={<ImportSeed />} />
      </Routes>
      <Toaster theme="dark" />
    </BrowserRouter>
  );
}
