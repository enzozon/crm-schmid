/*
 * Lista de decisões adaptada de "Decision Inbox (clean)", affectUI
 * (https://github.com/flohoeller/affectui). Aviso MIT em ./LICENCAS.md.
 */
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import type { ReactNode } from 'react';
import { frase, motivo, type Seguradora } from './textos';

const Alerta = (
  <svg className="conf-glifo" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
    <path d="M6.7 2.3a1.5 1.5 0 0 1 2.6 0l5.4 9.4A1.5 1.5 0 0 1 13.4 14H2.6a1.5 1.5 0 0 1-1.3-2.3Z" fill="currentColor" />
    <path className="conf-corte" d="M8 5.8v3.2" strokeWidth="1.4" strokeLinecap="round" fill="none" />
    <circle className="conf-corte-ponto" cx="8" cy="11.3" r="0.8" />
  </svg>
);
export const Feito = (
  <svg className="conf-glifo" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
    <circle cx="8" cy="8" r="6.5" fill="currentColor" />
    <path className="conf-corte" d="m5.3 8.2 1.8 1.8 3.6-3.8" fill="none" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

interface Props {
  itens: Seguradora[];
  /** Há seguradora sem prova ou fora da conta: "tudo batendo" seria mentira. */
  resta: boolean;
  onVer: (s: Seguradora) => void;
  acao?: (s: Seguradora) => ReactNode;
}

export function Decisoes({ itens, resta, onVer, acao }: Props) {
  const parado = useReducedMotion();
  const n = itens.length;
  return (
    <section className="conf-cartao conf-decisoes" data-limpo={n === 0 || undefined} aria-label="Precisam de você">
      <h2 className="conf-decisoes-topo" aria-live="polite">
        {n > 0 ? Alerta : Feito}
        <span>{n > 0 ? `${n} ${n === 1 ? 'precisa' : 'precisam'} de você` : 'Nada esperando você'}</span>
      </h2>
      <AnimatePresence initial={false}>
        {itens.map((s) => (
          <motion.div key={s.seguradora} className="conf-decisao" exit={{ height: 0, opacity: 0 }}
            transition={{ duration: parado ? 0 : 0.46, ease: [0.22, 1, 0.36, 1] }}>
            <div className="conf-decisao-dentro">
              <h3>{s.nome}: {frase(s)}</h3>
              <p>{motivo(s.motivo)}</p>
              <div className="conf-acoes">
                {acao?.(s)}
                <button type="button" className="conf-botao" onClick={() => onVer(s)}>
                  Ver onde <span className="sr-only">em {s.nome}</span>
                </button>
              </div>
            </div>
          </motion.div>
        ))}
      </AnimatePresence>
      {n === 0 ? (
        <p className="conf-decisoes-vazio">
          {resta ? 'Nenhuma diferença encontrada no que já foi conferido.' : 'Tudo o que foi lido está batendo.'}
        </p>
      ) : null}
    </section>
  );
}
