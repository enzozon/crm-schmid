import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { ApiError } from '../../api/client';
import {
  formatPortalRateLimitError,
  getPortalReferencias,
  isTermoPendenteError,
  type PortalReferencias,
  type PortalSeguradoraReferencias,
} from '../../api/portal';
import { useAuth } from '../../auth/AuthContext';
import { useRouter } from '../../router';

interface PortalContextValue {
  referencias: PortalReferencias | null;
  referenciasLoading: boolean;
  referenciasError: string | null;
  seguradora: string;
  setSeguradora: (codigo: string) => void;
  seguradoraAtual: PortalSeguradoraReferencias | null;
  corretorNome: string | null;
  setCorretorNome: (nome: string) => void;
  reloadReferencias: (bypassCache?: boolean) => void;
  handlePortalError: (error: unknown) => 'handled' | 'unhandled';
}

const PortalContext = createContext<PortalContextValue | null>(null);

export function PortalProvider({ children }: { children: ReactNode }) {
  const { clearSession, markTermoPendente } = useAuth();
  const { navigate } = useRouter();

  const [referencias, setReferencias] = useState<PortalReferencias | null>(null);
  const [settledCount, setSettledCount] = useState(-1);
  const [referenciasError, setReferenciasError] = useState<string | null>(null);
  const [selectedSeguradora, setSelectedSeguradora] = useState('');
  const [corretorNome, setCorretorNome] = useState<string | null>(null);
  const [reloadState, setReloadState] = useState({ count: 0, bypass: false });

  const referenciasLoading = settledCount !== reloadState.count;

  const handlePortalError = useCallback(
    (error: unknown): 'handled' | 'unhandled' => {
      if (error instanceof ApiError && error.status === 401) {
        clearSession();
        navigate('/entrar', { replace: true });
        return 'handled';
      }
      if (isTermoPendenteError(error)) {
        markTermoPendente();
        return 'handled';
      }
      return 'unhandled';
    },
    [clearSession, markTermoPendente, navigate],
  );

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    getPortalReferencias({
      signal: controller.signal,
      bypassCache: reloadState.bypass,
    })
      .then((data) => {
        if (!active) return;
        setReferencias(data);
        setReferenciasError(null);
        setSelectedSeguradora((prev) => {
          if (prev && data.seguradoras.some((s) => s.codigo === prev)) {
            return prev;
          }
          return data.seguradoras[0]?.codigo ?? '';
        });
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (handlePortalError(error) === 'handled') {
          return;
        }
        if (error instanceof ApiError && error.status === 429) {
          setReferenciasError(formatPortalRateLimitError(error));
          return;
        }
        setReferenciasError('Não foi possível carregar as referências do portal.');
      })
      .finally(() => {
        if (!active) return;
        setSettledCount(reloadState.count);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [reloadState, handlePortalError]);

  const reloadReferencias = useCallback((bypassCache = true) => {
    setReloadState((prev) => ({ count: prev.count + 1, bypass: bypassCache }));
  }, []);

  const seguradoraAtual = useMemo<PortalSeguradoraReferencias | null>(() => {
    if (!referencias || referencias.seguradoras.length === 0) {
      return null;
    }
    return (
      referencias.seguradoras.find((item) => item.codigo === selectedSeguradora) ??
      referencias.seguradoras[0] ??
      null
    );
  }, [referencias, selectedSeguradora]);

  const seguradora = seguradoraAtual?.codigo ?? selectedSeguradora;

  const value = useMemo<PortalContextValue>(
    () => ({
      referencias,
      referenciasLoading,
      referenciasError,
      seguradora,
      setSeguradora: setSelectedSeguradora,
      seguradoraAtual,
      corretorNome,
      setCorretorNome,
      reloadReferencias,
      handlePortalError,
    }),
    [
      referencias,
      referenciasLoading,
      referenciasError,
      seguradora,
      seguradoraAtual,
      corretorNome,
      reloadReferencias,
      handlePortalError,
    ],
  );

  return <PortalContext.Provider value={value}>{children}</PortalContext.Provider>;
}

export function usePortal(): PortalContextValue {
  const ctx = useContext(PortalContext);
  if (!ctx) {
    throw new Error('usePortal deve ser usado dentro de PortalProvider');
  }
  return ctx;
}
