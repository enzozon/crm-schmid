import { useEffect, useState } from 'react';

export interface Consulta<T> {
  dados?: T;
  falha: boolean;
  repetir: () => void;
}

/** Leitura com cancelamento e nova tentativa. `ler` precisa ser estável; `alvo` nulo não consulta. */
export function useConsulta<T>(
  ler: (alvo: string, signal: AbortSignal) => Promise<T>, alvo: string | null | undefined,
): Consulta<T> {
  const [resposta, setResposta] = useState<{ alvo: string; dados?: T }>();
  const [tentativa, setTentativa] = useState(0);

  useEffect(() => {
    if (!alvo) return;
    const controle = new AbortController();
    ler(alvo, controle.signal)
      .then((dados) => { if (!controle.signal.aborted) setResposta({ alvo, dados }); })
      .catch(() => { if (!controle.signal.aborted) setResposta({ alvo }); });
    return () => controle.abort();
  }, [ler, alvo, tentativa]);

  const atual = resposta?.alvo === alvo ? resposta : undefined;
  return {
    dados: atual?.dados,
    falha: atual !== undefined && atual.dados === undefined,
    repetir: () => {
      setResposta(undefined);
      setTentativa((n) => n + 1);
    },
  };
}
