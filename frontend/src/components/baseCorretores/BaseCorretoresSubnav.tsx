import { useInativacoesPendentes } from '../../hooks/useInativacoesPendentes';
import { Link, useRouter } from '../../router';
import { IconBriefcase, IconCheck, IconList } from '../Icons';
import { SubnavLinks } from '../SubnavLinks';

export function BaseCorretoresSubnav() {
  const { location } = useRouter();
  const pendentes = useInativacoesPendentes();
  const path = location.pathname;
  const isLista = path === '/base-corretores' || path === '/base-corretores/';
  const isRevisao =
    path === '/base-corretores/revisao' || path === '/base-corretores/revisao/';

  const isInativacoes = path.replace(/\/$/, '') === '/base-corretores/inativacoes';

  return (
    <div className="producao-subnav">
      <SubnavLinks ariaLabel="Navegação da Base de Corretores">
        <Link
          to="/base-corretores"
          className="producao-subnav-link"
          aria-current={isLista ? 'page' : undefined}
        >
          {IconList}
          <span>Base de Corretores</span>
        </Link>
        <Link
          to="/base-corretores/revisao"
          className="producao-subnav-link"
          aria-current={isRevisao ? 'page' : undefined}
        >
          {IconCheck}
          <span>Fila de revisão</span>
        </Link>
        <Link
          to="/base-corretores/inativacoes"
          className="producao-subnav-link"
          aria-current={isInativacoes ? 'page' : undefined}
          aria-label={
            pendentes > 0
              ? `Inativações, ${pendentes} ${pendentes === 1 ? 'pendente' : 'pendentes'}`
              : undefined
          }
        >
          {IconBriefcase}
          <span>Inativações</span>
          {pendentes > 0 ? (
            <span className="nav-contador tabular" aria-hidden="true">
              {pendentes}
            </span>
          ) : null}
        </Link>
      </SubnavLinks>
    </div>
  );
}
