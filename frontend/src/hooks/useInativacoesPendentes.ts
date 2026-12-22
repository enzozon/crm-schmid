import { useEffect, useState } from 'react';
import { listInativacoes } from '../api/baseCorretores';
import { useAuth } from '../auth/AuthContext';

export const INATIVACOES_ATUALIZADAS = 'inativacoes:atualizadas';

/** Notifica contadores de inativações pendentes após uma decisão. */
export function notificarInativacoesAtualizadas(): void {
  window.dispatchEvent(new Event(INATIVACOES_ATUALIZADAS));
}

interface EstadoPendentes {
  userId: string;
  quantidade: number;
}

/** Quantidade de inativações pendentes para o gestor; silencia carregamento e erros. */
export function useInativacoesPendentes(): number {
  const { user } = useAuth();
  const isGestor = user?.papel === 'gestor';
  const userId = user?.id ?? null;
  const [estado, setEstado] = useState<EstadoPendentes | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!isGestor) return;
    const aoAtualizar = () => setTick((t) => t + 1);
    window.addEventListener(INATIVACOES_ATUALIZADAS, aoAtualizar);
    return () => window.removeEventListener(INATIVACOES_ATUALIZADAS, aoAtualizar);
  }, [isGestor]);

  useEffect(() => {
    if (!isGestor || !userId) return;
    const controller = new AbortController();
    listInativacoes('pendente', controller.signal)
      .then((lista) => {
        if (!controller.signal.aborted) {
          setEstado({ userId, quantidade: Array.isArray(lista) ? lista.length : 0 });
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setEstado({ userId, quantidade: 0 });
        }
      });
    return () => controller.abort();
  }, [isGestor, userId, tick]);

  if (!isGestor || !userId || estado?.userId !== userId) {
    return 0;
  }
  return estado.quantidade;
}
