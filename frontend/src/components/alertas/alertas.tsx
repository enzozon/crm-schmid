import { useEffect, useState } from 'react';
import { IconDashboard, IconTag } from '../Icons';
import { SubnavLinks } from '../SubnavLinks';
import { Link, useRouter } from '../../router';
import { formatarMoeda, formatarPctPontos } from '../../utils/producaoFormat';
import {
  lerResumoAlertas,
  type AcaoAlerta,
  type Alerta,
  type Limiar,
  type MotivoDescarte,
  type ResumoAlertas,
  type SituacaoAlerta,
  type TipoAlerta,
} from '../../pages/alertas/api';

export const TIPOS_ORDEM: readonly TipoAlerta[] = [
  'parada',
  'queda_mes_ano_anterior',
  'queda_acumulado_ano',
  'renovacao_baixa_auto',
  'renovacao_baixa_re',
  'renovacao_valor_alto',
  'sinistralidade_alta',
];

export const TIPO_LABEL: Record<TipoAlerta, string> = {
  parada: 'Corretora parada',
  queda_mes_ano_anterior: 'Queda contra o mesmo mês do ano anterior',
  queda_acumulado_ano: 'Queda do acumulado do ano',
  renovacao_baixa_auto: 'Renovação baixa — Auto',
  renovacao_baixa_re: 'Renovação baixa — RE',
  renovacao_valor_alto: 'Renovação de valor alto',
  sinistralidade_alta: 'Sinistralidade alta',
};

/** Tipos cuja fonte (relatório do Bradesco) ainda não existe: ficam desligados. */
export const TIPOS_SEM_FONTE: ReadonlySet<TipoAlerta> = new Set<TipoAlerta>([
  'renovacao_baixa_auto',
  'renovacao_baixa_re',
  'renovacao_valor_alto',
  'sinistralidade_alta',
]);

export const SITUACOES_ORDEM: readonly SituacaoAlerta[] = [
  'aberto',
  'visto',
  'tratado',
  'descartado',
  'resolvido',
];

export const SITUACAO_LABEL: Record<SituacaoAlerta, string> = {
  aberto: 'Aberto',
  visto: 'Visto',
  tratado: 'Tratado',
  descartado: 'Descartado',
  resolvido: 'Resolvido',
};

const SITUACAO_BADGE: Record<SituacaoAlerta, string> = {
  aberto: 'badge badge-warn',
  visto: 'badge',
  tratado: 'badge badge-success',
  descartado: 'badge badge-neutral',
  resolvido: 'badge badge-neutral',
};

export const ACOES_ORDEM: readonly AcaoAlerta[] = ['ligou', 'visitou', 'enviou_proposta', 'outro'];

export const ACAO_LABEL: Record<AcaoAlerta, string> = {
  ligou: 'Ligou',
  visitou: 'Visitou',
  enviou_proposta: 'Enviou proposta',
  outro: 'Outro',
};

export const MOTIVOS_ORDEM: readonly MotivoDescarte[] = [
  'sazonal',
  'ja_em_tratativa',
  'corretora_encerrada',
  'dado_errado',
  'outro',
];

export const MOTIVO_LABEL: Record<MotivoDescarte, string> = {
  sazonal: 'Sazonal',
  ja_em_tratativa: 'Já em tratativa',
  corretora_encerrada: 'Corretora encerrada',
  dado_errado: 'Dado errado',
  outro: 'Outro',
};

export function SituacaoBadge({ situacao }: { situacao: SituacaoAlerta }) {
  return (
    <span className={SITUACAO_BADGE[situacao]}>
      <span className="badge-dot" aria-hidden="true" />
      <span>{SITUACAO_LABEL[situacao]}</span>
    </span>
  );
}

/** Tipos cujo valor é um índice (fração), não dinheiro. */
function ehIndice(tipo: TipoAlerta): boolean {
  return tipo === 'renovacao_baixa_auto' || tipo === 'renovacao_baixa_re' || tipo === 'sinistralidade_alta';
}

export function formatarValorAlerta(tipo: TipoAlerta, valor: number | null): string {
  if (valor === null) return '—';
  return ehIndice(tipo) ? formatarPctPontos(valor * 100, 1) : formatarMoeda(valor);
}

function pct(fracao: number): string {
  return `${new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 }).format(fracao * 100)}%`;
}

/** Limiar em texto, para a linha do alerta (o valor que valia na geração) e para o card. */
export function descreverLimiar(
  tipo: TipoAlerta,
  cfg: Pick<Limiar, 'limiar' | 'base_minima' | 'janela_meses' | 'marcos_dias'>,
): string {
  switch (tipo) {
    case 'parada':
      return cfg.janela_meses ? `${cfg.janela_meses} meses sem produção` : '—';
    case 'queda_mes_ano_anterior':
    case 'queda_acumulado_ano':
      return cfg.limiar === null
        ? '—'
        : `queda ≥ ${pct(cfg.limiar)}${cfg.base_minima !== null ? ` · base ${formatarMoeda(cfg.base_minima)}` : ''}`;
    case 'renovacao_baixa_auto':
    case 'renovacao_baixa_re':
      return cfg.limiar === null ? '—' : `IR < ${pct(cfg.limiar)}`;
    case 'renovacao_valor_alto':
      return cfg.limiar === null ? '—' : `prêmio ≥ ${formatarMoeda(cfg.limiar)}`;
    case 'sinistralidade_alta':
      return cfg.limiar === null
        ? '—'
        : `S/P ≥ ${pct(cfg.limiar)}${cfg.base_minima !== null ? ` · prêmio mín. ${formatarMoeda(cfg.base_minima)}` : ''}`;
  }
}

export function descreverVariacao(variacao: number | null): string | null {
  if (variacao === null) return null;
  const n = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1, signDisplay: 'exceptZero' });
  return `${n.format(variacao * 100)}%`;
}

export function diasAte(vencimento: string | null, hoje = new Date()): number | null {
  if (!vencimento) return null;
  const alvo = new Date(`${vencimento}T00:00:00`);
  if (Number.isNaN(alvo.getTime())) return null;
  const base = new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate());
  return Math.round((alvo.getTime() - base.getTime()) / 86_400_000);
}

export function descreverAlerta(alerta: Alerta): string {
  return `${TIPO_LABEL[alerta.tipo]} — ${alerta.corretor.nome}`;
}

export const ALERTAS_ATUALIZADOS = 'alertas:atualizados';

/** Contador do menu e resumo: abertos da carteira do usuário, urgência alta e quebra por tipo. Falha em silêncio. */
export function useResumoAlertas(
  ativo: boolean,
): { abertos: number; urgentes: number; porTipo: Partial<Record<TipoAlerta, number>> } | null {
  const [resumo, setResumo] = useState<ResumoAlertas | null>(null);
  const [tick, setTick] = useState(0);
  const { location } = useRouter();

  useEffect(() => {
    const aoAtualizar = () => setTick((t) => t + 1);
    window.addEventListener(ALERTAS_ATUALIZADOS, aoAtualizar);
    return () => window.removeEventListener(ALERTAS_ATUALIZADOS, aoAtualizar);
  }, []);

  useEffect(() => {
    if (!ativo) return;
    const controller = new AbortController();
    lerResumoAlertas(controller.signal)
      .then((r) => {
        if (r && typeof r.por_tipo === 'object' && r.por_tipo !== null) setResumo(r);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [ativo, tick, location.pathname]);

  if (!resumo) return null;
  const abertos = Object.values(resumo.por_tipo).reduce((soma, n) => soma + n, 0);
  return { abertos, urgentes: resumo.urgencia_alta ?? 0, porTipo: resumo.por_tipo };
}

export function AlertasSubnav() {
  const { location } = useRouter();
  const path = location.pathname.replace(/\/+$/, '');
  return (
    <div className="producao-subnav">
      <SubnavLinks ariaLabel="Navegação de Alertas">
        <Link to="/alertas" className="producao-subnav-link" aria-current={path === '/alertas' ? 'page' : undefined}>
          {IconDashboard}
          <span>Alertas</span>
        </Link>
        <Link
          to="/alertas/limiares"
          className="producao-subnav-link"
          aria-current={path === '/alertas/limiares' ? 'page' : undefined}
        >
          {IconTag}
          <span>Limiares</span>
        </Link>
      </SubnavLinks>
    </div>
  );
}
