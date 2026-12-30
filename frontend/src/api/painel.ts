import { apiFetch } from './client';
import type { Papel } from './types';

/**
 * Tipos e chamadas do Painel e da Auditoria do gestor (spec 015 — #74).
 * Escritos manualmente conforme o contrato da spec 015 até a regeneração do OpenAPI (`pnpm gen:api`).
 */

export type DiasPainel = 7 | 30;

export const AUDITORIA_DIAS_PADRAO = 30;
// Dias corridos com início e fim incluídos; a API leva o fim ao último instante do dia.
export const AUDITORIA_MAX_DIAS = 366;

export interface PainelResumo {
  acessos: number;
  usuarios_ativos: number;
  convites_pendentes: number;
  convites_criados: number;
  eventos_seguranca: number;
}

export interface PainelAcessosDia {
  dia: string;
  acessos: number;
}

export interface PainelUltimoAcessoItem {
  usuario_id: string;
  email: string;
  nome: string;
  papel: Papel;
  ultimo_acesso_em: string | null;
}

export interface AuditoriaItem {
  em: string;
  evento: string;
  ator_usuario_id: string | null;
  ator_email_mascarado: string | null;
  usuario_id: string | null;
  email_mascarado: string | null;
  ip_truncado: string | null;
}

export interface PaginaAuditoria {
  itens: AuditoriaItem[];
  pagina: number;
  tem_proxima: boolean;
}

export interface ListAuditoriaParams {
  de?: string;
  ate?: string;
  evento?: string;
  usuarioId?: string;
  pagina?: number;
}

export interface AberturaPottencialItem {
  id: number;
  em: string;
  usuario_id: string | null;
  usuario_nome: string | null;
  pedido_id: string | null;
  razao_social: string | null;
}

export interface PaginaAberturasPottencial {
  itens: AberturaPottencialItem[];
  pagina: number;
  tem_proxima: boolean;
}

export interface ListAberturasPottencialParams {
  de?: string;
  ate?: string;
  usuarioId?: string;
  pagina?: number;
}

export const EVENTOS_AUDITORIA = [
  'login_ok',
  'logout',
  'convite_criado',
  'convite_criado:gestor',
  'convite_aceito',
  'convite_reemitido',
  'acesso_redefinido',
  'papel_alterado',
  'ativado',
  'desativado',
  'acesso_revogado',
  'mfa_cadastrado',
  'mfa_trocado',
  'mfa_troca_iniciada',
  'mfa_ok',
  'mfa_adiado',
  'mfa_falha',
  'mfa_bloqueio',
  'mfa_recuperacao_usada',
  'mfa_resetado',
  'mfa_reset_feito',
  'mfa_reset_operacional',
  'mfa_politica_alterada',
  'login_falha',
  'senha_falha',
  'senha_trocada',
] as const;

export type EventoAuditoria = (typeof EVENTOS_AUDITORIA)[number];

export const EVENTO_AUDITORIA_LABEL: Record<EventoAuditoria, string> = {
  login_ok: 'Login realizado',
  logout: 'Saída',
  convite_criado: 'Convite criado',
  'convite_criado:gestor': 'Convite de corretor criado',
  convite_aceito: 'Convite aceito',
  convite_reemitido: 'Convite reemitido',
  acesso_redefinido: 'Acesso redefinido',
  papel_alterado: 'Papel alterado',
  ativado: 'Usuário ativado',
  desativado: 'Usuário desativado',
  acesso_revogado: 'Acesso revogado',
  mfa_cadastrado: '2FA cadastrado',
  mfa_trocado: '2FA trocado',
  mfa_troca_iniciada: 'Troca de 2FA iniciada',
  mfa_ok: '2FA verificado',
  mfa_adiado: '2FA adiado',
  mfa_falha: 'Falha de 2FA',
  mfa_bloqueio: 'Bloqueio de 2FA',
  mfa_recuperacao_usada: 'Recuperação de 2FA usada',
  mfa_resetado: '2FA redefinido',
  mfa_reset_feito: 'Redefinição de 2FA executada',
  mfa_reset_operacional: 'Redefinição operacional de 2FA',
  mfa_politica_alterada: 'Política de 2FA alterada',
  login_falha: 'Senha errada na entrada',
  senha_falha: 'Senha atual errada',
  senha_trocada: 'Senha trocada pelo usuário',
};

export const EVENTOS_SEGURANCA: ReadonlySet<string> = new Set([
  'mfa_falha',
  'mfa_bloqueio',
  'acesso_revogado',
  'papel_alterado',
  'mfa_reset_operacional',
  'mfa_politica_alterada',
  'login_falha',
  'senha_falha',
]);

export function getEventoAuditoriaLabel(evento: string): string {
  if (Object.hasOwn(EVENTO_AUDITORIA_LABEL, evento)) {
    return EVENTO_AUDITORIA_LABEL[evento as EventoAuditoria];
  }
  return evento;
}

export function isEventoSeguranca(evento: string): boolean {
  return EVENTOS_SEGURANCA.has(evento);
}

async function parseJson<T>(response: Response): Promise<T> {
  return (await response.json()) as T;
}

export async function getPainelResumo(
  dias: DiasPainel = 30,
  signal?: AbortSignal,
): Promise<PainelResumo> {
  const response = await apiFetch(`/painel/resumo?dias=${dias}`, { method: 'GET', signal });
  return parseJson<PainelResumo>(response);
}

export async function getPainelAcessosPorDia(
  dias: DiasPainel = 30,
  signal?: AbortSignal,
): Promise<PainelAcessosDia[]> {
  const response = await apiFetch(`/painel/acessos-por-dia?dias=${dias}`, {
    method: 'GET',
    signal,
  });
  return parseJson<PainelAcessosDia[]>(response);
}

export async function getPainelUltimoAcesso(
  signal?: AbortSignal,
): Promise<PainelUltimoAcessoItem[]> {
  const response = await apiFetch('/painel/ultimo-acesso', { method: 'GET', signal });
  return parseJson<PainelUltimoAcessoItem[]>(response);
}

function buildAuditoriaQuery(
  params: {
    de?: string;
    ate?: string;
    evento?: string;
    usuarioId?: string;
    pagina?: number;
  },
): string {
  const query = new URLSearchParams();
  if (params.de) {
    query.set('de', params.de);
  }
  if (params.ate) {
    query.set('ate', params.ate);
  }
  if (params.evento) {
    query.set('evento', params.evento);
  }
  if (params.usuarioId) {
    query.set('usuario_id', params.usuarioId);
  }
  if (params.pagina !== undefined) {
    query.set('pagina', String(params.pagina));
  }

  const qs = query.toString();
  return qs ? `?${qs}` : '';
}

export async function listAuditoria(
  params: ListAuditoriaParams = {},
  signal?: AbortSignal,
): Promise<PaginaAuditoria> {
  const response = await apiFetch(`/auditoria${buildAuditoriaQuery(params)}`, {
    method: 'GET',
    signal,
  });
  return parseJson<PaginaAuditoria>(response);
}

export async function listAberturasPottencial(
  params: ListAberturasPottencialParams = {},
  signal?: AbortSignal,
): Promise<PaginaAberturasPottencial> {
  const response = await apiFetch(`/auditoria/pottencial${buildAuditoriaQuery(params)}`, {
    method: 'GET',
    signal,
  });
  return parseJson<PaginaAberturasPottencial>(response);
}
