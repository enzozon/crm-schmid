import type { Cartao, MotivoInfo, Motivos, NomeRobo, ResultadoRodada, Rodada } from './api';

export const NOME: Record<NomeRobo, string> = {
  excelsior: 'Excelsior',
  canario: 'Canário da Excelsior',
  bradesco: 'Bradesco',
  backup: 'Backup',
  mapfre: 'MAPFRE',
  suhai: 'Suhai',
  bradesco_cadastro: 'Bradesco (cadastro)',
};

export const ESTADO: Record<Cartao['estado'], { label: string; cls: string }> = {
  no_ar: { label: 'No ar', cls: 'badge badge-success' },
  com_erro: { label: 'Com erro', cls: 'badge badge-error' },
  parado: { label: 'Parado', cls: 'badge badge-warn' },
  sem_dados: { label: 'Sem dados', cls: 'badge badge-neutral' },
};

export const RESULTADO_RODADA: Record<ResultadoRodada, { label: string; badgeCls: string }> = {
  ok: { label: 'Sucesso', badgeCls: 'badge badge-success' },
  parcial: { label: 'Parcial', badgeCls: 'badge badge-warn' },
  erro: { label: 'Falha', badgeCls: 'badge badge-error' },
};

export const HORA = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' });

export function nomeDoRobo(robo: string): string {
  return NOME[robo as NomeRobo] ?? robo;
}

export function abortado(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

export function haQuanto(iso: string, agora = Date.now()): string {
  const min = Math.max(0, Math.round((agora - new Date(iso).getTime()) / 60000));
  if (min < 1) return 'há menos de 1 min';
  if (min < 60) return `há ${min} min`;
  if (min < 1440) return `há ${Math.floor(min / 60)} h`;
  return `há ${Math.floor(min / 1440)} d`;
}

export function formatarDuracao(segundos: number): string {
  if (!Number.isFinite(segundos) || segundos < 0) return '—';
  const total = Math.round(segundos);
  if (total < 60) return `${total} s`;
  const min = Math.floor(total / 60);
  const seg = total % 60;
  if (min < 60) return seg > 0 ? `${min} min ${seg} s` : `${min} min`;
  const horas = Math.floor(min / 60);
  const minRest = min % 60;
  return minRest > 0 ? `${horas} h ${minRest} min` : `${horas} h`;
}

export function animar(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    typeof window.requestAnimationFrame === 'function' &&
    !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
}

export interface SaudeFrota {
  pontuacao: number | null;
  noAr: number;
  comErro: number;
  parado: number;
  semDados: number;
  total: number;
  todosPerfeitos: boolean;
}

/**
 * Pontuação da frota: média da taxa_7d dos robôs no ar, zerada para parado/com erro.
 * Confete quando todos estão no ar, 100% e com ao menos 7 dias sem falha.
 */
export function calcularSaudeFrota(cartoes: Cartao[]): SaudeFrota {
  let noAr = 0;
  let comErro = 0;
  let parado = 0;
  let semDados = 0;
  const notas: number[] = [];

  for (const c of cartoes) {
    if (c.estado === 'no_ar') {
      noAr += 1;
      if (c.taxa_7d !== null && Number.isFinite(c.taxa_7d)) {
        notas.push(Math.min(100, Math.max(0, c.taxa_7d)));
      }
    } else if (c.estado === 'com_erro') {
      comErro += 1;
      notas.push(0);
    } else if (c.estado === 'parado') {
      parado += 1;
      notas.push(0);
    } else {
      semDados += 1;
    }
  }

  const pontuacao =
    notas.length > 0
      ? Math.round(notas.reduce((acc, n) => acc + n, 0) / notas.length)
      : noAr > 0 && comErro === 0 && parado === 0
        ? 100
        : null;

  const todosPerfeitos =
    cartoes.length > 0 &&
    pontuacao === 100 &&
    comErro === 0 &&
    parado === 0 &&
    semDados === 0 &&
    notas.every((n) => n >= 100) &&
    // robô sem histórico (null) não conta, mas alguém precisa ter histórico
    cartoes.some((c) => c.dias_sem_falha !== null) &&
    cartoes.every((c) => c.dias_sem_falha === null || c.dias_sem_falha >= 7);

  return {
    pontuacao,
    noAr,
    comErro,
    parado,
    semDados,
    total: cartoes.length,
    todosPerfeitos,
  };
}

export function resolverMotivo(rodada: Rodada, motivos: Motivos): MotivoInfo | null {
  if (rodada.motivo) {
    const info = rodada.motivo_info ?? motivos[rodada.motivo];
    if (info) return info;
    return {
      titulo: rodada.motivo,
      explicacao: 'sem explicação cadastrada',
      acao: 'Consulte o resumo e os prints da rodada.',
    };
  }
  if (rodada.resultado !== 'ok') {
    return {
      titulo: rodada.resultado === 'parcial' ? 'Execução parcial' : 'Falha sem código de motivo',
      explicacao: rodada.resumo || 'sem explicação cadastrada',
      acao: 'Verifique os prints e os erros recentes do robô.',
    };
  }
  return null;
}

export function textoDiasSemFalha(dias: number): string {
  return dias === 1 ? '1 dia sem falha' : `${dias} dias sem falha`;
}
