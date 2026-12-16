import type { ReactNode } from 'react';
import { Link, useRouter } from '../../router';
import type { EtapaPedido, NomeRobo } from './api';
import { caminhoPipeline } from './robosUtils';

/** Abre o pipeline na etapa e guarda a tela de origem para o "Voltar". */
export function LinkPipeline({
  robo,
  etapa,
  className,
  children,
}: {
  robo: NomeRobo | 'todos';
  etapa: EtapaPedido;
  className?: string;
  children: ReactNode;
}) {
  const { location } = useRouter();
  return (
    <Link
      to={caminhoPipeline(robo, etapa)}
      state={{ from: location.pathname }}
      className={className}
    >
      {children}
    </Link>
  );
}

/** Diz quais robôs não carregaram; os outros seguem na tela. */
export function AvisoFalhaParcial({
  oQue,
  nomes,
  onRecarregar,
}: {
  oQue: string;
  nomes: readonly string[];
  onRecarregar: () => void;
}) {
  if (nomes.length === 0) return null;
  return (
    <div className="alert alert-error" role="alert">
      <span>
        Não foi possível carregar {oQue} de {nomes.join(', ')}.
      </span>
      <button type="button" className="btn btn-secondary" onClick={onRecarregar}>
        Tentar de novo
      </button>
    </div>
  );
}
