"use client";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { usePathname, useRouter } from "next/navigation";
import { apiRequest } from "./api";

import type {
  AuthSession,
  AuthUser,
  LoginResponse,
  Role,
} from "./types";

const SESSION_KEY = "kms_session";

interface AuthContextValue {
  user: AuthUser | null;
  token: string | null;
  session: AuthSession | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<AuthSession>;
  signup: (
    fullName: string,
    email: string,
    password: string,
    // organizationName: string
  ) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function normalizeRole(role?: string | null): Role | null {
  if (!role) return null;

  const normalized = role.toUpperCase();

  if (
    normalized === "OWNER" ||
    normalized === "ADMIN" ||
    normalized === "MEMBER" ||
    normalized === "VIEWER"
  ) {
    return normalized;
  }

  return null;
}

function toAuthSession(response: LoginResponse): AuthSession {
  const onboarding = "onboarding" in response && response.onboarding === true;

  return {
    accessToken: response.access_token,
    tokenType: response.token_type,
    expiresIn: response.expires_in,
    onboarding,
    user: {
      id: response.user.id,
      email: response.user.email,
      full_name: response.user.full_name,
      organization_id: response.user.organization_id,
      role: normalizeRole(response.user.role),
    },
  };
}

function isSessionValid(session: AuthSession): boolean {
  if (!session.accessToken || !session.expiresIn) return false;

  const expiresAt = Number(
    (session as AuthSession & { expiresAt?: number }).expiresAt
  );

  return !expiresAt || Date.now() < expiresAt;
}

let cachedRaw: string | null = null;
let cachedSession: AuthSession | null = null;

function readStoredSession(): AuthSession | null {
  if (typeof window === "undefined") return null;
  try {
    const stored = localStorage.getItem(SESSION_KEY);
    if (stored === cachedRaw) return cachedSession;
    cachedRaw = stored;
    if (!stored) {
      cachedSession = null;
      return null;
    }
    const parsed = JSON.parse(stored) as AuthSession;
    if (isSessionValid(parsed)) {
      cachedSession = parsed;
      return parsed;
    }
    localStorage.removeItem(SESSION_KEY);
    cachedRaw = null;
    cachedSession = null;
    return null;
  } catch {
    localStorage.removeItem(SESSION_KEY);
    cachedRaw = null;
    cachedSession = null;
    return null;
  }
}

function notifySessionChange() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event("kms-session"));
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const session = useSyncExternalStore<AuthSession | null>(
    (onStoreChange) => {
      if (typeof window === "undefined") return () => {};
      const handler = (e: StorageEvent) => {
        if (e.key === SESSION_KEY) {
          cachedRaw = null;
          onStoreChange();
        }
      };
      const local = () => onStoreChange();
      window.addEventListener("storage", handler);
      window.addEventListener("kms-session", local);
      return () => {
        window.removeEventListener("storage", handler);
        window.removeEventListener("kms-session", local);
      };
    },
    readStoredSession,
    () => null
  );
  const loading = useSyncExternalStore<boolean>(
    () => () => {},
    () => false,
    () => true
  );

  const login = useCallback(
    async (email: string, password: string): Promise<AuthSession> => {
      const response = await apiRequest<LoginResponse>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });

      const nextSession = toAuthSession(response);
      const expiresAt = Date.now() + nextSession.expiresIn * 1000;

      const persistedSession = {
        ...nextSession,
        expiresAt,
      } as AuthSession;

      localStorage.setItem(SESSION_KEY, JSON.stringify(persistedSession));
      cachedRaw = JSON.stringify(persistedSession);
      cachedSession = persistedSession;
      notifySessionChange();

      return persistedSession;
    },
    []
  );

  const signup = useCallback(
    async (
      fullName: string,
      email: string,
      password: string,
      // organizationName: string
    ) => {
      await apiRequest("/auth/signup/", {
        method: "POST",
        body: JSON.stringify({
          full_name: fullName,
          email,
          password,
          // parent_organization_name: organizationName,
        }),
      });
    },
    []
  );

  const logout = useCallback(() => {
    localStorage.removeItem(SESSION_KEY);
    cachedRaw = null;
    cachedSession = null;
    notifySessionChange();
  }, []);

  const value: AuthContextValue = {
    user: session?.user ?? null,
    token: session?.accessToken ?? null,
    session,
    loading,
    login,
    signup,
    logout,
  };

  return (
    <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);

  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider.");
  }

  return context;
}

const emptySubscribe = () => () => {};

export function RequireAuth({
  children,
  mode,
}: {
  children: ReactNode;
  mode?: "app";
}) {
  const { session, loading } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const mounted = useSyncExternalStore(emptySubscribe, () => true, () => false);
  const onboardingRouteAllowed = pathname === "/organization";

  useEffect(() => {
    if (!mounted || loading) return;

    if (!session) {
      router.replace("/sign-in");
      return;
    }

    if (session.onboarding && !onboardingRouteAllowed) {
      router.replace("/organization");
    }
  }, [mounted, loading, onboardingRouteAllowed, session, router]);

  if (
    !mounted ||
    loading ||
    !session ||
    (mode === "app" && session.onboarding && !onboardingRouteAllowed)
  ) {
    return null;
  }

  return <>{children}</>;
}

export function RedirectIfAuthenticated({
  children,
}: {
  children: ReactNode;
}) {
  const { session, loading } = useAuth();
  const router = useRouter();
  const mounted = useSyncExternalStore(emptySubscribe, () => true, () => false);

  useEffect(() => {
    if (!mounted || loading || !session) return;

    router.replace(session.onboarding ? "/organization" : "/");
  }, [mounted, loading, session, router]);

  if (!mounted || loading || session) return null;

  return <>{children}</>;
}
