import {
  BarChart3,
  Building2,
  FileText,
  Loader2,
  LogOut,
  Menu,
  MessageSquare,
  ShieldCheck,
  X,
} from "lucide-react";
import { useState } from "react";

import { ColdStartBanner } from "./components/ColdStartBanner";
import { useAuth } from "./lib/auth";
import type { RoleType } from "./lib/types";
import { ChatPage } from "./pages/ChatPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { LoginPage } from "./pages/LoginPage";
import { MetricsPage } from "./pages/MetricsPage";

type ActiveTab = "chat" | "documents" | "metrics";

const NAV_ITEMS: Array<{
  id: ActiveTab;
  label: string;
  icon: typeof MessageSquare;
}> = [
  { id: "chat", label: "Chat", icon: MessageSquare },
  { id: "documents", label: "Documents", icon: FileText },
  { id: "metrics", label: "Metrics", icon: BarChart3 },
];

const QUICK_DEMO_TENANTS: Array<{ slug: string; label: string }> = [
  { slug: "acme-fintech", label: "Acme FinTech" },
  { slug: "nova-healthtech", label: "Nova HealthTech" },
];

const ROLES: RoleType[] = ["admin", "editor", "viewer"];

function roleBadgeClasses(role: RoleType): string {
  switch (role) {
    case "admin":
      return "bg-indigo-500/20 text-indigo-300 border-indigo-500/40";
    case "editor":
      return "bg-emerald-500/20 text-emerald-300 border-emerald-500/40";
    case "viewer":
      return "bg-slate-700/60 text-slate-300 border-slate-600/60";
  }
}

export default function App() {
  const { me, token, isLoading, switchDemo, logout } = useAuth();
  const [activeTab, setActiveTab] = useState<ActiveTab>("chat");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [switchingKey, setSwitchingKey] = useState<string | null>(null);
  const [switchError, setSwitchError] = useState<string | null>(null);

  const handleQuickSwitch = async (tenantSlug: string, role: RoleType) => {
    const key = `${tenantSlug}:${role}`;
    setSwitchError(null);
    setSwitchingKey(key);
    try {
      await switchDemo(tenantSlug, role);
      setMobileMenuOpen(false);
    } catch {
      setSwitchError("Failed to switch demo tenant.");
    } finally {
      setSwitchingKey(null);
    }
  };

  if (isLoading && token && !me) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
        <ColdStartBanner />
        <div className="flex-1 flex items-center justify-center gap-2.5 text-sm text-slate-400">
          <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
          Restoring workspace session...
        </div>
      </div>
    );
  }

  if (!token || !me) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
        <ColdStartBanner />
        <LoginPage />
      </div>
    );
  }

  const isDemoTenant = QUICK_DEMO_TENANTS.some(
    (t) => t.slug === me.tenant.slug,
  );

  const sidebarContent = (
    <div className="flex flex-col h-full">
      {/* Brand */}
      <div className="px-4 py-4 border-b border-slate-800 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="h-8 w-8 rounded-lg bg-indigo-600/20 border border-indigo-500/40 flex items-center justify-center shrink-0">
            <ShieldCheck className="h-4 w-4 text-indigo-400" />
          </div>
          <div className="min-w-0">
            <div className="text-sm font-semibold text-white truncate">
              Enterprise RAG
            </div>
            <div className="text-[11px] text-slate-400 truncate">
              RLS + ACL Platform
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setMobileMenuOpen(false)}
          className="lg:hidden rounded-md p-1 text-slate-400 hover:text-white hover:bg-slate-800"
          aria-label="Close menu"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Active Tenant & User Profile */}
      <div className="p-4 border-b border-slate-800 space-y-3">
        <div className="rounded-lg bg-slate-950/80 border border-slate-800 p-3 space-y-2">
          <div className="flex items-center gap-2">
            <Building2 className="h-3.5 w-3.5 text-indigo-400 shrink-0" />
            <span className="text-xs font-semibold text-white truncate">
              {me.tenant.name}
            </span>
          </div>
          <div className="text-[11px] font-mono text-slate-500 truncate">
            {me.tenant.slug}
          </div>
          <div className="pt-1.5 border-t border-slate-800/80 flex items-center justify-between gap-2">
            <span className="text-[11px] text-slate-300 truncate">
              {me.user.email}
            </span>
            <span
              className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${roleBadgeClasses(
                me.user.role,
              )}`}
            >
              {me.user.role}
            </span>
          </div>
          <div className="flex flex-wrap gap-1 pt-0.5">
            {me.user.acl_groups.map((group) => (
              <span
                key={group}
                className="rounded bg-slate-800/90 border border-slate-700/70 px-1.5 py-0.5 text-[10px] font-mono text-slate-300"
              >
                {group}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* Navigation */}
      <nav className="p-3 space-y-1">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                setActiveTab(item.id);
                setMobileMenuOpen(false);
              }}
              className={`w-full flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                active
                  ? "bg-indigo-600/20 text-indigo-200 border border-indigo-500/40"
                  : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/70 border border-transparent"
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              {item.label}
            </button>
          );
        })}
      </nav>

      {/* Quick Demo Switcher */}
      <div className="mt-auto p-4 border-t border-slate-800 space-y-3">
        <div className="space-y-1.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            Quick Demo Switcher
          </div>
          <div className="grid grid-cols-1 gap-1.5">
            {QUICK_DEMO_TENANTS.map((demo) => {
              const isCurrent = me.tenant.slug === demo.slug;
              const targetRole: RoleType = isCurrent ? me.user.role : "admin";
              const key = `${demo.slug}:${targetRole}`;
              return (
                <button
                  key={demo.slug}
                  type="button"
                  disabled={switchingKey !== null}
                  onClick={() => {
                    void handleQuickSwitch(demo.slug, targetRole);
                  }}
                  className={`w-full flex items-center justify-between rounded-md border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                    isCurrent
                      ? "border-indigo-500/50 bg-indigo-500/15 text-indigo-200"
                      : "border-slate-800 bg-slate-950/70 text-slate-300 hover:bg-slate-800"
                  }`}
                >
                  <span className="truncate">{demo.label}</span>
                  {switchingKey === key ? (
                    <Loader2 className="h-3 w-3 animate-spin text-indigo-400" />
                  ) : isCurrent ? (
                    <span className="text-[10px] text-indigo-300">Active</span>
                  ) : null}
                </button>
              );
            })}
          </div>

          {isDemoTenant ? (
            <div className="flex items-center gap-1 pt-1">
              {ROLES.map((role) => {
                const isCurrentRole = me.user.role === role;
                const key = `${me.tenant.slug}:${role}`;
                return (
                  <button
                    key={role}
                    type="button"
                    disabled={switchingKey !== null || isCurrentRole}
                    onClick={() => {
                      void handleQuickSwitch(me.tenant.slug, role);
                    }}
                    className={`flex-1 rounded border py-1 text-[10px] font-semibold uppercase transition-colors ${
                      isCurrentRole
                        ? roleBadgeClasses(role)
                        : "border-slate-800 bg-slate-950/60 text-slate-400 hover:text-slate-200 hover:bg-slate-800"
                    }`}
                  >
                    {switchingKey === key ? "..." : role}
                  </button>
                );
              })}
            </div>
          ) : null}

          {switchError ? (
            <p className="text-[11px] text-rose-400">{switchError}</p>
          ) : null}
        </div>

        <button
          type="button"
          onClick={logout}
          className="w-full inline-flex items-center justify-center gap-2 rounded-lg border border-slate-800 bg-slate-950 hover:bg-slate-800 px-3 py-2 text-xs font-medium text-slate-300 hover:text-white transition-colors"
        >
          <LogOut className="h-3.5 w-3.5" />
          Sign Out
        </button>
      </div>
    </div>
  );

  return (
    <div className="h-screen bg-slate-950 text-slate-100 flex flex-col overflow-hidden">
      <ColdStartBanner />

      {/* Mobile Top Bar */}
      <header className="lg:hidden px-4 py-2.5 border-b border-slate-800 bg-slate-900/90 flex items-center justify-between gap-2 shrink-0">
        <button
          type="button"
          onClick={() => setMobileMenuOpen(true)}
          className="rounded-md p-1.5 text-slate-300 hover:bg-slate-800"
          aria-label="Open navigation menu"
        >
          <Menu className="h-5 w-5" />
        </button>
        <div className="text-sm font-semibold text-white truncate">
          {me.tenant.name}
        </div>
        <span
          className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${roleBadgeClasses(
            me.user.role,
          )}`}
        >
          {me.user.role}
        </span>
      </header>

      <div className="flex-1 flex min-h-0 overflow-hidden relative">
        {/* Desktop Sidebar */}
        <aside className="hidden lg:flex w-64 shrink-0 border-r border-slate-800 bg-slate-900/80 flex-col">
          {sidebarContent}
        </aside>

        {/* Mobile Drawer */}
        {mobileMenuOpen ? (
          <div className="lg:hidden fixed inset-0 z-50 flex">
            <div
              className="fixed inset-0 bg-slate-950/75 backdrop-blur-xs"
              onClick={() => setMobileMenuOpen(false)}
              aria-hidden="true"
            />
            <aside className="relative z-10 w-72 max-w-[85vw] bg-slate-900 border-r border-slate-800 flex flex-col h-full">
              {sidebarContent}
            </aside>
          </div>
        ) : null}

        {/* Active Page Content */}
        <main className="flex-1 flex flex-col min-w-0 min-h-0 overflow-hidden bg-slate-950">
          {activeTab === "chat" ? <ChatPage /> : null}
          {activeTab === "documents" ? <DocumentsPage /> : null}
          {activeTab === "metrics" ? <MetricsPage /> : null}
        </main>
      </div>
    </div>
  );
}
