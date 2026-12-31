import { useQuery } from "@tanstack/react-query";
import {
  BarChart3,
  Activity,
  Lightbulb,
  Calculator,
  CircleDollarSign,
  CreditCard,
  Goal,
  Import,
  LayoutDashboard,
  Menu,
  PiggyBank,
  ReceiptText,
  Settings,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Tags,
  WalletCards,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui";

export const nav = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/monthly-plan", label: "Monthly cash flow", icon: Calculator },
  { to: "/forecast-performance", label: "Forecast performance", icon: Activity },
  { to: "/what-if", label: "If I want to", icon: Sparkles },
  { to: "/transactions", label: "Transactions", icon: ReceiptText },
  { to: "/categories", label: "Categories & rules", icon: Tags },
  { to: "/accounts", label: "Accounts", icon: WalletCards },
  { to: "/analytics", label: "Analytics", icon: BarChart3 },
  { to: "/insights", label: "Financial insights", icon: Lightbulb },
  { to: "/budgets", label: "Budgets", icon: PiggyBank },
  { to: "/subscriptions", label: "Recurring costs", icon: CreditCard },
  { to: "/planner", label: "Savings planner", icon: Calculator },
  { to: "/goals", label: "Savings goals", icon: Goal },
  { to: "/imports", label: "Imports", icon: Import },
  { to: "/forecast-settings", label: "Forecast settings", icon: Settings },
  { to: "/devices", label: "Paired devices", icon: Smartphone },
];

function Brand() {
  return (
    <div className="flex items-center gap-3 px-1">
      <div className="relative flex size-10 items-center justify-center overflow-hidden rounded-2xl bg-primary text-white shadow-lg shadow-teal-950/15">
        <CircleDollarSign className="size-5" />
        <div className="absolute -bottom-2 -right-1 size-5 rounded-full bg-accent/90" />
      </div>
      <div>
        <p className="font-display text-base font-extrabold tracking-tight text-white">Ledgerly</p>
        <p className="text-[10px] font-medium tracking-wide text-teal-100/60">PRIVATE FINANCE</p>
      </div>
    </div>
  );
}

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav className="mt-6 min-h-0 flex-1 space-y-1 overflow-y-auto" aria-label="Primary navigation">
      {nav.map(({ to, label, icon: Icon, end }) => (
        <NavLink key={to} to={to} end={end} onClick={onNavigate} className={({ isActive }) => cn("group flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition", isActive ? "bg-white/12 text-white shadow-sm" : "text-teal-50/65 hover:bg-white/7 hover:text-white")}>
          <Icon className="size-[18px] shrink-0" />
          <span>{label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

export function AppLayout() {
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, retry: 1, refetchInterval: 60_000 });
  useEffect(() => setMenuOpen(false), [location.pathname]);
  useEffect(() => {
    const path = location.pathname.replace(/\/$/, "") || "/";
    const title = nav.find((item) => item.to === path)?.label
      ?? (path.startsWith("/categories/") ? "Category details" : "Page not found");
    document.title = title + " · Ledgerly";
  }, [location.pathname]);

  return (
    <div className="min-h-screen bg-background">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col bg-[#102f32] p-5 lg:flex">
        <Brand />
        <Navigation />
        <div className="mt-auto rounded-2xl border border-white/10 bg-white/[.06] p-3.5 text-teal-50/70">
          <div className="flex items-center gap-2 text-xs font-semibold text-white"><ShieldCheck className="size-4 text-emerald-300" />Local by design</div>
          <p className="mt-1.5 text-[10px] leading-4">Your financial data stays on this computer.</p>
          <div className="mt-3 flex items-center gap-1.5 text-[10px]">
            <span className={cn("size-1.5 rounded-full", health.isSuccess ? "bg-emerald-400" : health.isError ? "bg-red-400" : "animate-pulse bg-amber-300")} />
            {health.isSuccess ? "Local API connected" : health.isError ? "API unavailable" : "Checking API"}
          </div>
        </div>
      </aside>

      <header className="sticky top-0 z-20 flex h-16 items-center justify-between border-b bg-white/85 px-4 backdrop-blur-xl lg:hidden">
        <div className="flex items-center gap-2.5">
          <div className="flex size-8 items-center justify-center rounded-xl bg-primary text-white"><CircleDollarSign className="size-4" /></div>
          <span className="font-display font-extrabold text-slate-900">Ledgerly</span>
        </div>
        <Button variant="ghost" size="icon" onClick={() => setMenuOpen(true)} aria-label="Open menu"><Menu className="size-5" /></Button>
      </header>

      {menuOpen ? (
        <div className="fixed inset-0 z-50 lg:hidden">
          <button className="absolute inset-0 bg-slate-950/50 backdrop-blur-sm" aria-label="Close menu" onClick={() => setMenuOpen(false)} />
          <aside className="absolute inset-y-0 left-0 flex w-[min(82vw,320px)] flex-col bg-[#102f32] p-5 shadow-2xl animate-fade-up">
            <div className="flex items-center justify-between"><Brand /><Button variant="ghost" size="icon" className="text-white hover:bg-white/10 hover:text-white" onClick={() => setMenuOpen(false)}><X className="size-5" /></Button></div>
            <Navigation onNavigate={() => setMenuOpen(false)} />
          </aside>
        </div>
      ) : null}

      <main className="min-h-screen pb-24 lg:ml-64 lg:pb-8">
        {health.isError ? (
          <div className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-center text-xs font-medium text-amber-800">
            The local API is offline. Start the backend to load and manage your data.
          </div>
        ) : null}
        <div className="mx-auto w-full max-w-[1480px] p-4 sm:p-6 lg:p-8"><Outlet /></div>
      </main>

      <nav className="fixed inset-x-3 bottom-3 z-30 grid grid-cols-5 rounded-2xl border bg-white/95 p-1.5 shadow-xl shadow-slate-900/10 backdrop-blur lg:hidden" aria-label="Mobile navigation">
        {nav.slice(0, 4).map(({ to, label, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end} className={({ isActive }) => cn("flex flex-col items-center gap-0.5 rounded-xl px-1 py-2 text-[9px] font-semibold", isActive ? "bg-secondary text-primary" : "text-slate-500")}>
            <Icon className="size-4" /><span className="max-w-full truncate">{label}</span>
          </NavLink>
        ))}
        <button onClick={() => setMenuOpen(true)} className="flex flex-col items-center gap-0.5 rounded-xl px-1 py-2 text-[9px] font-semibold text-slate-500"><Menu className="size-4" /><span>More</span></button>
      </nav>
    </div>
  );
}
