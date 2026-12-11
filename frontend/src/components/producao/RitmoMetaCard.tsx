import type { RitmoMeta } from '../../api/producao';
import { formatarData } from '../../utils/documentos';
import { formatarMoeda, formatarPctPontos, PRODUTO_LABEL } from '../../utils/producaoFormat';

const SELO: Record<RitmoMeta['linhas'][number]['selo'], { texto: string; classe: string }> = {
  a_frente: { texto: 'À frente', classe: 'val-up' },
  atras: { texto: 'Atrás', classe: 'val-down' },
  meta_atingida: { texto: 'Meta atingida', classe: 'val-up' },
  sem_base: { texto: 'Sem base', classe: '' },
};

function dm(iso: string): string {
  return formatarData(iso).slice(0, 5);
}

export function RitmoMetaCard({ ritmo }: { ritmo: RitmoMeta | null | undefined }) {
  const total = ritmo?.linhas.find((l) => l.produto === 'total');
  if (!ritmo || !total) return null;
  const ramos = ritmo.linhas.filter((l) => l.produto !== 'total');
  const sinal = (n: number) => (n >= 0 ? '+' : '−');
  return (
    <section className="chart-card" aria-labelledby="ritmo-meta-titulo">
      <div className="chart-card-head">
        <div>
          <h2 className="chart-card-title" id="ritmo-meta-titulo">
            Ritmo da meta
          </h2>
          <p className="chart-card-sub">
            Dados até {dm(ritmo.referencia)} — {ritmo.dias_uteis_ate_ref} de {ritmo.dias_uteis_mes}{' '}
            dias úteis
          </p>
        </div>
      </div>
      <div className="kpi-value">
        {formatarMoeda(total.realizado)}{' '}
        <span className={SELO[total.selo].classe} style={{ fontSize: '14px' }}>
          {SELO[total.selo].texto}
        </span>
      </div>
      <div className="kpi-sub">
        Meta {formatarMoeda(total.objetivo)} · {formatarPctPontos(total.pct_atingido)} atingido ·{' '}
        {ritmo.dias_uteis_ate_ref === 0 ? (
          'ainda sem dias úteis no mês'
        ) : (
          <>
            esperado {formatarMoeda(total.esperado)} ({sinal(total.diferenca)}
            {formatarMoeda(Math.abs(total.diferenca))}, {sinal(total.diferenca_pct)}
            {formatarPctPontos(Math.abs(total.diferenca_pct))})
          </>
        )}
      </div>
      {total.falta_por_dia !== null && (
        <div className="kpi-sub">Falta {formatarMoeda(total.falta_por_dia)} por dia útil</div>
      )}
      {total.semanas.length > 0 && (
        <ul aria-label="Falta por semana">
          {total.semanas.map((w) => (
            <li key={w.inicio}>
              {dm(w.inicio)} a {dm(w.fim)}: {formatarMoeda(w.valor)}
            </li>
          ))}
        </ul>
      )}
      <ul aria-label="Ramos">
        {ramos.map((l) => (
          <li key={l.produto}>
            <b>{l.produto === 'total' ? 'Total' : PRODUTO_LABEL[l.produto]}</b>: {formatarMoeda(l.realizado)} de{' '}
            {formatarMoeda(l.objetivo)} ({formatarPctPontos(l.pct_atingido)}) ·{' '}
            <span className={SELO[l.selo].classe}>{SELO[l.selo].texto}</span>
            {l.falta_por_dia !== null && <> · falta {formatarMoeda(l.falta_por_dia)}/dia útil</>}
          </li>
        ))}
      </ul>
    </section>
  );
}
