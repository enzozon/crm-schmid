import { motion } from 'motion/react';
import { useId } from 'react';
import { centavos, motivo, semCifrao, type Seguradora } from './textos';

const L = 420;
const ALTURA = 150;
const NO = 10;
const VAO = 24;

function fita(x0: number, y0: number, x1: number, y1: number, h: number): string {
  const m = (x0 + x1) / 2;
  return `M${x0} ${y0}C${m} ${y0} ${m} ${y1} ${x1} ${y1}V${y1 + h}C${m} ${y1 + h} ${m} ${y0 + h} ${x0} ${y0 + h}Z`;
}

/** Portal → CRM → Metas na escala do valor. Só desenha entre valores conhecidos e positivos. */
export function Caminho({ s }: { s: Seguradora }) {
  const grad = useId();
  const pontos = [
    { nome: 'Portal', v: centavos(s.portal), porque: 'A leitura guardada não traz um total do portal para comparar.' },
    { nome: 'CRM', v: centavos(s.crm), porque: motivo('sem_dado') },
    { nome: 'Metas', v: centavos(s.metas), porque: motivo(s.motivo_metas) },
  ];
  const lidos = pontos.flatMap((p) => (p.v !== null && p.v > 0 ? [{ nome: p.nome, v: p.v }] : []));
  const referencia = pontos.find((p) => p.v !== null)?.v;
  const maior = Math.max(...lidos.map((p) => p.v));
  const alt = (v: number) => (v / maior) * ALTURA;
  const x = (i: number) => (i * (L - NO)) / (lidos.length - 1);
  // Cada diferença ocupa uma faixa própria embaixo: a que falta sai para a direita, a que sobra entra pela esquerda.
  let base = ALTURA + VAO;
  const trechos = lidos.slice(1).map((b, i) => {
    const a = lidos[i]!;
    const h = alt(Math.min(a.v, b.v));
    const d = b.v - a.v;
    const hd = d === 0 ? 0 : Math.max(2, alt(Math.abs(d)));
    const y = base;
    if (d !== 0) base += hd + 8;
    return { i, h, d, hd, y };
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
          </defs>
          <motion.g initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.5 }}>
            {trechos.map(({ i, h, d, hd, y }) => {
              const de = x(i) + NO;
              return (
                <g key={i}>
                  <path d={fita(de, 0, x(i + 1), 0, h)} opacity="0.32"
                    fill={i + 1 === fim ? `url(#${grad}ok)` : 'var(--conf-no)'} />
                  {d < 0 ? (
                    <>
                      <path d={fita(de, h, x(fim), y, hd)} fill={`url(#${grad}falta)`} opacity="0.4" />
                      <rect x={x(fim)} y={y} width={NO} height={hd} rx="2" fill="var(--conf-ruim)" />
                    </>
                  ) : null}
                  {d > 0 ? (
                    <>
                      <path d={fita(NO, y, x(i + 1), h, hd)} fill={`url(#${grad}sobra)`} opacity="0.4" />
                      <rect x="0" y={y} width={NO} height={hd} rx="2" fill="var(--conf-ruim)" />
                    </>
                  ) : null}
                </g>
              );
            })}
            {lidos.map((p, i) => (
              <rect key={p.nome} x={x(i)} y="0" width={NO} height={alt(p.v)} rx="2"
                fill={i === fim ? 'var(--conf-ok)' : 'var(--conf-no)'} />
            ))}
          </motion.g>
        </svg>
        {lidos.map((p, i) => (
          <span key={p.nome} style={{ top: `${(alt(p.v) / 2 / total) * 100}%`, ...(i === fim ? { right: 0 } : { left: `${(x(i) / L) * 100}%` }) }}>
            {p.nome}
          </span>
        ))}
        </div>
      ) : null}
      <dl className="conf-pontos">
        {pontos.map((p) => (
          <div key={p.nome}>
            <dt>{p.nome}</dt>
            <dd data-ruim={(p.v !== null && p.v !== referencia) || undefined}>
              {p.v === null ? 'sem valor' : semCifrao(p.v)}
            </dd>
          </div>
        ))}
      </dl>
      {pontos.filter((p) => p.v === null).map((p) => (
        <p key={p.nome} className="conf-porque"><b>{p.nome}:</b> {p.porque}</p>
      ))}
    </div>
  );
}
