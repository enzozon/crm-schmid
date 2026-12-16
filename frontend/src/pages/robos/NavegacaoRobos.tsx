import type { ReactNode } from 'react';
import { Link, useRouter } from '../../router';
import type { EtapaPedido, NomeRobo } from './api';
import { caminhoPipeline } from './robosUtils';

/** Abre o pipeline na etapa e guarda a tela de origem para o "Voltar". */
export function LinkPipeline({
  robo,
  etapa,
  className,
  rotulo,
  children,
}: {
  robo: NomeRobo | 'todos';
  etapa: EtapaPedido;
  className?: string;
  rotulo?: string;
  children: ReactNode;
}) {
  const { location } = useRouter();
  return (
    <Link
      to={caminhoPipeline(robo, etapa)}
      state={{ from: location.pathname }}
      className={className}
      aria-label={rotulo}
    >
      {children}
    </Link>
  );
}

/** Troca entre as duas visões da mesma leitura. */
export function AlternadorVisao() {
  const { location } = useRouter();
  const noEstudio = location.pathname.startsWith('/robos/estudio');
  return (
    <nav className="visao-robos" aria-label="Visão dos robôs">
      <Link to="/robos" aria-current={noEstudio ? undefined : 'page'}>
        Painel
      </Link>
      <Link to="/robos/estudio" aria-current={noEstudio ? 'page' : undefined}>
        Estúdio 3D
      </Link>
    </nav>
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
