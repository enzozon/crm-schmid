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
import type { UsuarioSessao } from '../api/types';
import { useRouter } from '../router';

export type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated';

interface AuthContextValue {
  status: AuthStatus;
  user: UsuarioSessao | null;
  refreshSession: () => Promise<UsuarioSessao | null>;
  signOut: () => Promise<void>;
  clearSession: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const { location, navigate } = useRouter();
  const isInviteRoute = location.pathname === '/convite';
  const sessionResolvedRef = useRef(false);

  const [status, setStatus] = useState<AuthStatus>(() =>
    isInviteRoute ? 'unauthenticated' : 'loading',
  );
  const [user, setUser] = useState<UsuarioSessao | null>(null);

  useEffect(() => {
    if (isInviteRoute || sessionResolvedRef.current) {
      return;
    }

    let active = true;
    const controller = new AbortController();

    getMe(controller.signal)
      .then((me) => {
        if (!active) return;
        sessionResolvedRef.current = true;
        setUser(me);
        setStatus('authenticated');
      })
      .catch(() => {
        if (!active) return;
        sessionResolvedRef.current = true;
        setUser(null);
        setStatus('unauthenticated');
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [isInviteRoute]);

  const refreshSession = useCallback(async (): Promise<UsuarioSessao | null> => {
    try {
      const me = await getMe();
      sessionResolvedRef.current = true;
      setUser(me);
      setStatus('authenticated');
      return me;
    } catch {
      sessionResolvedRef.current = true;
      setUser(null);
      setStatus('unauthenticated');
      return null;
    }
  }, []);

  const clearSession = useCallback(() => {
    sessionResolvedRef.current = true;
    setUser(null);
    setStatus('unauthenticated');
  }, []);

  const signOut = useCallback(async () => {
    try {
      await apiLogout();
    } catch (err) {
      // 401 = sessão já expirada no servidor; qualquer outra falha mantém a sessão e avisa quem chamou.
      if (!(err instanceof ApiError && err.status === 401)) throw err;
    }
    sessionResolvedRef.current = true;
    setUser(null);
    setStatus('unauthenticated');
    navigate('/entrar', { replace: true });
  }, [navigate]);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      refreshSession,
      signOut,
      clearSession,
    }),
    [status, user, refreshSession, signOut, clearSession],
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
