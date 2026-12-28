import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  ApiError,
  fetchMe,
  login as apiLogin,
  register as apiRegister,
  switchDemoTenant as apiSwitchDemoTenant,
} from "./api";
import type {
  LoginRequest,
  MeResponse,
  RegisterRequest,
  RoleType,
  TokenResponse,
} from "./types";

const TOKEN_STORAGE_KEY = "rag_access_token";

interface AuthContextValue {
  token: string | null;
  me: MeResponse | null;
  isLoading: boolean;
  login: (req: LoginRequest) => Promise<void>;
  register: (req: RegisterRequest) => Promise<void>;
  switchDemo: (tenantSlug: string, role: RoleType) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function readStoredToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStoredToken(token: string | null): void {
  try {
    if (token) {
      window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors in restricted environments.
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(() => readStoredToken());
  const [me, setMe] = useState<MeResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(() => Boolean(readStoredToken()));

  const applySession = useCallback(
    (res: TokenResponse) => {
      writeStoredToken(res.access_token);
      setToken(res.access_token);
      setMe({ user: res.user, tenant: res.tenant });
      setIsLoading(false);
      queryClient.clear();
    },
    [queryClient],
  );

  const logout = useCallback(() => {
    writeStoredToken(null);
    setToken(null);
    setMe(null);
    setIsLoading(false);
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => {
    if (!token) {
      setMe(null);
      setIsLoading(false);
      return;
    }

    if (me) {
      setIsLoading(false);
      return;
    }

    const controller = new AbortController();
    setIsLoading(true);

    fetchMe(token, controller.signal)
      .then((profile) => {
        setMe(profile);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        if (err instanceof ApiError && err.status === 401) {
          writeStoredToken(null);
          setToken(null);
          setMe(null);
        }
        setIsLoading(false);
      });

    return () => {
      controller.abort();
    };
  }, [token, me]);

  const login = useCallback(
    async (req: LoginRequest) => {
      const res = await apiLogin(req);
      applySession(res);
    },
    [applySession],
  );

  const register = useCallback(
    async (req: RegisterRequest) => {
      const res = await apiRegister(req);
      applySession(res);
    },
    [applySession],
  );

  const switchDemo = useCallback(
    async (tenantSlug: string, role: RoleType) => {
      const res = await apiSwitchDemoTenant({ tenant_slug: tenantSlug, role });
      applySession(res);
    },
    [applySession],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      token,
      me,
      isLoading,
      login,
      register,
      switchDemo,
      logout,
    }),
    [token, me, isLoading, login, register, switchDemo, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return ctx;
}
