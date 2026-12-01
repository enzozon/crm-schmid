import type { components } from './schema';

export type PapelInterno = 'gestor' | 'administrativo' | 'comercial';
export type Papel = PapelInterno | 'corretor';

export const PAPEIS_INTERNOS: readonly PapelInterno[] = [
  'gestor',
  'administrativo',
  'comercial',
] as const;

export const PAPEL_LABEL: Record<Papel, string> = {
  gestor: 'Gestor',
  administrativo: 'Administrativo',
  comercial: 'Comercial',
  corretor: 'Corretor',
};

export function isPapelInterno(papel: Papel | undefined): papel is PapelInterno {
  return papel === 'gestor' || papel === 'administrativo' || papel === 'comercial';
}

export function podeGerirCarteira(papel: Papel | undefined): boolean {
  return papel === 'gestor' || papel === 'administrativo';
}

export type TipoPessoa = components['schemas']['Corretor']['tipo'];

export const TIPO_PESSOA_LABEL: Record<TipoPessoa, string> = {
  pf: 'Pessoa Física',
  pj: 'Pessoa Jurídica',
};

export type EtapaCorretor = components['schemas']['Corretor']['etapa'];

export const ETAPAS_CORRETOR: readonly EtapaCorretor[] = [
  'prospecto',
  'em_contato',
  'negociando',
  'ativo',
  'inativo',
  'encerrado',
  'perdido',
] as const;

export const ETAPA_LABEL: Record<EtapaCorretor, string> = {
  prospecto: 'Prospecto',
  em_contato: 'Em contato',
  negociando: 'Negociando',
  ativo: 'Ativo',
  inativo: 'Inativo',
  encerrado: 'Encerrado',
  perdido: 'Perdido',
};

export const ETAPA_BADGE_CLASS: Record<EtapaCorretor, string> = {
  prospecto: 'badge badge-neutral',
  em_contato: 'badge',
  negociando: 'badge badge-warn',
  ativo: 'badge badge-success',
  inativo: 'badge badge-neutral',
  encerrado: 'badge badge-error',
  perdido: 'badge badge-error',
};

export type TipoInteracao = components['schemas']['Interacao']['tipo'];

export const TIPOS_INTERACAO: readonly TipoInteracao[] = [
  'ligacao',
  'whatsapp',
  'email',
  'reuniao',
  'visita',
  'outro',
] as const;

export const TIPO_INTERACAO_LABEL: Record<TipoInteracao, string> = {
  ligacao: 'Ligação',
  whatsapp: 'WhatsApp',
  email: 'E-mail',
  reuniao: 'Reunião',
  visita: 'Visita',
  outro: 'Outro',
};

export type TipoConta = NonNullable<components['schemas']['DadosBancarios']['tipo_conta']>;

export const TIPOS_CONTA: readonly TipoConta[] = [
  'corrente',
  'poupanca',
  'pagamento',
] as const;

export const TIPO_CONTA_LABEL: Record<TipoConta, string> = {
  corrente: 'Conta corrente',
  poupanca: 'Conta poupança',
  pagamento: 'Conta de pagamento',
};

export type TitularTipo = components['schemas']['DadosBancarios']['titular_tipo'];

export type Responsavel = components['schemas']['Responsavel'];
export type ResponsavelOut = components['schemas']['ResponsavelOut'];
export type UsuarioResumo = components['schemas']['UsuarioResumo'];
export type CorretorResumo = components['schemas']['CorretorResumo'];
export type Corretor = components['schemas']['Corretor'];
export type CorretorCriar = components['schemas']['CorretorCriar'];
export type CorretorEditar = components['schemas']['CorretorEditar'];
export type PaginaCorretores = components['schemas']['PaginaCorretores'];
export type DadosBancarios = components['schemas']['DadosBancarios'];
export type DadosBancariosIn = components['schemas']['DadosBancariosIn'];
export type Interacao = components['schemas']['Interacao'];
export type InteracaoIn = components['schemas']['InteracaoIn'];
export type PaginaInteracoes = components['schemas']['PaginaInteracoes'];

export type EstadoUsuario = 'ativo' | 'pendente' | 'inativo';

export const ESTADO_LABEL: Record<EstadoUsuario, string> = {
  ativo: 'Ativo',
  pendente: 'Pendente',
  inativo: 'Inativo',
};

export interface UsuarioSessao {
  id: string;
  nome: string;
  email: string;
  papel: Papel;
  termo_pendente?: boolean;
}

export interface UsuarioItem {
  id: string;
  nome: string;
  email: string;
  papel: Papel;
  ativo: boolean;
  pendente: boolean;
  corretor_id?: string | null;
  corretor_nome?: string | null;
}

export interface LoginRequest {
  email: string;
  senha: string;
}

export interface ConvitePreviewResponse {
  nome: string;
}

export interface AceitarConviteRequest {
  token: string;
  senha: string;
}

export interface CriarConviteRequest {
  email: string;
  nome: string;
  papel: PapelInterno;
}

export interface CriarConviteCorretorRequest {
  email: string;
  nome: string;
  corretor_id: string;
}

export interface CriarConviteResponse {
  usuario_id: string;
  link: string;
  expira_em: string;
}

export interface LinkConviteResponse {
  link: string;
  expira_em: string;
}

export interface AtualizarUsuarioRequest {
  nome?: string;
  papel?: PapelInterno;
  ativo?: boolean;
}

export function getEstadoUsuario(usuario: Pick<UsuarioItem, 'ativo' | 'pendente'>): EstadoUsuario {
  if (!usuario.ativo) {
    return 'inativo';
  }
  return usuario.pendente ? 'pendente' : 'ativo';
}

export function getIniciais(nome: string): string {
  const partes = nome
    .trim()
    .split(/\s+/)
    .filter((parte) => parte.length > 0);
  const primeira = partes[0]?.[0] ?? '?';
  const ultima = partes.length > 1 ? (partes[partes.length - 1]?.[0] ?? '') : '';
  return `${primeira}${ultima}`.toUpperCase();
}
