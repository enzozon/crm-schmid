import type { components } from '../../../api/schema';
import { formatarData } from '../../../utils/documentos';
import { mesAno, mesMenos, type Consulta } from './contas';

export type Posicao = components['schemas']['PosicaoJustos'];
export type Titular = components['schemas']['TitularJustos'];
export type Publicacao = components['schemas']['PublicacaoJustos'];
export type Manual = components['schemas']['LancamentoManualJustos'];
export type Coleta = components['schemas']['ColetaJustos'];
export type Cancelamentos = components['schemas']['CancelamentosJustos'];

export const SEM_VOLTA = 'Mês em fechamento que ficar zerado não volta depois de fechar.';
export const TIPO = { venda: 'Venda', acumulado: 'Acumulado' } satisfies Record<Manual['tipo'], string>;

const MOTIVO = {
  lancamento_manual: 'tem lançamento manual',
  outro_titular: 'publicado para outro titular; despublique antes',
} satisfies Record<Publicacao['competencias_puladas'][number]['motivo'], string>;

/** "jan/2026, mar/2026 a jun/2026": três ou mais meses seguidos viram um intervalo. */
export function listaMeses(meses: string[]): string {
  const grupos: string[][] = [];
  for (const m of [...meses].sort()) {
    const grupo = grupos[grupos.length - 1];
    if (grupo && grupo[grupo.length - 1] === mesMenos(m, 1)) grupo.push(m);
    else grupos.push([m]);
  }
  return grupos
    .map((g) => (g.length > 2 ? `${mesAno(g[0]!)} a ${mesAno(g[g.length - 1]!)}` : g.map(mesAno).join(', ')))
    .join(', ');
}
export const listaPulados = (meses: Publicacao['competencias_puladas']): string =>
  meses.map((c) => `${mesAno(c.competencia)} (${MOTIVO[c.motivo]})`).join(', ');

export const nomeTitular = (t: Titular): string =>
  `${t.nome}${t.codigo_comercial ? ` · ${t.codigo_comercial}` : ''}${t.ativo ? '' : ' (inativo)'}`;

/** Situação da posição lida em relação às Metas. */
export function situacao(consulta: Consulta): { texto: string; classe: string } {
  const p = consulta.vigente;
  if (!p || (p.competencias_publicadas.length > 0 && p.competencias_pendentes.length === 0)) {
    return { texto: 'Publicada nas Metas', classe: 'badge badge-success' };
  }
  return p.competencias_publicadas.length > 0
    ? { texto: 'Publicada em parte', classe: 'badge badge-warn' }
    : { texto: 'Em conferência', classe: 'badge badge-warn' };
}

export const diaMes = (iso: string): string => formatarData(iso).slice(0, 5);
