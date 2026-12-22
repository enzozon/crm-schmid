import { useAuth } from '../../auth/AuthContext';
import { Link, useRouter } from '../../router';
import { podeGerenciarRamosInternos, podeImportarProducao } from '../../utils/producaoFormat';
import { formatarData } from '../../utils/documentos';
import { SubnavLinks } from '../SubnavLinks';
import {
  IconBarChart,
  IconHistory,
  IconLink,
  IconTag,
  IconTarget,
  IconTrendingUp,
  IconUpload,
  IconUsers,
} from '../Icons';

interface ProducaoSubnavProps {
  atualizadoAte?: string | null;
}

export function ProducaoSubnav({ atualizadoAte }: ProducaoSubnavProps) {
  const { user } = useAuth();
  const { location } = useRouter();
  const canImport = podeImportarProducao(user?.papel);
  const canManageRamos = podeGerenciarRamosInternos(user?.papel);

  const path = location.pathname;
  const isVisao = path === '/producao' || path === '/producao/';
  const isCorretoras =
    path === '/producao/corretoras' ||
    path === '/producao/corretoras/' ||
    path.startsWith('/producao/corretoras/');
  const isRegioes = path === '/producao/regioes' || path === '/producao/regioes/';
  const isComparativo = path === '/producao/comparativo' || path === '/producao/comparativo/';
  const isImportar = path === '/producao/importar' || path === '/producao/importar/';
  const isHistorico = path === '/producao/historico' || path === '/producao/historico/';
  const isNaoVinculados =
    path === '/producao/nao-vinculados' || path === '/producao/nao-vinculados/';
  const isRamosInternos =
    path === '/producao/ramos-internos' || path === '/producao/ramos-internos/';

  return (
    <div className="producao-subnav">
      <SubnavLinks ariaLabel="Navegação da Produção">
        <Link
          to="/producao"
          className="producao-subnav-link"
          aria-current={isVisao ? 'page' : undefined}
        >
          {IconBarChart}
          <span>Visão geral</span>
        </Link>
        <Link
          to="/producao/corretoras"
          className="producao-subnav-link"
          aria-current={isCorretoras ? 'page' : undefined}
        >
          {IconUsers}
          <span>Corretoras</span>
        </Link>
        {user && user.papel !== 'corretor' ? (
          <Link
            to="/producao/regioes"
            className="producao-subnav-link"
            aria-current={isRegioes ? 'page' : undefined}
          >
            {IconTarget}
            <span>Regiões</span>
          </Link>
        ) : null}
        <Link
          to="/producao/comparativo"
          className="producao-subnav-link"
          aria-current={isComparativo ? 'page' : undefined}
        >
          {IconTrendingUp}
          <span>Comparativo 2025×2026</span>
        </Link>
        <Link to="/producao/justos" className="producao-subnav-link" aria-current={path === "/producao/justos" ? "page" : undefined}>Justos</Link>
        {canImport && (
          <Link
            to="/producao/mapfre"
            className="producao-subnav-link"
            aria-current={path === '/producao/mapfre' ? 'page' : undefined}
          >
            MAPFRE
          </Link>
        )}
        {canImport ? (
          <>
            <Link
              to="/producao/importar"
              className="producao-subnav-link"
              aria-current={isImportar ? 'page' : undefined}
            >
              {IconUpload}
              <span>Importar</span>
            </Link>
            <Link
              to="/producao/historico"
              className="producao-subnav-link"
              aria-current={isHistorico ? 'page' : undefined}
            >
              {IconHistory}
              <span>Histórico</span>
            </Link>
            <Link
              to="/producao/nao-vinculados"
              className="producao-subnav-link"
              aria-current={isNaoVinculados ? 'page' : undefined}
            >
              {IconLink}
              <span>Não vinculados</span>
            </Link>
          </>
        ) : null}
        {canManageRamos ? (
          <Link
            to="/producao/ramos-internos"
            className="producao-subnav-link"
            aria-current={isRamosInternos ? 'page' : undefined}
          >
            {IconTag}
            <span>Ramos internos</span>
          </Link>
        ) : null}
      </SubnavLinks>

      {atualizadoAte !== undefined ? (
        <div className="producao-freshness" aria-live="polite">
          <span
            className={atualizadoAte ? 'producao-freshness-dot ok' : 'producao-freshness-dot'}
            aria-hidden="true"
          />
          <span>
            {atualizadoAte
              ? `Atualizado até ${formatarData(atualizadoAte)}`
              : 'Sem dados importados'}
          </span>
        </div>
      ) : null}
    </div>
  );
}
