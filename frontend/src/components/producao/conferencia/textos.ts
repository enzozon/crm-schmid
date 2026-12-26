import type { components } from '../../../api/schema';
import { ApiError } from '../../../api/client';
import { formatarMoeda2 } from '../../../utils/producaoFormat';
import { textoMotivo } from '../fechamentoTextos';

export type Conferencia = components['schemas']['ConferenciaValores'];
export type Seguradora = components['schemas']['SeguradoraConferencia'];
export type DetalheConferencia = components['schemas']['DetalheConferencia'];
export type PreviaMetas = components['schemas']['PreviaMetas'];
type Valor = string | null | undefined;

/** Centavos inteiros: as contas da tela fecham exatas. */
export const centavos = (v: Valor) => (v === null || v === undefined ? null : Math.round(Number(v) * 100));
export const reais = (c: number) => formatarMoeda2(c / 100);
export const semCifrao = (c: number) =>
  (c / 100).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const textoErro = (e: unknown) =>
  e instanceof ApiError ? e.detail ?? e.message : 'Não foi possível falar com o servidor.';

export const maiuscula = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function nomeDoMes(iso: string, sempreAno = false): string {
  const [ano, mes] = iso.split('-').map(Number);
  const nome = new Date(ano!, mes! - 1, 1).toLocaleDateString('pt-BR', { month: 'long' });
  return sempreAno || ano !== new Date().getFullYear() ? `${nome} de ${ano}` : nome;
}
export const rotuloDoMes = (iso: string) => maiuscula(nomeDoMes(iso));

/** O mês corrente e os doze anteriores, do mais novo ao mais antigo. */
export function mesesDaLista(): string[] {
  const hoje = new Date();
  return Array.from({ length: 13 }, (_, i) => {
    const d = new Date(hoje.getFullYear(), hoje.getMonth() - i, 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`;
  });
}

const diaMes = (iso: string) => iso.slice(0, 10).split('-').reverse().slice(0, 2).join('/');

export function textoConferido(iso: string | null): string {
  if (!iso) return 'Sem horário de conferência: nenhum valor deste mês foi conferido.';
  const d = new Date(iso);
  const hora = `${d.getHours()}h${String(d.getMinutes()).padStart(2, '0')}`;
  return d.toDateString() === new Date().toDateString()
    ? `Conferido hoje às ${hora}`
    : `Conferido em ${d.toLocaleDateString('pt-BR')} às ${hora}`;
}

// Códigos que só esta API devolve, ou que aqui pedem outra frase.
const MOTIVO: Record<string, string> = {
  sem_dado: 'O CRM não tem valor deste mês.',
  mes_incompleto: 'A leitura não cobre o mês inteiro.',
  sem_valor_nas_metas: 'Não enviado às Metas.',
  origem_sem_corretora: 'A origem dos dados não separa este valor por corretora.',
  soma_nao_fecha: 'A soma das corretoras não fecha com a diferença, por isso a lista não aparece.',
};
export const motivo = (codigo: Valor) =>
  (codigo ? MOTIVO[codigo] ?? textoMotivo(codigo) : 'O servidor não informou o motivo.');

/** "faltam R$ 1,00 nas Metas". Valor escondido ou desconhecido não vira número. */
export function frase(s: Seguradora): string {
  if (s.estado === 'bate') return 'está batendo';
  if (s.estado === 'falta_conferir') return 'falta conferir';
  if (s.estado === 'fora') return 'está fora da conta';
  const falta = centavos(s.falta);
  const lugar = s.onde === 'crm' ? 'no CRM' : 'nas Metas';
  if (falta) return `${falta > 0 ? 'faltam' : 'sobram'} ${reais(Math.abs(falta))} ${lugar}`;
  return s.onde === 'crm' ? 'o CRM está diferente do portal' : 'as Metas estão diferentes do CRM';
}
export const fraseMaiuscula = (s: Seguradora) => maiuscula(frase(s));

export function notaDaLinha(s: Seguradora): string | undefined {
  if (s.estado === 'bate') return s.nao_enviado_metas ? 'Não enviado às Metas' : undefined;
  if (s.motivo === 'mes_incompleto' && s.dados_ate) return `Incompleto, dados até ${diaMes(s.dados_ate)}`;
  return motivo(s.motivo);
}

export const comPonto = (t: string) => (/[.!?]$/.test(t) ? t : `${t}.`);
