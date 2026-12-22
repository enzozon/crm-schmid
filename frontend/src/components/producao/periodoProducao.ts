import { useCallback, useEffect } from 'react';
import type { PeriodoProducao } from '../../api/producao';
import { useRouter, type RouterLocation } from '../../router';

export function lerPeriodoProducao(search: string): PeriodoProducao {
  const valor = new URLSearchParams(search).get('periodo');
  return valor === 'mes' || valor === 'ano' ? valor : 'ano';
}

function temPeriodoExplicito(search: string): boolean {
  const valor = new URLSearchParams(search).get('periodo');
  return valor === 'mes' || valor === 'ano';
}

function caminhoComPeriodo(
  location: Pick<RouterLocation, 'pathname' | 'search' | 'hash'>,
  periodo: PeriodoProducao,
): string {
  const params = new URLSearchParams(location.search);
  params.set('periodo', periodo);
  const qs = params.toString();
  return `${location.pathname}${qs ? `?${qs}` : ''}${location.hash}`;
}

export function usePeriodoProducaoUrl(): [
  PeriodoProducao,
  (proximo: PeriodoProducao) => void,
] {
  const { location, navigate } = useRouter();
  const periodo = lerPeriodoProducao(location.search);

  useEffect(() => {
    if (!temPeriodoExplicito(location.search)) {
      navigate(caminhoComPeriodo(location, periodo), {
        replace: true,
        state: location.state,
      });
    }
  }, [location, navigate, periodo]);

  const setPeriodo = useCallback(
    (proximo: PeriodoProducao) => {
      if (proximo === periodo && temPeriodoExplicito(location.search)) {
        return;
      }
      navigate(caminhoComPeriodo(location, proximo), { state: location.state });
    },
    [location, navigate, periodo],
  );

  return [periodo, setPeriodo];
}
