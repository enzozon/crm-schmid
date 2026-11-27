export type Papel = 'gestor' | 'administrativo' | 'comercial';

export const PAPEIS_INTERNOS: readonly Papel[] = [
  'gestor',
  'administrativo',
  'comercial',
] as const;

export const PAPEL_LABEL: Record<Papel, string> = {
  gestor: 'Gestor',
  administrativo: 'Administrativo',
  comercial: 'Comercial',
};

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
}

export interface UsuarioItem {
  id: string;
  nome: string;
  email: string;
  papel: Papel;
  ativo: boolean;
  pendente: boolean;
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
  papel: Papel;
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
  papel?: Papel;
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
