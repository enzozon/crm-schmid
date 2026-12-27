/* Escrito a partir do comportamento do beUI. Aviso MIT em ./LICENCAS.md. */
import { motion, useReducedMotion } from 'motion/react';
import { useId, type ReactNode } from 'react';
import { IconChevronDown } from '../Icons';
import './comum.css';

/** Tom da bolinha e das barras: certo, errado, pendente, ou fora (tracejado). */
export type Estado = 'ok' | 'ruim' | 'espera' | 'fora';

export interface ItemSanfona {
  id: string;
  titulo: string;
  estado: Estado;
  conteudo: ReactNode;
}

/** Itens colados; o aberto se solta dos vizinhos. */
export function Sanfona({ itens, aberto, onAbrir }: {
  itens: ItemSanfona[]; aberto: string | null; onAbrir: (id: string | null) => void;
}) {
  const base = useId();
  const parado = useReducedMotion();
  const transition = parado ? { duration: 0 } : { type: 'spring' as const, duration: 0.5, bounce: 0.22 };
  const qual = itens.findIndex((i) => i.id === aberto);
  return (
    <div className="peca-sanfona">
      {itens.map((item, i) => {
        const esta = i === qual;
        const solta = qual >= 0 && (esta || i - 1 === qual); // separada da de cima
        const topo = i === 0 || solta ? 22 : 0;
        const pe = i === itens.length - 1 || esta || i + 1 === qual ? 22 : 0;
        return (
          <motion.div key={item.id} className="peca-sanfona-item" initial={false} transition={transition}
            animate={{
              marginTop: i > 0 && solta ? 12 : 0,
              borderTopLeftRadius: topo, borderTopRightRadius: topo,
              borderBottomLeftRadius: pe, borderBottomRightRadius: pe,
            }}>
            <h2>
              <button type="button" id={`${base}-${item.id}`} aria-expanded={esta}
                aria-controls={`${base}-${item.id}-painel`} onClick={() => onAbrir(esta ? null : item.id)}>
                <i data-estado={item.estado} aria-hidden="true" />
                <span>{item.titulo}</span>
                <span className="peca-seta" data-aberta={esta || undefined}>{IconChevronDown}</span>
              </button>
            </h2>
            <motion.div id={`${base}-${item.id}-painel`} role="region" aria-labelledby={`${base}-${item.id}`}
              className="peca-sanfona-painel" inert={!esta} initial={false} transition={transition}
              animate={{ height: esta ? 'auto' : 0, opacity: esta ? 1 : 0 }}>
              <div className="peca-sanfona-dentro">{item.conteudo}</div>
            </motion.div>
          </motion.div>
        );
      })}
    </div>
  );
}
