import { Link } from '../../router';
import { IconAlert, IconUpload } from '../Icons';

export function ProducaoSkeleton({ label = 'Carregando produção…' }: { label?: string }) {
  return (
    <div className="skeleton-stack" role="status" aria-live="polite" aria-label={label}>
      <span className="sr-only">{label}</span>
      <div className="skeleton-block" style={{ height: '92px' }} />
      <div className="skeleton-kpis">
        <div className="skeleton-block" style={{ height: '96px' }} />
        <div className="skeleton-block" style={{ height: '96px' }} />
        <div className="skeleton-block" style={{ height: '96px' }} />
        <div className="skeleton-block" style={{ height: '96px' }} />
        <div className="skeleton-block" style={{ height: '96px' }} />
      </div>
      <div className="skeleton-block" style={{ height: '280px' }} />
    </div>
  );
}

export function ProducaoErro({
  mensagem,
  onRetry,
}: {
  mensagem: string;
  onRetry: () => void;
}) {
  return (
    <div className="alert alert-error" role="alert" style={{ marginBottom: '16px' }}>
      {IconAlert}
      <span style={{ flex: 1 }}>{mensagem}</span>
      <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
        Tentar novamente
      </button>
    </div>
  );
}

export function ProducaoVazio({
  titulo,
  descricao,
  mostrarCtaImportar,
  acaoExtra,
}: {
  titulo: string;
  descricao: string;
  mostrarCtaImportar?: boolean;
  acaoExtra?: { label: string; onClick: () => void };
}) {
  return (
    <section className="surface-card empty-state" aria-label={titulo}>
      <h2 className="empty-title">{titulo}</h2>
      <p className="empty-desc">{descricao}</p>
      <div className="row-actions">
        {acaoExtra ? (
          <button type="button" className="btn btn-secondary" onClick={acaoExtra.onClick}>
            {acaoExtra.label}
          </button>
        ) : null}
        {mostrarCtaImportar ? (
          <Link to="/producao/bradesco/importar" className="btn btn-primary">
            {IconUpload}
            <span>Importar arquivos</span>
          </Link>
        ) : null}
      </div>
    </section>
  );
}

export function ProducaoAcessoRestrito({
  mensagem = 'Esta área está disponível apenas para perfis gestor e administrativo.',
}: {
  mensagem?: string;
} = {}) {
  return (
    <section className="surface-card empty-state" aria-labelledby="acesso-restrito-heading">
      <h1 id="acesso-restrito-heading" className="empty-title">
        Acesso restrito
      </h1>
      <p className="empty-desc">{mensagem}</p>
      <Link to="/producao/bradesco" className="btn btn-secondary">
        Voltar para Visão geral
      </Link>
    </section>
  );
}
