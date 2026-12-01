import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { ApiError, getMe, logout as apiLogout } from '../api/client';
import { clearQueryCache } from '../api/queryCache';
import type { UsuarioSessao } from '../api/types';
import { useRouter } from '../router';

export type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated';

interface AuthContextValue {
  status: AuthStatus;
  user: UsuarioSessao | null;
  refreshSession: () => Promise<UsuarioSessao | null>;
  signOut: () => Promise<void>;
  clearSession: () => void;
  markTermoPendente: () => void;
  markTermoAceito: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const { location, navigate } = useRouter();
  const isInviteRoute = location.pathname === '/convite';
  const sessionResolvedRef = useRef(false);
  const lastUserIdRef = useRef<string | null>(null);

  const [status, setStatus] = useState<AuthStatus>(() =>
    isInviteRoute ? 'unauthenticated' : 'loading',
  );
  const [user, setUser] = useState<UsuarioSessao | null>(null);

  const applyAuthenticatedUser = useCallback((me: UsuarioSessao) => {
    if (lastUserIdRef.current !== null && lastUserIdRef.current !== me.id) {
      clearQueryCache();
    }
    lastUserIdRef.current = me.id;
    sessionResolvedRef.current = true;
    setUser(me);
    setStatus('authenticated');
  }, []);

  const applyUnauthenticated = useCallback(() => {
    clearQueryCache();
    lastUserIdRef.current = null;
    sessionResolvedRef.current = true;
    setUser(null);
    setStatus('unauthenticated');
  }, []);

  useEffect(() => {
    if (isInviteRoute || sessionResolvedRef.current) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    getMe(controller.signal)
      .then((me) => {
        if (!active) return;
        applyAuthenticatedUser(me);
      })
      .catch(() => {
        if (!active) return;
        applyUnauthenticated();
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [isInviteRoute, applyAuthenticatedUser, applyUnauthenticated]);

  const refreshSession = useCallback(async (): Promise<UsuarioSessao | null> => {
    try {
      const me = await getMe();
      applyAuthenticatedUser(me);
      return me;
    } catch {
      applyUnauthenticated();
      return null;
    }
  }, [applyAuthenticatedUser, applyUnauthenticated]);

  const clearSession = useCallback(() => {
    applyUnauthenticated();
  }, [applyUnauthenticated]);

  const signOut = useCallback(async () => {
    try {
      await apiLogout();
    } catch (err) {
      // 401 = sessão já expirada no servidor; qualquer outra falha mantém a sessão e avisa quem chamou.
      if (!(err instanceof ApiError && err.status === 401)) throw err;
    }
    applyUnauthenticated();
    navigate('/entrar', { replace: true });
  }, [applyUnauthenticated, navigate]);

  const markTermoPendente = useCallback(() => {
    clearQueryCache();
    setUser((prev) => (prev ? { ...prev, termo_pendente: true } : prev));
  }, []);

  const markTermoAceito = useCallback(() => {
    clearQueryCache();
    setUser((prev) => (prev ? { ...prev, termo_pendente: false } : prev));
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      refreshSession,
      signOut,
      clearSession,
      markTermoPendente,
      markTermoAceito,
    }),
    [status, user, refreshSession, signOut, clearSession, markTermoPendente, markTermoAceito],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth deve ser usado dentro de AuthProvider');
  }
  return ctx;
}
