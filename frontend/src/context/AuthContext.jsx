import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import {
  setAuthTokenProvider,
  setUnauthorizedHandler,
} from "../services/api.js";
import { login as loginApi, signup as signupApi } from "../services/api/authService.js";
import { decodeJwtExpiryMs, isTokenExpired } from "../utils/jwt.js";

const STORAGE_KEY = "krikbuzz_auth_session";

/**
 * Token storage strategy:
 * We persist { token, user } in `sessionStorage` rather than `localStorage` so
 * tokens clear automatically when the browser tab/session closes and do not
 * remain indefinitely across restarts. Note: because JWTs are stored in Web
 * Storage (backend does not issue HttpOnly cookies), strict CSP and XSS hygiene
 * remain essential. Logout clears client session state only; the backend uses
 * stateless JWTs without a server revocation endpoint.
 */
function readStoredSession() {
  if (typeof window === "undefined" || !window.sessionStorage) {
    return null;
  }
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw);
    if (
      !parsed ||
      typeof parsed.token !== "string" ||
      !parsed.user ||
      typeof parsed.user !== "object" ||
      isTokenExpired(parsed.token)
    ) {
      window.sessionStorage.removeItem(STORAGE_KEY);
      return null;
    }
    return { token: parsed.token, user: parsed.user };
  } catch {
    return null;
  }
}

function writeStoredSession(session) {
  if (typeof window === "undefined" || !window.sessionStorage) {
    return;
  }
  try {
    if (!session) {
      window.sessionStorage.removeItem(STORAGE_KEY);
    } else {
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session));
    }
  } catch {
    // Ignore storage quota errors gracefully.
  }
}

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [session, setSession] = useState(() => readStoredSession());
  const [isLoading, setIsLoading] = useState(false);

  const clearSession = useCallback(() => {
    setSession(null);
    writeStoredSession(null);
  }, []);

  const setAuthSession = useCallback((tokenResponse) => {
    if (
      !tokenResponse ||
      typeof tokenResponse.token !== "string" ||
      !tokenResponse.user ||
      isTokenExpired(tokenResponse.token)
    ) {
      clearSession();
      return null;
    }
    const next = {
      token: tokenResponse.token,
      user: tokenResponse.user,
    };
    setSession(next);
    writeStoredSession(next);
    return next;
  }, [clearSession]);

  const login = useCallback(
    async ({ email, password }) => {
      setIsLoading(true);
      try {
        const data = await loginApi({ email, password });
        return setAuthSession(data);
      } finally {
        setIsLoading(false);
      }
    },
    [setAuthSession]
  );

  const signup = useCallback(
    async ({ email, password, name }) => {
      setIsLoading(true);
      try {
        const data = await signupApi({ email, password, name });
        if (data?.token && data?.user) {
          return setAuthSession(data);
        }
        return null;
      } finally {
        setIsLoading(false);
      }
    },
    [setAuthSession]
  );

  // Sync Axios token provider & 401 expiry cleanup.
  useEffect(() => {
    setAuthTokenProvider(() => {
      if (!session?.token || isTokenExpired(session.token)) {
        return null;
      }
      return session.token;
    });
    setUnauthorizedHandler((err) => {
      // Clear session on 401 from authenticated API requests.
      if (session?.token) {
        clearSession();
      }
      return err;
    });
    return () => {
      setAuthTokenProvider(() => null);
      setUnauthorizedHandler(null);
    };
  }, [session, clearSession]);

  // Proactively clear stale session when JWT expires while tab stays open.
  useEffect(() => {
    if (!session?.token) {
      return undefined;
    }
    const expMs = decodeJwtExpiryMs(session.token);
    if (expMs === null) {
      clearSession();
      return undefined;
    }
    const remainingMs = Math.max(0, expMs - Date.now() - 5000);
    const clampedMs = Math.min(remainingMs, 2147483647);
    const timer = setTimeout(() => {
      clearSession();
    }, clampedMs);
    return () => clearTimeout(timer);
  }, [session, clearSession]);

  const isAuthenticated = Boolean(
    session?.token && session?.user && !isTokenExpired(session.token)
  );
  const user = isAuthenticated ? session.user : null;
  const role = user?.role || null;

  const value = useMemo(
    () => ({
      user,
      token: isAuthenticated ? session.token : null,
      role,
      isAuthenticated,
      isInitialized: true,
      isLoading,
      isFan: isAuthenticated && role === "fan",
      isAdmin: isAuthenticated && role === "admin",
      login,
      signup,
      setAuthSession,
      logout: clearSession,
    }),
    [
      user,
      isAuthenticated,
      isLoading,
      session,
      role,
      login,
      signup,
      setAuthSession,
      clearSession,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider.");
  }
  return ctx;
}
