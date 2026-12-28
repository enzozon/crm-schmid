import type { ReactNode } from 'react';
import { Feito } from '../../comum/Decisoes';
import type { Seguradora } from './textos';

const ROTULO = { atualizar_metas: 'Atualizar as Metas', ler_portal: 'Ler o portal de novo' } as const;

/** O que já foi feito, ou o que falhou, com o botão de cada seguradora. */
export interface Andamento {
  pedindo?: boolean;
  feito?: string;
  erro?: string;
}

/** O botão que a API ofereceu, ou o que já foi feito com ele. Sem `acao`, nada aparece. */
export function Acao({ s, andamento = {}, onAgir, larga }: {
  s: Seguradora; andamento?: Andamento; onAgir: () => void; larga?: boolean;
}): ReactNode {
  if (andamento.feito) return <span className="conf-feito" role="status">{Feito}{andamento.feito}</span>;
  if (!s.acao) return null;
  return (
    <>
      <button type="button" className="conf-botao conf-botao-principal" data-larga={larga || undefined}
        disabled={andamento.pedindo} onClick={onAgir}>
        {andamento.pedindo ? 'Pedindo a leitura…' : ROTULO[s.acao]} <span className="sr-only">com {s.nome}</span>
      </button>
      {andamento.erro ? <span className="conf-acao-erro" role="alert">{andamento.erro}</span> : null}
    </>
  );
}
