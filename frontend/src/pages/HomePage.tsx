import { useEffect, useState } from 'react';
import { getHealth } from '../api/client';
import { PAPEL_LABEL } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { IconAlert } from '../components/Icons';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { useInativacoesPendentes } from '../hooks/useInativacoesPendentes';
import { useLembreteJustos } from '../hooks/useLembreteJustos';
import { Link } from '../router';

type ApiStatus = 'loading' | 'ok' | 'error';

const STATUS_LABEL: Record<ApiStatus, string> = {
  loading: 'Verificando…',
  ok: 'API: ok',
  error: 'API indisponível',
};

const STATUS_BADGE_CLASS: Record<ApiStatus, string> = {
  loading: 'badge badge-neutral',
  ok: 'badge badge-success',
  error: 'badge badge-error',
};

export function HomePage() {
  useDocumentTitle('Início');

  const { user } = useAuth();
  const [apiStatus, setApiStatus] = useState<ApiStatus>('loading');
  const inativacoesPendentes = useInativacoesPendentes();
  const justosPendentes = useLembreteJustos();

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    getHealth(controller.signal)
      .then((health) => {
        if (!active) return;
        setApiStatus(health.status === 'ok' ? 'ok' : 'error');
      })
      .catch(() => {
        if (!active) return;
        setApiStatus('error');
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, []);

  if (!user) {
    return null;
  }

  return (
    <AppShell sectionTitle="Início">
      <section className="hero-banner" aria-labelledby="home-heading">
        <div className="hero-inner">
          <div>
            <div className="hero-eyebrow">
              <span className="hero-eyebrow-dot" aria-hidden="true" />
              <span>Schmid Corretora · {PAPEL_LABEL[user.papel]}</span>
            </div>
            <h1 id="home-heading" className="hero-title">
              Olá, {user.nome}
            </h1>
            <p className="hero-subtitle">
              Bem-vindo ao CRM Schmid. Use a navegação lateral para acessar os módulos
              liberados para o seu perfil.
            </p>
          </div>
        </div>
      </section>

      {inativacoesPendentes > 0 ? (
        <div
          className="alert alert-warn"
          role="status"
          style={{ marginBottom: '18px', alignItems: 'center' }}
        >
          {IconAlert}
          <span style={{ flex: 1, minWidth: 0 }}>
            {inativacoesPendentes}{' '}
            {inativacoesPendentes === 1 ? 'corretora' : 'corretoras'} com situação irregular na
            Receita para conferir
          </span>
          <Link to="/base-corretores/inativacoes" className="btn btn-secondary btn-sm">
            Conferir
          </Link>
        </div>
      ) : null}

      {justosPendentes > 0 ? (
        <div
          className="alert alert-warn"
          role="status"
          style={{ marginBottom: '18px', alignItems: 'center' }}
        >
          {IconAlert}
          <span style={{ flex: 1, minWidth: 0 }}>
            O mês está acabando e a produção da Justos ainda não foi publicada nas Metas
          </span>
          <Link to="/producao/justos" className="btn btn-secondary btn-sm">
            Abrir a Justos
          </Link>
        </div>
      ) : null}

      <div className="home-cards">
        <section className="surface-card" aria-labelledby="atalho-carteira-titulo">
          <h2 id="atalho-carteira-titulo" className="surface-card-title">
            Carteira de corretores
          </h2>
          <p className="surface-card-desc">
            Acompanhe corretores parceiros, etapas do pipeline, interações e dados cadastrais.
          </p>
          <div>
            <Link to="/corretores" className="btn btn-primary btn-sm">
              Abrir carteira
            </Link>
          </div>
        </section>

        <section className="surface-card" aria-labelledby="atalho-producao-titulo">
          <h2 id="atalho-producao-titulo" className="surface-card-title">
            Produção
          </h2>
          <p className="surface-card-desc">
            Escolha a seguradora (Bradesco ou Justos) para consultar realizado, metas e
            indicadores de produção.
          </p>
          <div>
            <Link to="/producao" className="btn btn-primary btn-sm">
              Abrir produção
            </Link>
          </div>
        </section>

        {user.papel === 'gestor' ? (
          <section className="surface-card" aria-labelledby="atalho-usuarios-titulo">
            <h2 id="atalho-usuarios-titulo" className="surface-card-title">
              Gestão de usuários
            </h2>
            <p className="surface-card-desc">
              Convide novos integrantes, reemita links pendentes, redefina acessos e
              ajuste papéis da equipe interna.
            </p>
            <div>
              <Link to="/usuarios" className="btn btn-primary btn-sm">
                Abrir usuários
              </Link>
            </div>
          </section>
        ) : null}

        <section className="surface-card" aria-labelledby="status-api-titulo">
          <h2 id="status-api-titulo" className="surface-card-title">
            Status da integração
          </h2>
          <p className="surface-card-desc">
            Conectividade atual com o serviço interno do CRM.
          </p>
          <div>
            <span
              role="status"
              aria-live="polite"
              className={STATUS_BADGE_CLASS[apiStatus]}
            >
              <span className="badge-dot" aria-hidden="true" />
              <span>{STATUS_LABEL[apiStatus]}</span>
            </span>
          </div>
        </section>
      </div>
    </AppShell>
  );
}
