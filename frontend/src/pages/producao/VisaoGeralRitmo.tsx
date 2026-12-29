import type { RitmoMeta, VisaoGeralProducao } from '../../api/producao';
import { formatarData } from '../../utils/documentos';
import { formatarMoeda2, formatarPctPontos, PRODUTO_LABEL } from '../../utils/producaoFormat';

type Linha = RitmoMeta['linhas'][number];

const SELO_LABEL: Record<Linha['selo'], { texto: string; classe: string }> = {
  a_frente: { texto: 'À frente do ritmo', classe: 'badge badge-success' },
  atras: { texto: 'Abaixo do ritmo', classe: 'badge badge-warn' },
  meta_atingida: { texto: 'Meta atingida', classe: 'badge badge-success' },
  sem_base: { texto: 'Início do mês', classe: 'badge badge-neutral' },
};

const clamp = (n: number) => (Number.isFinite(n) ? Math.min(100, Math.max(0, n)) : 0);

function dm(iso: string): string {
  return formatarData(iso).slice(0, 5);
}

function periodoSemana(inicio: string, fim: string): string {
  return inicio === fim ? dm(inicio) : `${dm(inicio)} a ${dm(fim)}`;
}

export function VisaoGeralRitmo({
  ritmo,
  outroRecorte,
  recorte,
  objetivo,
  percentual,
  mostrarObjetivo,
}: {
  ritmo: RitmoMeta | null | undefined;
  outroRecorte: boolean;
  recorte: string;
  objetivo: VisaoGeralProducao['kpis']['objetivo'];
  percentual: VisaoGeralProducao['kpis']['pct_real_obj'];
  mostrarObjetivo: boolean;
}) {
  const total = ritmo?.linhas.find((linha) => linha.produto === 'total');
  return (
    <section className="vg-card" aria-labelledby="vg-ritmo-titulo">
      <div>
        <h2 id="vg-ritmo-titulo" className="vg-card-titulo">Ritmo da meta no mês</h2>
        {outroRecorte && (
          <p className="vg-card-sub">O ritmo considera o grupo inteiro no mês da referência.</p>
        )}
      </div>
      {ritmo && total ? <RitmoMensal ritmo={ritmo} total={total} /> : (
        <p className="vg-card-sub">Não há meta mensal do grupo para esta referência.</p>
      )}
      {mostrarObjetivo && (objetivo || percentual) && (
        <div className="vg-objetivo-recorte">
          <h3 className="vg-card-sub">Objetivo publicado · {recorte}</h3>
          {objetivo && <strong>{formatarMoeda2(objetivo.valor)}</strong>}
          {percentual && <span>{formatarPctPontos(percentual.valor)} atingido</span>}
          {(objetivo ?? percentual)?.fonte === 'bi_xlsx' && <span className="bi-tag">BI</span>}
        </div>
      )}
    </section>
  );
}

function RitmoMensal({ ritmo, total }: { ritmo: RitmoMeta; total: Linha }) {
  const ramos = ritmo.linhas.filter((l) => l.produto !== 'total');
  const pct = total.objetivo > 0 ? clamp(total.pct_atingido) : 0;
  const esperadoPct = total.objetivo > 0 ? clamp((100 * total.esperado) / total.objetivo) : 0;
  const falta = Math.max(total.objetivo - total.realizado, 0);
  const frente = total.diferenca >= 0;
  const selo = SELO_LABEL[total.selo];

  return (
    <>
      <div className="vg-ritmo-topo">
        <div>
          <p className="vg-card-sub">
            Dados até {dm(ritmo.referencia)} · {ritmo.dias_uteis_ate_ref} de{' '}
            {ritmo.dias_uteis_mes} dias úteis
            {' · '}{ritmo.dias_uteis_restantes} restantes
          </p>
        </div>
        <div className="vg-ritmo-selos">
          <span className={selo.classe}>{selo.texto}</span>
        </div>
      </div>

      <div className="vg-ritmo-barra-wrap">
        <div
          className="vg-ritmo-trilho"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(pct)}
          aria-label={`Ritmo da meta: ${formatarPctPontos(total.pct_atingido)}`}
        >
          <div className="vg-ritmo-fill" data-selo={total.selo} style={{ width: `${pct}%` }} />
          {ritmo.dias_uteis_ate_ref > 0 && total.objetivo > 0 ? (
            <span
              className="vg-ritmo-esperado"
              style={{ left: `${esperadoPct}%` }}
              title={`Esperado até ${dm(ritmo.referencia)}: ${formatarMoeda2(total.esperado)}`}
              aria-hidden="true"
            />
          ) : null}
        </div>

        <div className="vg-ritmo-legenda">
          <span>
            Realizado: <b>{formatarMoeda2(total.realizado)}</b> (
            {formatarPctPontos(total.pct_atingido)})
          </span>
          <span>Objetivo: <b>{formatarMoeda2(total.objetivo)}</b></span>
          {ritmo.dias_uteis_ate_ref > 0 ? (
            <span>
              Esperado até {dm(ritmo.referencia)}: <b>{formatarMoeda2(total.esperado)}</b>
            </span>
          ) : null}
        </div>
      </div>

      <dl className="vg-ritmo-nums">
        <div className="vg-ritmo-num">
          <dt>Falta para a meta</dt>
          <dd>{formatarMoeda2(falta)}</dd>
        </div>
        <div className="vg-ritmo-num">
          <dt>Necessário por dia útil</dt>
          <dd>{total.falta_por_dia === null ? '—' : formatarMoeda2(total.falta_por_dia)}</dd>
        </div>
        <div className="vg-ritmo-num">
          <dt>{frente ? 'À frente do esperado' : 'Abaixo do esperado'}</dt>
          <dd className={frente ? 'val-up' : 'val-down'}>
            {frente ? '+' : '−'}
            {formatarMoeda2(Math.abs(total.diferenca))}
          </dd>
        </div>
      </dl>

      {total.semanas.length > 0 ? (
        <ul className="vg-ritmo-semanas" aria-label="Meta restante por semana">
          {total.semanas.map((w, i) => (
            <li key={w.inicio} className={i === 0 ? 'atual' : undefined}>
              <span>
                {periodoSemana(w.inicio, w.fim)} · {w.dias_uteis}{' '}
                {w.dias_uteis === 1 ? 'dia útil' : 'dias úteis'}
              </span>
              <strong>{formatarMoeda2(w.valor)}</strong>
            </li>
          ))}
        </ul>
      ) : null}

      {ramos.length > 0 ? (
        <ul className="vg-ritmo-ramos" aria-label="Ritmo da meta por ramo">
          {ramos.map((l) => {
            const nome = l.produto === 'total' ? 'Total' : PRODUTO_LABEL[l.produto];
            return (
              <li key={l.produto}>
                <div className="vg-ritmo-ramo-head">
                  <strong>{nome}</strong>
                  <span>
                    {formatarMoeda2(l.realizado)} / {formatarMoeda2(l.objetivo)} (
                    {formatarPctPontos(l.pct_atingido)})
                    {l.falta_por_dia !== null
                      ? ` · falta ${formatarMoeda2(l.falta_por_dia)}/dia útil`
                      : ''}
                  </span>
                </div>
                <div className="vg-ritmo-ramo-trilho" aria-hidden="true">
                  <div
                    className="vg-ritmo-ramo-fill"
                    data-selo={l.selo}
                    style={{ width: `${l.objetivo > 0 ? clamp(l.pct_atingido) : 0}%` }}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      ) : null}
    </>
  );
}
