import type { ReactNode } from 'react';
import { Decisoes as Lista } from '../../comum/Decisoes';
import { frase, motivo, type Seguradora } from './textos';

interface Props {
  itens: Seguradora[];
  /** Há seguradora sem prova ou fora da conta: "tudo batendo" seria mentira. */
  resta: boolean;
  onVer: (s: Seguradora) => void;
  acao?: (s: Seguradora) => ReactNode;
}

export function Decisoes({ itens, resta, onVer, acao }: Props) {
  const n = itens.length;
  return (
    <Lista rotulo="Precisam de você"
      titulo={n > 0 ? `${n} ${n === 1 ? 'precisa' : 'precisam'} de você` : 'Nada esperando você'}
      vazio={resta ? 'Nenhuma diferença encontrada no que já foi conferido.' : 'Tudo o que foi lido está batendo.'}
      itens={itens.map((s) => ({
        id: s.seguradora,
        titulo: `${s.nome}: ${frase(s)}`,
        texto: motivo(s.motivo),
        acoes: (
          <>
            {acao?.(s)}
            <button type="button" className="conf-botao" onClick={() => onVer(s)}>
              Ver onde <span className="sr-only">em {s.nome}</span>
            </button>
          </>
        ),
      }))} />
  );
}
