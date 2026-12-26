import type { ReactNode } from 'react';
import { Feito } from './Decisoes';
import type { Seguradora } from './textos';

const ROTULO = { atualizar_metas: 'Atualizar as Metas' } as const;

/** O botão que a API ofereceu, ou o que já foi feito com ele. Sem `acao`, nada aparece. */
export function Acao({ s, feito, onAtualizar, larga }: {
  s: Seguradora; feito?: string; onAtualizar: () => void; larga?: boolean;
}): ReactNode {
  if (feito) return <span className="conf-feito" role="status">{Feito}{feito}</span>;
  if (s.acao !== 'atualizar_metas') return null;
  return (
    <button type="button" className="conf-botao conf-botao-principal" data-larga={larga || undefined} onClick={onAtualizar}>
      {ROTULO[s.acao]} <span className="sr-only">com {s.nome}</span>
    </button>
  );
}
