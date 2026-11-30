import type { TipoPessoa } from '../api/types';

export const UFS_BR: readonly string[] = [
  'AC',
  'AL',
  'AP',
  'AM',
  'BA',
  'CE',
  'DF',
  'ES',
  'GO',
  'MA',
  'MT',
  'MS',
  'MG',
  'PA',
  'PB',
  'PR',
  'PE',
  'PI',
  'RJ',
  'RN',
  'RS',
  'RO',
  'RR',
  'SC',
  'SP',
  'SE',
  'TO',
] as const;

const NON_DIGITS_RE = /\D/g;
const SUSEP_ALLOWED_RE = /^[\d.\-/ ]+$/;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const BANCO_COMPE_RE = /^\d{3}$/;

export function soDigitos(valor: string): string {
  return valor.replace(NON_DIGITS_RE, '');
}

export function validarCpf(valor: string): boolean {
  const d = soDigitos(valor);
  if (d.length !== 11 || /^(\d)\1{10}$/.test(d)) {
    return false;
  }

  for (const n of [9, 10]) {
    let soma = 0;
    for (let i = 0; i < n; i += 1) {
      soma += Number(d[i]) * (n + 1 - i);
    }
    const digito = ((soma * 10) % 11) % 10;
    if (digito !== Number(d[n])) {
      return false;
    }
  }
  return true;
}

export function validarCnpj(valor: string): boolean {
  const d = soDigitos(valor);
  if (d.length !== 14 || /^(\d)\1{13}$/.test(d)) {
    return false;
  }

  const pesosList = [
    [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2],
    [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2],
  ];

  for (const pesos of pesosList) {
    let soma = 0;
    for (let i = 0; i < pesos.length; i += 1) {
      soma += Number(d[i]) * pesos[i]!;
    }
    const resto = soma % 11;
    const digito = resto < 2 ? 0 : 11 - resto;
    if (digito !== Number(d[pesos.length])) {
      return false;
    }
  }
  return true;
}

export function formatarCpf(valor: string): string {
  const d = soDigitos(valor).slice(0, 11);
  if (d.length <= 3) return d;
  if (d.length <= 6) return `${d.slice(0, 3)}.${d.slice(3)}`;
  if (d.length <= 9) return `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6)}`;
  return `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6, 9)}-${d.slice(9)}`;
}

export function formatarCnpj(valor: string): string {
  const d = soDigitos(valor).slice(0, 14);
  if (d.length <= 2) return d;
  if (d.length <= 5) return `${d.slice(0, 2)}.${d.slice(2)}`;
  if (d.length <= 8) return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5)}`;
  if (d.length <= 12) {
    return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8)}`;
  }
  return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}`;
}

export function formatarDocumento(valor: string, tipo: TipoPessoa): string {
  return tipo === 'pf' ? formatarCpf(valor) : formatarCnpj(valor);
}

export function formatarCep(valor: string): string {
  const d = soDigitos(valor).slice(0, 8);
  if (d.length <= 5) return d;
  return `${d.slice(0, 5)}-${d.slice(5)}`;
}

export function validarCep(valor: string): boolean {
  return soDigitos(valor).length === 8;
}

export function validarSusep(valor: string): boolean {
  const trimmed = valor.trim();
  const d = soDigitos(trimmed);
  return SUSEP_ALLOWED_RE.test(trimmed) && d.length >= 1 && d.length <= 20;
}

export function validarEmail(valor: string): boolean {
  return EMAIL_RE.test(valor.trim());
}

export function validarBancoCompe(valor: string): boolean {
  return BANCO_COMPE_RE.test(valor.trim());
}

const DATE_TIME_BR = new Intl.DateTimeFormat('pt-BR', {
  dateStyle: 'short',
  timeStyle: 'short',
});

export function formatarDataHora(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return DATE_TIME_BR.format(date);
}

export function formatarData(isoDate: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(isoDate);
  if (match) {
    return `${match[3]}/${match[2]}/${match[1]}`;
  }
  const date = new Date(isoDate);
  if (Number.isNaN(date.getTime())) {
    return isoDate;
  }
  return new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short' }).format(date);
}
