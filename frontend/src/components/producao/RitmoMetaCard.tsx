import { useEffect, useId, useState, type CSSProperties, type ReactNode } from 'react';
import type { RitmoMeta } from '../../api/producao';
import { formatarData } from '../../utils/documentos';
import { formatarMoeda2, formatarPctPontos, PRODUTO_LABEL } from '../../utils/producaoFormat';
import { IconCalendar, IconClock, IconTarget, IconTrendingUp } from '../Icons';

type Linha = RitmoMeta['linhas'][number];

const SELO: Record<Linha['selo'], { texto: string; classe: string }> = {
  a_frente: { texto: 'À frente', classe: 'val-up' },
  atras: { texto: 'Atrás', classe: 'val-down' },
  meta_atingida: { texto: 'Meta atingida', classe: 'val-up' },
  sem_base: { texto: 'Sem base', classe: '' },
};

const MARCOS = [25, 50, 75, 100] as const;
const DURACAO_MS = 900;
const FESTA_MS = 1800;

const moeda = formatarMoeda2;
const clamp = (n: number) => (Number.isFinite(n) ? Math.min(100, Math.max(0, n)) : 0);
const sinal = (n: number) => (n >= 0 ? '+' : '−');

function dm(iso: string): string {
  return formatarData(iso).slice(0, 5);
}

/** Semana de um dia só vira "11/12" em vez de "11/12 a 11/12". */
export function periodoSemana(inicio: string, fim: string): string {
  return inicio === fim ? dm(inicio) : `${dm(inicio)} a ${dm(fim)}`;
}

/** Segunda-feira (UTC) da semana de uma data ISO, para comparar semanas. */
function segunda(iso: string): number {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  return d.getTime() - ((d.getUTCDay() + 6) % 7) * 86_400_000;
}

const svg = (children: ReactNode) => (
  <svg
    width="16"
    height="16"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    {children}
  </svg>
);

const ICONE = {
  chama: svg(<path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.07-2.14-.22-4.05 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.15.43-2.29 1-3a2.5 2.5 0 0 0 2.5 2.5Z" />),
  raio: svg(<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z" />),
  bandeira: svg(
    <>
      <path d="M4 22V4" />
      <path d="M4 4h12l-2 4 2 4H4" />
    </>,
  ),
  trofeu: svg(
    <>
      <path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0V4Z" />
      <path d="M7 6H4a3 3 0 0 0 3 4M17 6h3a3 3 0 0 1-3 4" />
    </>,
  ),
  pct: svg(
    <>
      <line x1="19" y1="5" x2="5" y2="19" />
      <circle cx="6.5" cy="6.5" r="2.5" />
      <circle cx="17.5" cy="17.5" r="2.5" />
    </>,
  ),
  queda: svg(
    <>
      <polyline points="22 17 13.5 8.5 8.5 13.5 2 7" />
      <polyline points="16 17 22 17 22 11" />
    </>,
  ),
};

type Nivel = { id: string; texto: string; icone: ReactNode };

/** Nível pela % atingida: < 25 Aquecendo, < 75 No ritmo, < 100 Reta final, ≥ 100 Meta batida!. */
export function nivelPorPct(pct: number): Nivel | null {
  if (!Number.isFinite(pct)) return null;
  if (pct >= 100) return { id: 'batida', texto: 'Meta batida!', icone: ICONE.trofeu };
  if (pct >= 75) return { id: 'final', texto: 'Reta final', icone: ICONE.bandeira };
  if (pct >= 25) return { id: 'ritmo', texto: 'No ritmo', icone: ICONE.raio };
  return { id: 'aquecendo', texto: 'Aquecendo', icone: ICONE.chama };
}

function animar(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    typeof window.requestAnimationFrame === 'function' &&
    !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
}

/** Conta de 0 até `valor` (ease-out) num componente pequeno, sem rerender do card; valor final direto com reduced-motion. */
function Contador({ valor, formato }: { valor: number; formato: (n: number) => string }) {
  const [t, setT] = useState(() => (animar() ? 0 : 1));
  useEffect(() => {
    if (!animar()) return;
    let raf = 0;
    let t0: number | null = null;
    const passo = (agora: number) => {
      t0 ??= agora;
      const x = Math.min(1, (agora - t0) / DURACAO_MS);
      setT(1 - (1 - x) ** 4);
      if (x < 1) raf = requestAnimationFrame(passo);
    };
    raf = requestAnimationFrame(passo);
    return () => cancelAnimationFrame(raf);
  }, [valor]);
  return (
    <>
      <span aria-hidden="true">{formato(valor * t)}</span>
      <span className="sr-only">{formato(valor)}</span>
    </>
  );
}

/** Momento (ms) em que a barra, com o ease-out da entrada (quart), passa pelo marco `m` de uma meta em `pct`. */
function atrasoMarco(m: number, pct: number): number {
  return Math.round((1 - (1 - Math.min(1, m / pct)) ** 0.25) * DURACAO_MS);
}

/** Confete só uma vez por sessão e por mês, nunca com reduced-motion; aparece quando a barra termina de crescer. */
function useFesta(ativa: boolean, mes: string): boolean {
  const [festa, setFesta] = useState(false);
  useEffect(() => {
    if (!ativa || !animar()) return;
    const k = `ritmo-festa:${mes}`;
    try {
      if (sessionStorage.getItem(k)) return;
      sessionStorage.setItem(k, '1');
    } catch {
      return;
    }
    const mostra = setTimeout(() => setFesta(true), DURACAO_MS);
    const some = setTimeout(() => setFesta(false), DURACAO_MS + FESTA_MS);
    return () => {
      clearTimeout(mostra);
      clearTimeout(some);
      setFesta(false);
    };
  }, [ativa, mes]);
  return festa;
}

function tomDe(l: Linha): string {
  if (l.objetivo > 0 && l.pct_atingido >= 100) return 'batida';
  return l.selo === 'atras' ? 'atras' : l.selo === 'sem_base' ? 'neutro' : 'frente';
}

function Barra({
  l,
  ate,
  nome,
  referencia,
  grande,
}: {
  l: Linha;
  ate: number;
  nome: string;
  referencia: string;
  grande?: boolean;
}) {
  const valido = l.objetivo > 0;
  const pct = valido ? clamp(l.pct_atingido) : 0;
  const marca = valido ? clamp((100 * l.esperado) / l.objetivo) : 0;
  const comMarca = valido && ate > 0;
  const lado = marca < 30 ? 'ini' : marca > 70 ? 'fim' : 'meio';
  return (
    <div className={`ritmo-barra ritmo-${tomDe(l)}${grande ? ' ritmo-grande' : ''}`}>
      <div
        className="ritmo-trilho"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(pct)}
        aria-valuetext={`${formatarPctPontos(l.pct_atingido)} da meta de ${moeda(l.objetivo)}${
          comMarca ? `; esperado até a data de corte: ${moeda(l.esperado)}` : ''
        }`}
        aria-label={`Progresso da meta de ${nome}: ${moeda(l.realizado)} de ${moeda(l.objetivo)}`}
      >
        <div className="ritmo-fill" style={{ width: `${pct}%` }} />
        {grande &&
          valido &&
          MARCOS.map((m) => (
            <span
              key={m}
              className={`ritmo-marco${pct >= m ? ' aceso' : ''}`}
              style={{ left: `${m}%`, animationDelay: `${atrasoMarco(m, pct)}ms` }}
              aria-hidden="true"
            />
          ))}
        {comMarca && (
          <div
            className="ritmo-esperado"
            style={{ left: `${marca}%` }}
            aria-hidden="true"
            title={`Esperado: ${moeda(l.esperado)}`}
          >
            {grande && (
              <span className="ritmo-esperado-rotulo" data-lado={lado}>
                <span>Esperado até {dm(referencia)}</span>
                <b>{moeda(l.esperado)}</b>
              </span>
            )}
          </div>
        )}
      </div>
      {grande && valido ? (
        <div className="ritmo-marcos-legenda" aria-hidden="true">
          {MARCOS.map((m) => (
            <span
              key={m}
              className={pct >= m ? 'aceso' : ''}
              style={{ left: `${m}%`, animationDelay: `${atrasoMarco(m, pct)}ms` }}
            >
              {m === 100 ? 'Meta' : `${m}%`}
            </span>
          ))}
        </div>
      ) : (
        !grande && <span className="ritmo-meta">Meta {moeda(l.objetivo)}</span>
      )}
    </div>
  );
}

function Num({
  rotulo,
  valor,
  icone,
  classe,
}: {
  rotulo: string;
  valor: ReactNode;
  icone: ReactNode;
  classe?: string;
}) {
  return (
    <div className={`ritmo-num${classe ? ` ${classe}` : ''}`}>
      <dt>
        <span className="ritmo-num-ico" aria-hidden="true">
          {icone}
        </span>
        {rotulo}
      </dt>
      <dd>{valor}</dd>
    </div>
  );
}

function mensagem(total: Linha, ate: number, falta: number): string {
  if (!(total.objetivo > 0)) return 'Sem meta definida para o mês.';
  if (total.pct_atingido >= 100) return 'Meta batida! Tudo o que entrar agora é resultado extra.';
  const porDia =
    total.falta_por_dia === null
      ? `Faltam ${moeda(falta)} para a meta.`
      : `Faltam ${moeda(total.falta_por_dia)} por dia útil — dá pra fazer!`;
  if (ate === 0) return `Ainda sem dias úteis no mês. ${porDia}`;
  const dif = moeda(Math.abs(total.diferenca));
  return total.diferenca >= 0
    ? `Você está ${dif} à frente do esperado. ${porDia}`
    : `Você está ${dif} atrás do esperado. ${porDia}`;
}

const CONFETES = Array.from({ length: 14 }, (_, i) => i);

export function RitmoMetaCard({ ritmo }: { ritmo: RitmoMeta | null | undefined }) {
  const total = ritmo?.linhas.find((l) => l.produto === 'total');
  if (!ritmo || !total) return null;
  // key: trocar o mês remonta o card e refaz as animações do zero
  return <Card key={ritmo.referencia} ritmo={ritmo} total={total} />;
}

function Card({ ritmo, total }: { ritmo: RitmoMeta; total: Linha }) {
  const semanasId = useId();
  const valido = total.objetivo > 0;
  const bateu = valido && total.pct_atingido >= 100;
  const festa = useFesta(bateu, ritmo.referencia.slice(0, 7));
  const ramos = ritmo.linhas.filter((l) => l.produto !== 'total');
  const ate = ritmo.dias_uteis_ate_ref;
  const falta = Math.max(total.objetivo - total.realizado, 0);
  const nivel = valido ? nivelPorPct(total.pct_atingido) : null;
  const frente = total.diferenca >= 0;
  const semanaRef = segunda(ritmo.referencia);

  return (
    <section
      className={`chart-card ritmo-card${bateu ? ' ritmo-card-batida' : ''}`}
      aria-labelledby="ritmo-meta-titulo"
    >
      {festa && (
        <div className="ritmo-confete" aria-hidden="true">
          {CONFETES.map((i) => (
            <i key={i} style={{ '--i': i } as CSSProperties} />
          ))}
        </div>
      )}
      <div className="chart-card-head">
        <div>
          <h2 className="chart-card-title" id="ritmo-meta-titulo">
            Ritmo da meta
          </h2>
          <p className="chart-card-sub">
            Dados até {dm(ritmo.referencia)} — {ate} de {ritmo.dias_uteis_mes} dias úteis
          </p>
        </div>
        <div className="ritmo-selos">
          {nivel && (
            <span className={`ritmo-nivel ritmo-nivel-${nivel.id}`}>
              {nivel.icone}
              {nivel.texto}
            </span>
          )}
          <span className={`ritmo-selo ${SELO[total.selo].classe}`}>{SELO[total.selo].texto}</span>
        </div>
      </div>

      <div className="ritmo-hero">
        <div>
          <div className="ritmo-realizado">
            <Contador valor={total.realizado} formato={moeda} />
          </div>
          <div className="ritmo-de">de {moeda(total.objetivo)}</div>
        </div>
        {valido && (
          <div className="ritmo-pct">
            <Contador valor={total.pct_atingido} formato={(n) => formatarPctPontos(n)} />
            <small>da meta</small>
          </div>
        )}
      </div>

      <Barra l={total} ate={ate} nome="Total" referencia={ritmo.referencia} grande />

      <p className={`ritmo-msg ritmo-msg-${tomDe(total)}`}>
        {nivel?.icone}
        <span>{mensagem(total, ate, falta)}</span>
      </p>

      <dl className="ritmo-nums">
        <Num rotulo="Falta no total" icone={IconTarget} valor={moeda(falta)} />
        <Num
          rotulo="Por dia útil"
          icone={IconCalendar}
          valor={total.falta_por_dia === null ? '—' : moeda(total.falta_por_dia)}
        />
        <Num rotulo="Dias úteis restantes" icone={IconClock} valor={ritmo.dias_uteis_restantes} />
        <Num rotulo="Atingido" icone={ICONE.pct} valor={formatarPctPontos(total.pct_atingido)} />
        {ate > 0 && (
          <Num
            rotulo={frente ? 'À frente do esperado' : 'Atrás do esperado'}
            icone={frente ? IconTrendingUp : ICONE.queda}
            classe={frente ? 'ritmo-num-frente' : 'ritmo-num-atras'}
            valor={`${sinal(total.diferenca)}${moeda(Math.abs(total.diferenca))}`}
          />
        )}
      </dl>

      {total.semanas.length > 0 && (
        <div className="ritmo-bloco">
          <h3 className="ritmo-subtitulo" id={semanasId}>
            Falta por semana
          </h3>
          <ol className="ritmo-semanas" aria-labelledby={semanasId}>
            {total.semanas.map((w, i) => {
              const atual = i === 0;
              return (
                <li key={w.inicio} className={atual ? 'atual' : undefined} aria-current={atual ? 'true' : undefined}>
                  <span className="ritmo-semana-periodo">
                    {periodoSemana(w.inicio, w.fim)}
                    {atual && (
                      <em>{segunda(w.inicio) === semanaRef ? 'Esta semana' : 'Próxima semana'}</em>
                    )}
                  </span>
                  <b>{moeda(w.valor)}</b>
                  <span className="ritmo-semana-dias">
                    {w.dias_uteis} {w.dias_uteis === 1 ? 'dia útil' : 'dias úteis'}
                  </span>
                </li>
              );
            })}
          </ol>
        </div>
      )}

      {ramos.length > 0 && (
        <div className="ritmo-bloco">
          <h3 className="ritmo-subtitulo">Por ramo</h3>
          <ul className="ritmo-ramos" aria-label="Ramos">
            {ramos.map((l) => {
              const nome = l.produto === 'total' ? 'Total' : PRODUTO_LABEL[l.produto];
              return (
                <li key={l.produto}>
                  <div className="ritmo-ramo-head">
                    <b>{nome}</b>
                    <span>
                      {moeda(l.realizado)} ({formatarPctPontos(l.pct_atingido)}){' '}
                      <span className={SELO[l.selo].classe}>{SELO[l.selo].texto}</span>
                      {l.falta_por_dia !== null && <> · falta {moeda(l.falta_por_dia)}/dia útil</>}
                    </span>
                  </div>
                  <Barra l={l} ate={ate} nome={nome} referencia={ritmo.referencia} />
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </section>
  );
}
