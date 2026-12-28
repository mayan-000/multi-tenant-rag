import { useQuery } from "@tanstack/react-query";
import {
  AlertCircle,
  Building2,
  KeyRound,
  Loader2,
  Shield,
  ShieldCheck,
  UserPlus,
  Users,
} from "lucide-react";
import { useState, type FormEvent } from "react";

import { ApiError, fetchDemoTenants } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { RoleType } from "../lib/types";

function roleBadgeStyle(role: RoleType): string {
  switch (role) {
    case "admin":
      return "bg-indigo-500/20 text-indigo-300 border-indigo-500/40";
    case "editor":
      return "bg-emerald-500/20 text-emerald-300 border-emerald-500/40";
    case "viewer":
      return "bg-slate-700/60 text-slate-300 border-slate-600/60";
  }
}

export function LoginPage() {
  const { login, register, switchDemo } = useAuth();
  const [authTab, setAuthTab] = useState<"login" | "register">("login");
  const [error, setError] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  // Login fields
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");

  // Register fields
  const [tenantName, setTenantName] = useState("");
  const [tenantSlug, setTenantSlug] = useState("");
  const [regEmail, setRegEmail] = useState("");
  const [regPassword, setRegPassword] = useState("");

  const demoTenantsQuery = useQuery({
    queryKey: ["demo-tenants"],
    queryFn: ({ signal }) => fetchDemoTenants(signal),
    retry: 2,
    staleTime: 60_000,
  });

  const handleDemoSwitch = async (tenantSlugValue: string, role: RoleType) => {
    const key = `demo:${tenantSlugValue}:${role}`;
    setError(null);
    setBusyKey(key);
    try {
      await switchDemo(tenantSlugValue, role);
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.detail
          : "Failed to switch demo tenant. Is the backend running?",
      );
    } finally {
      setBusyKey(null);
    }
  };

  const handleLoginSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setBusyKey("login");
    try {
      await login({ email: loginEmail.trim(), password: loginPassword });
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.detail : "Unable to sign in.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleRegisterSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setBusyKey("register");
    try {
      await register({
        tenant_name: tenantName.trim(),
        tenant_slug: tenantSlug.trim().toLowerCase(),
        email: regEmail.trim(),
        password: regPassword,
      });
    } catch (err: unknown) {
      setError(
        err instanceof ApiError ? err.detail : "Unable to create tenant.",
      );
    } finally {
      setBusyKey(null);
    }
  };

  const handleTenantNameChange = (value: string) => {
    setTenantName(value);
    const autoSlug = value
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 64);
    if (!tenantSlug || tenantSlug === autoSlug.slice(0, tenantSlug.length)) {
      setTenantSlug(autoSlug);
    }
  };

  return (
    <div className="min-h-[calc(100vh-40px)] flex flex-col justify-between bg-slate-950 text-slate-100 px-4 py-8 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-6xl space-y-8">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 border-b border-slate-800/80 pb-6">
          <div className="space-y-1.5">
            <div className="inline-flex items-center gap-2 rounded-full bg-indigo-500/10 border border-indigo-500/30 px-3 py-1 text-xs font-medium text-indigo-300">
              <ShieldCheck className="h-3.5 w-3.5" />
              PostgreSQL RLS + ACL-Filtered Hybrid RAG
            </div>
            <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-white">
              Multi-Tenant Enterprise RAG Platform
            </h1>
            <p className="text-sm text-slate-400 max-w-2xl">
              Sign in with a one-click demo persona to test tenant isolation and
              document-level ACL filtering, or create your own isolated workspace.
            </p>
          </div>
        </div>

        {error ? (
          <div
            role="alert"
            className="rounded-lg bg-rose-950/70 border border-rose-700/60 px-4 py-3 text-sm text-rose-200 flex items-start gap-2.5"
          >
            <AlertCircle className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        ) : null}

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Left: One-Click Demo Tenant Switcher */}
          <section className="lg:col-span-7 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4 text-indigo-400" />
                <h2 className="text-base font-semibold text-slate-100">
                  One-Click Demo Tenant Switcher
                </h2>
              </div>
              <span className="text-xs text-slate-400">
                Compare RLS &amp; ACL access instantly
              </span>
            </div>

            {demoTenantsQuery.isLoading ? (
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 flex items-center justify-center gap-2 text-sm text-slate-400">
                <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
                Loading demo tenants...
              </div>
            ) : demoTenantsQuery.isError ? (
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-6 text-sm text-slate-400 space-y-3">
                <p>
                  Could not fetch demo tenants from the backend API. Once the
                  backend finishes waking up, retry below.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    void demoTenantsQuery.refetch();
                  }}
                  className="rounded-md bg-slate-800 hover:bg-slate-700 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors"
                >
                  Reload Demo Tenants
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {(demoTenantsQuery.data ?? []).map((tenant) => (
                  <div
                    key={tenant.slug}
                    className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-4 flex flex-col justify-between"
                  >
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <Building2 className="h-4 w-4 text-indigo-400 shrink-0" />
                        <h3 className="text-sm font-semibold text-white">
                          {tenant.name}
                        </h3>
                      </div>
                      <p className="text-xs font-mono text-slate-500">
                        {tenant.slug}
                      </p>
                    </div>

                    <div className="space-y-2.5">
                      {tenant.personas.map((persona) => {
                        const key = `demo:${tenant.slug}:${persona.role}`;
                        const isBusy = busyKey === key;
                        return (
                          <button
                            key={persona.email}
                            type="button"
                            disabled={busyKey !== null}
                            onClick={() => {
                              void handleDemoSwitch(tenant.slug, persona.role);
                            }}
                            className="w-full text-left rounded-lg border border-slate-800 bg-slate-950/70 hover:bg-slate-800/80 hover:border-indigo-500/50 disabled:opacity-60 p-3 transition-all group"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span
                                className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${roleBadgeStyle(
                                  persona.role,
                                )}`}
                              >
                                {persona.role}
                              </span>
                              {isBusy ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-400" />
                              ) : (
                                <span className="text-[11px] text-slate-400 group-hover:text-indigo-300 transition-colors">
                                  Enter →
                                </span>
                              )}
                            </div>
                            <div className="mt-1.5 text-xs text-slate-300 truncate">
                              {persona.email}
                            </div>
                            <div className="mt-2 flex flex-wrap gap-1">
                              {persona.acl_groups.map((group) => (
                                <span
                                  key={group}
                                  className="rounded bg-slate-800/90 border border-slate-700/70 px-1.5 py-0.5 text-[10px] font-mono text-slate-300"
                                >
                                  {group}
                                </span>
                              ))}
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Right: Standard Sign In / Create Tenant */}
          <section className="lg:col-span-5 rounded-xl border border-slate-800 bg-slate-900/70 p-5 sm:p-6 space-y-5">
            <div className="grid grid-cols-2 rounded-lg bg-slate-950 p-1 border border-slate-800">
              <button
                type="button"
                onClick={() => {
                  setAuthTab("login");
                  setError(null);
                }}
                className={`flex items-center justify-center gap-1.5 rounded-md py-2 text-xs font-semibold transition-colors ${
                  authTab === "login"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <KeyRound className="h-3.5 w-3.5" />
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setAuthTab("register");
                  setError(null);
                }}
                className={`flex items-center justify-center gap-1.5 rounded-md py-2 text-xs font-semibold transition-colors ${
                  authTab === "register"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <UserPlus className="h-3.5 w-3.5" />
                Create Tenant
              </button>
            </div>

            {authTab === "login" ? (
              <form
                onSubmit={(e) => {
                  void handleLoginSubmit(e);
                }}
                className="space-y-4"
              >
                <div className="space-y-1.5">
                  <label
                    htmlFor="login-email"
                    className="block text-xs font-medium text-slate-300"
                  >
                    Work Email
                  </label>
                  <input
                    id="login-email"
                    type="email"
                    required
                    autoComplete="email"
                    value={loginEmail}
                    onChange={(e) => setLoginEmail(e.target.value)}
                    placeholder="admin@acme.demo"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                </div>
                <div className="space-y-1.5">
                  <label
                    htmlFor="login-password"
                    className="block text-xs font-medium text-slate-300"
                  >
                    Password
                  </label>
                  <input
                    id="login-password"
                    type="password"
                    required
                    autoComplete="current-password"
                    value={loginPassword}
                    onChange={(e) => setLoginPassword(e.target.value)}
                    placeholder="••••••••"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busyKey !== null}
                  className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-60 px-4 py-2.5 text-sm font-semibold text-white transition-colors"
                >
                  {busyKey === "login" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : null}
                  Sign In
                </button>
              </form>
            ) : (
              <form
                onSubmit={(e) => {
                  void handleRegisterSubmit(e);
                }}
                className="space-y-3.5"
              >
                <div className="space-y-1.5">
                  <label
                    htmlFor="reg-tenant-name"
                    className="block text-xs font-medium text-slate-300"
                  >
                    Organization Name
                  </label>
                  <input
                    id="reg-tenant-name"
                    type="text"
                    required
                    minLength={2}
                    maxLength={100}
                    value={tenantName}
                    onChange={(e) => handleTenantNameChange(e.target.value)}
                    placeholder="Horizon Labs"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                </div>
                <div className="space-y-1.5">
                  <label
                    htmlFor="reg-tenant-slug"
                    className="block text-xs font-medium text-slate-300"
                  >
                    Tenant Slug
                  </label>
                  <input
                    id="reg-tenant-slug"
                    type="text"
                    required
                    minLength={2}
                    maxLength={64}
                    pattern="^[a-z0-9-]+$"
                    value={tenantSlug}
                    onChange={(e) => setTenantSlug(e.target.value)}
                    placeholder="horizon-labs"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm font-mono text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                  <p className="text-[11px] text-slate-500">
                    Lowercase letters, numbers, and hyphens only.
                  </p>
                </div>
                <div className="space-y-1.5">
                  <label
                    htmlFor="reg-email"
                    className="block text-xs font-medium text-slate-300"
                  >
                    Admin Email
                  </label>
                  <input
                    id="reg-email"
                    type="email"
                    required
                    autoComplete="email"
                    value={regEmail}
                    onChange={(e) => setRegEmail(e.target.value)}
                    placeholder="you@horizonlabs.io"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                </div>
                <div className="space-y-1.5">
                  <label
                    htmlFor="reg-password"
                    className="block text-xs font-medium text-slate-300"
                  >
                    Password (min 8 chars)
                  </label>
                  <input
                    id="reg-password"
                    type="password"
                    required
                    minLength={8}
                    maxLength={128}
                    autoComplete="new-password"
                    value={regPassword}
                    onChange={(e) => setRegPassword(e.target.value)}
                    placeholder="••••••••"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busyKey !== null}
                  className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-60 px-4 py-2.5 text-sm font-semibold text-white transition-colors"
                >
                  {busyKey === "register" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : null}
                  Create Tenant Workspace
                </button>
              </form>
            )}
          </section>
        </div>
      </div>

      {/* Free-tier Data Privacy Reminder Footer */}
      <footer className="mx-auto mt-10 w-full max-w-6xl border-t border-slate-800/80 pt-4 text-xs text-slate-400 flex items-start sm:items-center gap-2">
        <Shield className="h-4 w-4 text-amber-400 shrink-0 mt-0.5 sm:mt-0" />
        <p>
          <span className="font-medium text-slate-300">
            Free-Tier Data Privacy Notice:
          </span>{" "}
          This portfolio demo uses free-tier Gemini APIs whose inputs may be
          used by Google to improve products. Do not upload confidential PII,
          customer records, or production secrets.
        </p>
      </footer>
    </div>
  );
}
