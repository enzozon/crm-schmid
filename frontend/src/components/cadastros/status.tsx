import type { StatusPar } from '../../pages/cadastros/api';
import { useAuth } from '../../auth/AuthContext';
import { Link, useRouter } from '../../router';
import { IconBarChart, IconDashboard, IconList, IconShield, IconTag } from '../Icons';
import { SubnavLinks } from '../SubnavLinks';

export const STATUS_ORDEM: readonly StatusPar[] = [
  'pendente',
  'solicitado',
  'documentacao_incompleta',
  'em_analise',
  'pronto_para_envio',
  'enviado',
  'envio_indeterminado',
  'concluido',
  'recusado',
  'cancelado',
];

export const STATUS_LABEL: Record<StatusPar, string> = {
  pendente: 'Pendente',
  solicitado: 'Solicitado',
  documentacao_incompleta: 'Documentação incompleta',
  em_analise: 'Em análise',
  pronto_para_envio: 'Pronto para envio',
  enviado: 'Enviado',
  envio_indeterminado: 'Envio indeterminado',
  concluido: 'Concluído',
  recusado: 'Recusado',
  cancelado: 'Cancelado',
};

const STATUS_BADGE: Record<StatusPar, string> = {
  pendente: 'badge badge-neutral',
  solicitado: 'badge badge-neutral',
  documentacao_incompleta: 'badge badge-warn',
  em_analise: 'badge',
  pronto_para_envio: 'badge',
  enviado: 'badge',
  envio_indeterminado: 'badge badge-warn',
  concluido: 'badge badge-success',
  recusado: 'badge badge-error',
  cancelado: 'badge badge-neutral',
};

// Espelha cadastro_mudar_status (migrações 0017–0045); enviado e envio_indeterminado são do robô
// (enviado também à mão para seguradora sem robô: use `transicoes`).
export const TRANSICOES: Record<StatusPar, readonly StatusPar[]> = {
  pendente: ['documentacao_incompleta', 'em_analise', 'cancelado'],
  solicitado: ['documentacao_incompleta', 'em_analise', 'cancelado', 'concluido'],
  documentacao_incompleta: ['em_analise', 'cancelado'],
  em_analise: ['documentacao_incompleta', 'pronto_para_envio', 'recusado', 'cancelado'],
  pronto_para_envio: ['em_analise', 'cancelado'],
  enviado: ['concluido', 'recusado'],
  envio_indeterminado: ['pronto_para_envio'],
  concluido: [],
  recusado: [],
  cancelado: [],
};

// shortcut: lista fixa como em cadastro_disparar_robo (0029/0045); com o 2º robô, vir da API.
export const SEGURADORAS_COM_ROBO: ReadonlySet<string> = new Set(['excelsior']);

/** Transições do par; enviado por fora conclui direto; sem robô, a equipe marca "Enviado". */
export function transicoes(par: {
  status: StatusPar;
  seguradora: string;
  enviado_por_fora_em?: string | null;
  trava?: string | null;
}): readonly StatusPar[] {
  const base = TRANSICOES[par.status];
  if (par.status === 'em_analise' && (par.enviado_por_fora_em || par.trava === 'enviado_por_fora')) {
    return [...base.filter((s) => s !== 'pronto_para_envio'), 'concluido'];
  }
  return par.status === 'pronto_para_envio' && !SEGURADORAS_COM_ROBO.has(par.seguradora)
    ? [...base, 'enviado']
    : base;
}

/** Reconciliação do envio indeterminado e envio manual (sem robô) exigem registrar o que foi visto. */
export function exigeObservacao(de: StatusPar, para?: StatusPar | ''): boolean {
  return de === 'envio_indeterminado' || (de === 'pronto_para_envio' && para === 'enviado');
}

export function StatusBadge({ status, label = STATUS_LABEL[status] }: { status: StatusPar; label?: string }) {
  return (
    <span className={STATUS_BADGE[status]}>
      <span className="badge-dot" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}

export function DuplicadoBadge() {
  return (
    <span className="badge badge-warn" title="Reenvio para um CNPJ com pedido ativo">
      Duplicado — revisar
    </span>
  );
}

export function CadastrosSubnav() {
  const { location } = useRouter();
  const path = location.pathname.replace(/\/+$/, '');
  const isConfig = path === '/cadastros/configuracao';
  // spec 020 e #109: as abas Funil e Robô são só de gestor e administrativo (comercial recebe 403 na URL direta)
  const { user } = useAuth();
  const verFunil = user?.papel === 'gestor' || user?.papel === 'administrativo';

  return (
    <div className="producao-subnav">
      <SubnavLinks ariaLabel="Navegação de Cadastros">
        <Link
          to="/cadastros"
          className="producao-subnav-link"
          aria-current={path === '/cadastros' || path === '/cadastros/acompanhamento' ? 'page' : undefined}
        >
          {IconDashboard}
          <span>Acompanhamento</span>
        </Link>
        {verFunil && (
          <Link
            to="/cadastros/funil"
            className="producao-subnav-link"
            aria-current={path === '/cadastros/funil' ? 'page' : undefined}
          >
            {IconBarChart}
            <span>Funil</span>
          </Link>
        )}
        {verFunil && (
          <Link
            to="/cadastros/robo"
            className="producao-subnav-link"
            aria-current={path === '/cadastros/robo' ? 'page' : undefined}
          >
            {IconShield}
            <span>Robô</span>
          </Link>
        )}
        <Link
          to="/cadastros/pedidos"
          className="producao-subnav-link"
          aria-current={path === '/cadastros/pedidos' ? 'page' : undefined}
        >
          {IconList}
          <span>Pedidos recebidos</span>
        </Link>
        <Link
          to="/cadastros/configuracao"
          className="producao-subnav-link"
          aria-current={isConfig ? 'page' : undefined}
        >
          {IconTag}
          <span>Configuração</span>
        </Link>
      </SubnavLinks>
    </div>
  );
}
