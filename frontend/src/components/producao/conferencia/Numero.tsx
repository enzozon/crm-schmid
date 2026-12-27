import { motion } from 'motion/react';

const ALGARISMOS = Array.from({ length: 10 }, (_, i) => i);

/** Número que rola até o valor. O leitor de tela recebe só o valor final. */
export function Numero({ texto }: { texto: string }) {
  const partes = [...texto];
  return (
    <span className="conf-numero">
      <span className="sr-only">{texto}</span>
      <span aria-hidden="true" className="conf-numero-vista">
        {partes.map((c, i) => (/\d/.test(c) ? (
          // Contado da direita: a unidade segue na mesma coluna quando a dezena aparece.
          <span key={partes.length - i} className="conf-casa">
            <motion.span className="conf-coluna" initial={{ y: 0 }} animate={{ y: `${-Number(c)}em` }}
              transition={{ type: 'spring', duration: 0.9, bounce: 0.12, delay: i * 0.05 }}>
              {ALGARISMOS.map((n) => <span key={n}>{n}</span>)}
            </motion.span>
          </span>
        ) : <span key={partes.length - i}>{c}</span>))}
      </span>
    </span>
  );
}
