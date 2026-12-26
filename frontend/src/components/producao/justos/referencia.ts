import type { FiltrosJustos } from '../../../api/justos';

export const CAMINHO_CORRETORAS_JUSTOS = '/producao/justos/corretoras';
export const PREMIO_EMITIDO = 'prêmio emitido, sem descontar cancelamentos';

export function competenciasJustos(hoje = new Date()): string[] {
  const atual = new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit',
  }).format(hoje);
  const meses: string[] = [];
  for (let ano = 2026; ano <= Number(atual.slice(0, 4)); ano += 1) {
    for (let mes = 1; mes <= 12; mes += 1) {
      const referencia = `${ano}-${String(mes).padStart(2, '0')}`;
      if (referencia <= atual) meses.push(`${referencia}-01`);
    }
  }
  return meses.reverse();
}

export function filtrosJustos(search: string, competencias: string[]): Required<FiltrosJustos> {
  const params = new URLSearchParams(search);
  const competencia = params.get('competencia');
  return {
    competencia: competencia && competencias.includes(competencia) ? competencia : (competencias[0] ?? '2026-01-01'),
    periodo: params.get('periodo') === 'ano' ? 'ano' : 'mes',
  };
}

export const linkFicha = (corretorId: string, filtros: FiltrosJustos): string =>
  `${CAMINHO_CORRETORAS_JUSTOS}/${encodeURIComponent(corretorId)}?${new URLSearchParams(filtros)}`;

export const normalizar = (texto: string): string => texto.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
