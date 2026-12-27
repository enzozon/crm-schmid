/*
 * Lista de decisões adaptada de "Decision Inbox (clean)", affectUI
 * (https://github.com/flohoeller/affectui). Aviso MIT em ./LICENCAS.md.
 */
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import type { ReactNode } from 'react';
import './comum.css';

const Alerta = (
  <svg className="peca-glifo" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
    <path d="M6.7 2.3a1.5 1.5 0 0 1 2.6 0l5.4 9.4A1.5 1.5 0 0 1 13.4 14H2.6a1.5 1.5 0 0 1-1.3-2.3Z" fill="currentColor" />
    <path className="peca-corte" d="M8 5.8v3.2" strokeWidth="1.4" strokeLinecap="round" fill="none" />
    <circle className="peca-corte-ponto" cx="8" cy="11.3" r="0.8" />
  </svg>
);
export const Feito = (
  <svg className="peca-glifo" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
    <circle cx="8" cy="8" r="6.5" fill="currentColor" />
    <path className="peca-corte" d="m5.3 8.2 1.8 1.8 3.6-3.8" fill="none" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

export interface ItemDecisao {
  id: string;
  titulo: string;
  texto: string;
  acoes: ReactNode;
}

export function Decisoes({ rotulo, titulo, vazio, itens }: {
  /** Nome da seção para o leitor de tela. */
  rotulo: string;
  titulo: string;
  /** Aparece quando não há item: diga só o que foi de fato verificado. */
  vazio: string;
  itens: ItemDecisao[];
}) {
  const parado = useReducedMotion();
  const n = itens.length;
  return (
    <section className="peca-decisoes" data-limpo={n === 0 || undefined} aria-label={rotulo}>
      <h2 className="peca-decisoes-topo" aria-live="polite">
        {n > 0 ? Alerta : Feito}
        <span>{titulo}</span>
      </h2>
      <AnimatePresence initial={false}>
        {itens.map((item) => (
          <motion.div key={item.id} className="peca-decisao" exit={{ height: 0, opacity: 0 }}
            transition={{ duration: parado ? 0 : 0.46, ease: [0.22, 1, 0.36, 1] }}>
            <div className="peca-decisao-dentro">
              <h3>{item.titulo}</h3>
              <p>{item.texto}</p>
              <div className="peca-acoes">{item.acoes}</div>
            </div>
          </motion.div>
        ))}
      </AnimatePresence>
      {n === 0 ? <p className="peca-decisoes-vazio">{vazio}</p> : null}
    </section>
  );
}
