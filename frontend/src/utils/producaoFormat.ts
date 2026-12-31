import type {
  FonteProducao,
  PeriodoProducao,
  ProdutoProducao,
  ProdutoRamoInterno,
  SituacaoImportacao,
  StatusComparativo,
} from '../api/producao';
import type { Papel } from '../api/types';

const BRL_INT = new Intl.NumberFormat('pt-BR', {
  style: 'currency',
  currency: 'BRL',
  maximumFractionDigits: 0,
});

const BRL_DEC = new Intl.NumberFormat('pt-BR', {
  style: 'currency',
  currency: 'BRL',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const INT_FMT = new Intl.NumberFormat('pt-BR', {
  maximumFractionDigits: 0,
});

const MESES_CURTO = [
  'jan',
  'fev',
  'mar',
  'abr',
  'mai',
  'jun',
  'jul',
  'ago',
  'set',
  'out',
  'nov',
  'dez',
] as const;

export const PRODUTOS_LISTA: readonly {
  codigo: ProdutoProducao;
  label: string;
  cssVar: string;
  fallbackColor: string;
}[] = [
  { codigo: 'auto', label: 'Auto', cssVar: '--s-auto', fallbackColor: '#338ced' },
  { codigo: 'residencial', label: 'Residencial', cssVar: '--s-res', fallbackColor: '#e76624' },
  { codigo: 'demais_re', label: 'Demais RE', cssVar: '--s-dre', fallbackColor: '#00a888' },
] as const;

export const PRODUTO_LABEL: Record<ProdutoProducao, string> = {
  auto: 'Auto',
  residencial: 'Residencial',
  demais_re: 'Demais RE',
};

export const PRODUTO_RAMO_INTERNO_LABEL: Record<ProdutoRamoInterno, string> = {
  auto: 'Auto',
  residencial: 'Residencial',
  demais_re: 'Demais RE',
  re_sem_classificacao: 'RE sem classificação',
};

export const PRODUTOS_RAMO_INTERNO_OPCOES: readonly {
  valor: ProdutoRamoInterno;
  label: string;
}[] = [
  { valor: 'auto', label: 'Auto' },
  { valor: 'residencial', label: 'Residencial' },
  { valor: 'demais_re', label: 'Demais RE' },
  { valor: 're_sem_classificacao', label: 'RE sem classificação' },
] as const;

export const PERIODO_LABEL: Record<PeriodoProducao, string> = {
  mes: 'Mês',
  ano: 'Acumulado do ano',
};

export const FONTE_LABEL: Record<FonteProducao, string> = {
  mapa_pdf: 'Mapa de Produção (PDF)',
  bi_xlsx: 'Planilha BI (.xlsx)',
  premio_aceito_xls: 'Prêmio Aceito (.xls)',
  api_bradesco: 'API Bradesco',
};

export const FONTE_CURTA: Record<FonteProducao, string> = {
  mapa_pdf: 'Mapa PDF',
  bi_xlsx: 'BI',
  premio_aceito_xls: 'Prêmio aceito',
  api_bradesco: 'API',
};

export const SITUACAO_IMPORTACAO_LABEL: Record<SituacaoImportacao, string> = {
  previa: 'Prévia',
  ativo: 'Ativo',
  substituido: 'Substituído',
  descartado: 'Descartado',
};

export const SITUACAO_IMPORTACAO_BADGE: Record<SituacaoImportacao, string> = {
  previa: 'badge badge-warn',
  ativo: 'badge badge-success',
  substituido: 'badge badge-neutral',
  descartado: 'badge badge-neutral',
};

export const STATUS_COMPARATIVO_LABEL: Record<StatusComparativo, string> = {
  cresceu: 'Cresceu',
  caiu: 'Caiu',
  nova: 'Nova',
  parou: 'Parou',
  indisponivel: 'Base indisponível',
};

export function podeImportarProducao(papel: Papel | undefined): boolean {
  return papel === 'gestor' || papel === 'administrativo';
}

/** O total da Youse é da assessoria inteira, sem divisão por carteira. */
export function podeVerYouse(papel: Papel | undefined): boolean {
  return papel === 'gestor';
}

/** Spec 061: a produção por corretora da Suhai é só do gestor. */
export function podeVerSuhai(papel: Papel | undefined): boolean {
  return papel === 'gestor';
}

/** Spec 064: a produção da MAPFRE é só do gestor. */
export function podeVerMapfre(papel: Papel | undefined): boolean {
  return papel === 'gestor';
}

/** Spec 060: a produção da Ezze é só do gestor. */
export function podeVerEzze(papel: Papel | undefined): boolean {
  return papel === 'gestor';
}

export function podeGerenciarRamosInternos(papel: Papel | undefined): boolean {
  return papel === 'gestor';
}

export function formatarMoeda(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) {
    return '—';
  }
  return BRL_INT.format(valor);
}

export function formatarMoeda2(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) {
    return '—';
  }
  return BRL_DEC.format(valor);
}

export function formatarCurto(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) {
    return '—';
  }
  const abs = Math.abs(valor);
  const sinal = valor < 0 ? '−' : '';
  if (abs >= 1_000_000) {
    return `${sinal}R$ ${(abs / 1_000_000).toLocaleString('pt-BR', {
      maximumFractionDigits: 2,
    })} mi`;
  }
  if (abs >= 1_000) {
    return `${sinal}R$ ${Math.round(abs / 1_000).toLocaleString('pt-BR')} mil`;
  }
  return `${sinal}R$ ${Math.round(abs).toLocaleString('pt-BR')}`;
}

export function formatarEixoCurto(valor: number): string {
  return formatarCurto(valor).replace('R$ ', '');
}

export function formatarInteiro(valor: number | null | undefined): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) {
    return '—';
  }
  return INT_FMT.format(Math.round(valor));
}

/**
 * Formata percentuais que já vêm em pontos percentuais (ex.: 115.4 -> "115,4%"),
 * preservando exatamente o número publicado pela fonte sem recalcular.
 */
export function formatarPctPontos(
  valor: number | null | undefined,
  casas = 1,
  comSinal = false,
): string {
  if (valor === null || valor === undefined || Number.isNaN(valor)) {
    return '—';
  }
  const prefixo = comSinal && valor > 0 ? '+' : '';
  return `${prefixo}${valor.toLocaleString('pt-BR', {
    minimumFractionDigits: casas,
    maximumFractionDigits: casas,
  })}%`;
}

/**
 * Aceita "2026-10-01" ou "2026-10" e retorna "out/26".
 */
export function formatarCompetencia(iso: string | null | undefined): string {
  if (!iso) return '—';
  const match = /^(\d{4})-(\d{2})/.exec(iso);
  if (!match) return iso;
  const ano = match[1]!;
  const mesIdx = Number.parseInt(match[2]!, 10) - 1;
  const mes = MESES_CURTO[mesIdx];
  if (!mes) return iso;
  return `${mes}/${ano.slice(2)}`;
}

export function formatarBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1).replace('.', ',')} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2).replace('.', ',')} MB`;
}

export function lerCssVar(nome: string, fallback: string): string {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return fallback;
  }
  const val = window.getComputedStyle(document.documentElement).getPropertyValue(nome).trim();
  return val || fallback;
}
