import { Link, useRouter } from '../../router';
import { IconCheck, IconList } from '../Icons';

export function BaseCorretoresSubnav() {
  const { location } = useRouter();
  const path = location.pathname;
  const isLista = path === '/base-corretores' || path === '/base-corretores/';
  const isRevisao =
    path === '/base-corretores/revisao' || path === '/base-corretores/revisao/';

  return (
    <div className="producao-subnav">
      <nav className="producao-subnav-links" aria-label="Navegação da Base de Corretores">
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
      </nav>
    </div>
  );
}
