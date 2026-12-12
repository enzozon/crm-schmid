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

type Linha = RitmoMeta['linhas'][number];

const clamp = (n: number) => Math.min(100, Math.max(0, n));
const sinal = (n: number) => (n >= 0 ? '+' : '−');

function Barra({ l, ate, nome, grande }: { l: Linha; ate: number; nome: string; grande?: boolean }) {
  const valido = l.objetivo > 0;
  const pct = valido ? clamp(l.pct_atingido) : 0;
  const marca = valido ? clamp((100 * l.esperado) / l.objetivo) : 0;
  const tom = l.selo === 'atras' ? 'atras' : l.selo === 'sem_base' ? 'neutro' : 'frente';
  return (
    <div className={`ritmo-barra ritmo-${tom}${grande ? ' ritmo-grande' : ''}`}>
      <div
        className="ritmo-trilho"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(pct)}
        aria-valuetext={`${formatarPctPontos(l.pct_atingido)} da meta de ${formatarMoeda(l.objetivo)}${
          valido && ate > 0 ? `; esperado até a data de corte: ${formatarMoeda(l.esperado)}` : ''
        }`}
        aria-label={`Progresso da meta de ${nome}: ${formatarMoeda(l.realizado)} de ${formatarMoeda(l.objetivo)}`}
      >
        <div className="ritmo-fill" style={{ width: `${pct}%` }} />
        {valido && ate > 0 && (
          <div
            className="ritmo-esperado"
            style={{ left: `${marca}%` }}
            aria-hidden="true"
            title={`Esperado: ${formatarMoeda(l.esperado)}`}
          />
        )}
      </div>
      <span className="ritmo-meta">Meta {formatarMoeda(l.objetivo)}</span>
    </div>
  );
}

function Num({ rotulo, valor, classe }: { rotulo: string; valor: React.ReactNode; classe?: string }) {
  return (
    <div className="ritmo-num">
      <dt>{rotulo}</dt>
      <dd className={classe}>{valor}</dd>
    </div>
  );
}

export function RitmoMetaCard({ ritmo }: { ritmo: RitmoMeta | null | undefined }) {
  const total = ritmo?.linhas.find((l) => l.produto === 'total');
  if (!ritmo || !total) return null;
  const ramos = ritmo.linhas.filter((l) => l.produto !== 'total');
  const ate = ritmo.dias_uteis_ate_ref;
  const falta = Math.max(total.objetivo - total.realizado, 0);
  return (
    <section className="chart-card" aria-labelledby="ritmo-meta-titulo">
      <div className="chart-card-head">
        <div>
          <h2 className="chart-card-title" id="ritmo-meta-titulo">
            Ritmo da meta
          </h2>
          <p className="chart-card-sub">
            Dados até {dm(ritmo.referencia)} — {ate} de {ritmo.dias_uteis_mes} dias úteis
          </p>
        </div>
        <span className={SELO[total.selo].classe}>{SELO[total.selo].texto}</span>
      </div>
      <div className="kpi-value">{formatarMoeda(total.realizado)}</div>
      <Barra l={total} ate={ate} nome="Total" grande />
      <p className="kpi-sub ritmo-legenda">
        {ate === 0 ? 'Ainda sem dias úteis no mês' : `Marcador: esperado até ${dm(ritmo.referencia)} ${formatarMoeda(total.esperado)}`}
      </p>
      <dl className="ritmo-nums">
        <Num rotulo="Falta no total" valor={formatarMoeda(falta)} />
        <Num
          rotulo="Por dia útil"
          valor={total.falta_por_dia === null ? '—' : formatarMoeda(total.falta_por_dia)}
        />
        <Num rotulo="Dias úteis restantes" valor={ritmo.dias_uteis_restantes} />
        <Num rotulo="Atingido" valor={formatarPctPontos(total.pct_atingido)} />
        {ate > 0 && (
          <Num
            rotulo={total.diferenca >= 0 ? 'À frente do esperado' : 'Atrás do esperado'}
            classe={total.diferenca >= 0 ? 'val-up' : 'ritmo-atras-txt'}
            valor={`${sinal(total.diferenca)}${formatarMoeda(Math.abs(total.diferenca))}`}
          />
        )}
      </dl>
      {total.semanas.length > 0 && (
        <ul className="ritmo-semanas" aria-label="Falta por semana">
          {total.semanas.map((w) => (
            <li key={w.inicio}>
              {dm(w.inicio)} a {dm(w.fim)}: <b>{formatarMoeda(w.valor)}</b>
            </li>
          ))}
        </ul>
      )}
      {ramos.length > 0 && (
        <ul className="ritmo-ramos" aria-label="Ramos">
          {ramos.map((l) => {
            const nome = l.produto === 'total' ? 'Total' : PRODUTO_LABEL[l.produto];
            return (
              <li key={l.produto}>
                <div className="ritmo-ramo-head">
                  <b>{nome}</b>
                  <span>
                    {formatarMoeda(l.realizado)} ({formatarPctPontos(l.pct_atingido)}){' '}
                    <span className={SELO[l.selo].classe}>{SELO[l.selo].texto}</span>
                    {l.falta_por_dia !== null && <> · falta {formatarMoeda(l.falta_por_dia)}/dia útil</>}
                  </span>
                </div>
                <Barra l={l} ate={ate} nome={nome} />
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
