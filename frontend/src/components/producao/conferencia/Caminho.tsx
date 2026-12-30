import { motion } from 'motion/react';
import { useId } from 'react';
import {
  centavos,
  centavosParaReaisInteiros,
  motivo,
  semCifrao,
  semCifraoReais,
  type DetalheConferencia,
  type Seguradora,
} from './textos';

const L = 420;
const ALTURA = 150;
const NO = 10;
const VAO = 24;

function fita(x0: number, y0: number, x1: number, y1: number, h: number): string {
  const m = (x0 + x1) / 2;
  return `M${x0} ${y0}C${m} ${y0} ${m} ${y1} ${x1} ${y1}V${y1 + h}C${m} ${y1 + h} ${m} ${y0 + h} ${x0} ${y0 + h}Z`;
}

interface Ponto {
  id: 'portal' | 'segunda_fonte' | 'crm' | 'metas';
  nome: string;
  curto: string;
  v: number | null;
  porque: string;
}

type Estado = 'confere' | 'difere' | 'explicado' | 'sem prova';

/** Cada ponto contra o CRM; só a comparação com a segunda fonte aceita reais inteiros. */
function estados(s: Seguradora | DetalheConferencia): Record<Ponto['id'], Estado | null> {
  const sf = s.segunda_fonte;
  const crm = centavos(s.crm);
  const contra = (v: number | null, inteiros = false): Estado | null => {
    if (v === null || crm === null) return null;
    const igual = inteiros ? centavosParaReaisInteiros(v) === centavosParaReaisInteiros(crm) : v === crm;
    return igual ? 'confere' : 'difere';
  };
  const portal = contra(centavos(s.portal));
  let segunda = contra(centavos(sf?.total), Boolean(sf?.precisao_reais));
  // Total igual com itens diferentes também é diferença.
  if (segunda && sf?.situacao === 'sem_explicacao') segunda = 'difere';
  if (segunda && sf?.situacao === 'sem_prova') segunda = 'sem prova';
  if (segunda === 'difere' && sf?.situacao === 'explicada') segunda = 'explicado';
  const metas = s.onde === 'metas' && s.metas != null ? 'difere' : contra(centavos(s.metas));
  const fontes = [portal, segunda];
  const doCrm = s.onde === 'crm' || fontes.includes('difere') ? 'difere'
    : fontes.includes('explicado') ? 'explicado'
      : fontes.includes('confere') ? 'confere' : 'sem prova';
  return { portal, segunda_fonte: segunda, crm: crm === null ? null : doCrm, metas };
}

/** Portal → 2ª fonte → CRM → Metas na escala do valor. Só desenha entre valores conhecidos e positivos. */
export function Caminho({ s }: { s: Seguradora | DetalheConferencia }) {
  const grad = useId();
  const sf = s.segunda_fonte;
  const inteiros = Boolean(sf?.precisao_reais);
  const estado = estados(s);
  const semSegunda = !sf?.nome && sf?.motivo === 'sem_segunda_fonte';
  const porqueSegunda = sf?.situacao === 'sem_prova' || !sf?.nome ? (sf?.motivo ?? 'segunda_fonte_ausente') : 'sem_total';
  const pontos: Ponto[] = [
    { id: 'portal', nome: 'Portal', curto: 'Portal', v: centavos(s.portal), porque: 'A leitura guardada não traz um total do portal para comparar.' },
    ...(semSegunda ? [] : [{ id: 'segunda_fonte' as const, nome: 'Segunda fonte', curto: '2ª fonte', v: centavos(sf?.total), porque: motivo(porqueSegunda) }]),
    { id: 'crm', nome: 'CRM', curto: 'CRM', v: centavos(s.crm), porque: motivo('sem_dado') },
    { id: 'metas', nome: 'Metas', curto: 'Metas', v: centavos(s.metas), porque: motivo(s.motivo_metas) },
  ];

  const lidos = pontos.flatMap((p) => (p.v !== null && p.v > 0 ? [p as Ponto & { v: number }] : []));

  const maior = Math.max(...lidos.map((p) => p.v), 1);
  const alt = (v: number) => (v / maior) * ALTURA;
  const x = (i: number) => (i * (L - NO)) / (lidos.length - 1);
  // Cada diferença ocupa uma faixa própria embaixo: a que falta sai para a direita, a que sobra entra pela esquerda.
  let base = ALTURA + VAO;
  const trechos = lidos.slice(1).map((b, i) => {
    const a = lidos[i]!;
    const h = alt(Math.min(a.v, b.v));
    const comSegunda = a.id === 'segunda_fonte' || b.id === 'segunda_fonte';
    const ehExplicado = comSegunda && estado.segunda_fonte === 'explicado';
    const igualEmReais =
      comSegunda && inteiros && centavosParaReaisInteiros(a.v) === centavosParaReaisInteiros(b.v);
    const d = igualEmReais ? 0 : b.v - a.v;
    const hd = d === 0 ? 0 : Math.max(2, alt(Math.abs(d)));
    const y = base;
    if (d !== 0) base += hd + 8;
    return { i, h, d, hd, y, ehExplicado };
  });
  const fim = lidos.length - 1;
  const total = Math.max(ALTURA, base - 8);
  return (
    <div>
      {lidos.length > 1 ? (
        <div className="conf-caminho" aria-hidden="true">
          <svg viewBox={`0 0 ${L} ${total}`} preserveAspectRatio="none">
            <defs>
              <linearGradient id={`${grad}ok`}><stop stopColor="var(--conf-no)" /><stop offset="1" stopColor="var(--conf-ok)" /></linearGradient>
              <linearGradient id={`${grad}falta`}><stop stopColor="var(--conf-no)" /><stop offset="1" stopColor="var(--conf-ruim)" /></linearGradient>
              <linearGradient id={`${grad}sobra`}><stop stopColor="var(--conf-ruim)" /><stop offset="1" stopColor="var(--conf-no)" /></linearGradient>
              <linearGradient id={`${grad}exp-falta`}><stop stopColor="var(--conf-no)" /><stop offset="1" stopColor="var(--conf-espera)" /></linearGradient>
              <linearGradient id={`${grad}exp-sobra`}><stop stopColor="var(--conf-espera)" /><stop offset="1" stopColor="var(--conf-no)" /></linearGradient>
            </defs>
            <motion.g initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.5 }}>
              {trechos.map(({ i, h, d, hd, y, ehExplicado }) => {
                const de = x(i) + NO;
                const corBarra = ehExplicado ? 'var(--conf-espera)' : 'var(--conf-ruim)';
                const gradFalta = ehExplicado ? `url(#${grad}exp-falta)` : `url(#${grad}falta)`;
                const gradSobra = ehExplicado ? `url(#${grad}exp-sobra)` : `url(#${grad}sobra)`;
                return (
                  <g key={i}>
                    <path d={fita(de, 0, x(i + 1), 0, h)} opacity="0.32"
                      fill={i + 1 === fim ? `url(#${grad}ok)` : 'var(--conf-no)'} />
                    {d < 0 ? (
                      <>
                        <path d={fita(de, h, x(fim), y, hd)} fill={gradFalta} opacity="0.4" />
                        <rect x={x(fim)} y={y} width={NO} height={hd} rx="2" fill={corBarra} />
                      </>
                    ) : null}
                    {d > 0 ? (
                      <>
                        <path d={fita(NO, y, x(i + 1), h, hd)} fill={gradSobra} opacity="0.4" />
                        <rect x="0" y={y} width={NO} height={hd} rx="2" fill={corBarra} />
                      </>
                    ) : null}
                  </g>
                );
              })}
              {lidos.map((p, i) => (
                <rect key={p.id} x={x(i)} y="0" width={NO} height={alt(p.v)} rx="2"
                  fill={i === fim ? 'var(--conf-ok)' : 'var(--conf-no)'} />
              ))}
            </motion.g>
          </svg>
          {lidos.map((p, i) => (
            <span key={p.id} style={{ top: `${(alt(p.v) / 2 / total) * 100}%`, ...(i === fim ? { right: 0 } : { left: `${(x(i) / L) * 100}%` }) }}>
              {p.curto}
            </span>
          ))}
        </div>
      ) : null}
      <dl className="conf-pontos" data-tres={pontos.length === 3 || undefined}>
        {pontos.map((p) => {
          const e = p.v === null ? null : estado[p.id];
          const itensDiferem = e === 'difere' && s.motivo === 'itens_se_compensam'
            && (p.id === 'segunda_fonte' || p.id === 'crm');
          return (
            <div key={p.id}>
              <dt>{p.nome}</dt>
              <dd data-ruim={e === 'difere' || undefined} data-explicada={e === 'explicado' || undefined}>
                {p.v === null ? 'sem valor'
                  : p.id === 'segunda_fonte' && inteiros ? semCifraoReais(p.v) : semCifrao(p.v)}
                {e ? <small>{itensDiferem ? 'itens diferem' : e}</small> : null}
              </dd>
            </div>
          );
        })}
      </dl>
      {pontos.filter((p) => p.v === null).map((p) => (
        <p key={p.id} className="conf-porque"><b>{p.nome}:</b> {p.porque}</p>
      ))}
    </div>
  );
}
