/* Escrito a partir do comportamento do beUI. Aviso MIT em ./LICENCAS.md. */
import { motion } from 'motion/react';
import './comum.css';

const ALGARISMOS = Array.from({ length: 10 }, (_, i) => i);

/** Número que rola até o valor. O leitor de tela recebe só o valor final. */
export function Numero({ texto }: { texto: string }) {
  const partes = [...texto];
  return (
    <span className="peca-numero">
      <span className="sr-only">{texto}</span>
      <span aria-hidden="true" className="peca-numero-vista">
        {partes.map((c, i) => (/\d/.test(c) ? (
          // Contado da direita: a unidade segue na mesma coluna quando a dezena aparece.
          <span key={partes.length - i} className="peca-casa">
            <motion.span className="peca-coluna" initial={{ y: 0 }} animate={{ y: `${-Number(c)}em` }}
              transition={{ type: 'spring', duration: 0.9, bounce: 0.12, delay: i * 0.05 }}>
              {ALGARISMOS.map((n) => <span key={n}>{n}</span>)}
            </motion.span>
          </span>
        ) : <span key={partes.length - i}>{c}</span>))}
      </span>
    </span>
  );
}
