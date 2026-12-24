import { useEffect, useState } from 'react';
import { apiFetch } from '../api/client';
import type { components } from '../api/schema';
import { useAuth } from '../auth/AuthContext';

/** Titulares da Justos sem publicar no fim do mês; o servidor responde zero a quem não publica.
 * Silencia carregamento e erros. */
export function useLembreteJustos(): number {
  const { user } = useAuth();
  const userId = user?.id ?? null;
  const [estado, setEstado] = useState<{ userId: string; quantidade: number } | null>(null);

  useEffect(() => {
    if (!userId) return;
    const controller = new AbortController();
    apiFetch('/justos/renda/lembrete', { signal: controller.signal })
      .then(async (r) => {
        const lido = await r.json() as components['schemas']['LembreteJustos'];
        if (!controller.signal.aborted) setEstado({ userId, quantidade: lido.pendentes });
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [userId]);

  return estado && estado.userId === userId ? estado.quantidade : 0;
}
