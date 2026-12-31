import type { ReactNode } from 'react';
import { useAuth } from '../../auth/AuthContext';
import { Link, useRouter } from '../../router';
import { podeGerenciarRamosInternos, podeImportarProducao } from '../../utils/producaoFormat';
import { formatarData } from '../../utils/documentos';
import { SubnavLinks } from '../SubnavLinks';
import {
  IconBarChart,
  IconCompare,
  IconHistory,
  IconLink,
  IconSettings,
  IconTag,
  IconTarget,
  IconTrendingUp,
  IconUpload,
  IconUsers,
} from '../Icons';

interface ProducaoSubnavProps {
  atualizadoAte?: string | null;
  /** Só na Justos: mostra a aba Configurar. */
  editorJustos?: boolean;
  /** Só na Justos: controle à direita das abas. */
  acaoJustos?: ReactNode;
}

export function ProducaoSubnav({ atualizadoAte, editorJustos, acaoJustos }: ProducaoSubnavProps) {
  const { user } = useAuth();
  const { location } = useRouter();
  const canImport = podeImportarProducao(user?.papel);
  const canManageRamos = podeGerenciarRamosInternos(user?.papel);
  const isGestor = user?.papel === 'gestor';

  const path = location.pathname;
  const justos = /^\/producao\/justos(?:\/(analise|configurar|corretoras))?\/?$/.exec(path)
    ?? /^\/producao\/justos\/(corretoras)\/[^/]+\/?$/.exec(path);

  if (justos) {
    const aba = justos[1];
    return (
      <>
        <div className="p1-seg-header">
          <div className="p1-seg-title-wrap">
            <span className="seg-logo-plate seg-logo-plate-sm">
              <img src="/seguradoras/justos.svg" alt="Justos" />
            </span>
            <div>
              <h1 className="p1-seg-brand-title">Produção · Justos</h1>
              <p className="p1-seg-brand-desc">
                Prêmio cheio na emissão das apólices, contado uma única vez.
              </p>
            </div>
          </div>
          <div className="p1-seg-actions">
            <Link to="/producao" className="btn btn-secondary btn-sm">
              ← Trocar seguradora
            </Link>
            <Link to="/producao/bradesco" className="btn btn-secondary btn-sm">
              Ir para Bradesco
            </Link>
          </div>
        </div>
        <div className="producao-subnav just-subnav">
          <SubnavLinks ariaLabel="Navegação da Justos">
            <Link
              to="/producao/justos"
              className="producao-subnav-link"
              aria-current={aba === undefined ? 'page' : undefined}
            >
              {IconBarChart}
              <span>Visão geral</span>
            </Link>
            <Link
              to="/producao/justos/analise"
              className="producao-subnav-link"
              aria-current={aba === 'analise' ? 'page' : undefined}
            >
              {IconTrendingUp}
              <span>Análise</span>
            </Link>
            <Link
              to="/producao/justos/corretoras"
              className="producao-subnav-link"
              aria-current={aba === 'corretoras' ? 'page' : undefined}
            >
              {IconUsers}
              <span>Corretoras</span>
            </Link>
            {editorJustos ? (
              <Link
                to="/producao/justos/configurar"
                className="producao-subnav-link"
                aria-current={aba === 'configurar' ? 'page' : undefined}
              >
                {IconSettings}
                <span>Configurar</span>
              </Link>
            ) : null}
          </SubnavLinks>
          {acaoJustos}
        </div>
      </>
    );
  }

  const semAbas = /^\/producao\/(youse|suhai|ezze)\/?$/.exec(path)?.[1];
  if (semAbas) {
    const navLabel =
      semAbas === 'suhai'
        ? 'Navegação da Suhai'
        : semAbas === 'ezze'
          ? 'Navegação da Ezze'
          : 'Navegação da Youse';
    return (
      <div className="producao-subnav">
        <SubnavLinks ariaLabel={navLabel}>
          <Link to="/producao" className="producao-subnav-link">
            ← Trocar seguradora
          </Link>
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

  const isVisao = path === '/producao/bradesco' || path === '/producao/bradesco/';
  const isFontes =
    path === '/producao/bradesco/fontes' || path === '/producao/bradesco/fontes/';
  const isCorretoras =
    path === '/producao/bradesco/corretoras' ||
    path === '/producao/bradesco/corretoras/' ||
    path.startsWith('/producao/bradesco/corretoras/');
  const isRegioes =
    path === '/producao/bradesco/regioes' || path === '/producao/bradesco/regioes/';
  const isComparativo =
    path === '/producao/bradesco/comparativo' || path === '/producao/bradesco/comparativo/';
  const isImportar =
    path === '/producao/bradesco/importar' || path === '/producao/bradesco/importar/';
  const isHistorico =
    path === '/producao/bradesco/historico' || path === '/producao/bradesco/historico/';
  const isNaoVinculados =
    path === '/producao/bradesco/nao-vinculados' || path === '/producao/bradesco/nao-vinculados/';
  const isRamosInternos =
    path === '/producao/bradesco/ramos-internos' || path === '/producao/bradesco/ramos-internos/';

  const bradescoDesc =
    user?.papel === 'comercial'
      ? 'Realizado da sua carteira no Power BI e no Mapa de Produção.'
      : 'Realizado do grupo no Power BI e no Mapa de Produção.';

  return (
    <>
      <div className="p1-seg-header">
        <div className="p1-seg-title-wrap">
          <span className="seg-logo-plate seg-logo-plate-sm">
            <img src="/seguradoras/bradesco.svg" alt="Bradesco" />
          </span>
          <div>
            <p className="p1-seg-brand-title">Produção · Bradesco</p>
            <p className="p1-seg-brand-desc">{bradescoDesc}</p>
          </div>
        </div>
        <div className="p1-seg-actions">
          <Link to="/producao" className="btn btn-secondary btn-sm">
            ← Trocar seguradora
          </Link>
          <Link to="/producao/justos" className="btn btn-secondary btn-sm">
            Ir para Justos
          </Link>
        </div>
      </div>

      <div className="producao-subnav">
        <SubnavLinks ariaLabel="Navegação do Bradesco">
          <Link
            to="/producao/bradesco"
            className="producao-subnav-link"
            aria-current={isVisao ? 'page' : undefined}
          >
            {IconBarChart}
            <span>Visão geral</span>
          </Link>
          {isGestor ? (
            <Link
              to="/producao/bradesco/fontes"
              className="producao-subnav-link"
              aria-current={isFontes ? 'page' : undefined}
            >
              {IconCompare}
              <span>Fontes</span>
            </Link>
          ) : null}
          <Link
            to="/producao/bradesco/corretoras"
            className="producao-subnav-link"
            aria-current={isCorretoras ? 'page' : undefined}
          >
            {IconUsers}
            <span>Corretoras</span>
          </Link>
          {user && user.papel !== 'corretor' ? (
            <Link
              to="/producao/bradesco/regioes"
              className="producao-subnav-link"
              aria-current={isRegioes ? 'page' : undefined}
            >
              {IconTarget}
              <span>Regiões</span>
            </Link>
          ) : null}
          <Link
            to="/producao/bradesco/comparativo"
            className="producao-subnav-link"
            aria-current={isComparativo ? 'page' : undefined}
          >
            {IconTrendingUp}
            <span>Comparativo 2025×2026</span>
          </Link>
          {canImport ? (
            <>
              <Link
                to="/producao/bradesco/importar"
                className="producao-subnav-link"
                aria-current={isImportar ? 'page' : undefined}
              >
                {IconUpload}
                <span>Importar</span>
              </Link>
              <Link
                to="/producao/bradesco/historico"
                className="producao-subnav-link"
                aria-current={isHistorico ? 'page' : undefined}
              >
                {IconHistory}
                <span>Histórico</span>
              </Link>
              <Link
                to="/producao/bradesco/nao-vinculados"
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
              to="/producao/bradesco/ramos-internos"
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
    </>
  );
}
