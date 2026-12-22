import { apiFetch } from '../../api/client';
import type { components } from '../../api/schema';

type S = components['schemas'];

export type Jornada = S['Jornada'];
export type Referencia = S['Referencia'];
export type Presenca = S['Presenca'];
export type Banco = S['Banco'];
export type Semana = S['Semana'];
export type Participante = S['Participante'];
export type Fechamento = S['Fechamento'];
export type DiaSemBatida = S['DiaSemBatida'];
export type DecisaoDia = S['DecisaoDia'];
export type JornadaLonga = S['JornadaLonga'];
export type Acao = S['Marcacao']['acao'];
export type Correcao = S['Correcao'];

function query(params: Record<string, string | number | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : '';
}

function novoRequestId(): string {
  return crypto.randomUUID();
}

export async function lerPresenca(
  membro: string | null,
  de: string,
  ate: string,
  signal?: AbortSignal,
): Promise<Presenca> {
  const r = await apiFetch(`/ponto/presenca${query({ membro_id: membro, de, ate })}`, { signal });
  return (await r.json()) as Presenca;
}

export async function lerBanco(membro: string | null, signal?: AbortSignal): Promise<Banco> {
  const r = await apiFetch(`/ponto/banco${query({ membro_id: membro })}`, { signal });
  return (await r.json()) as Banco;
}

export async function listarParticipantes(signal?: AbortSignal): Promise<Participante[]> {
  const r = await apiFetch('/ponto/participantes', { signal });
  return (await r.json()) as Participante[];
}

export async function listarFechamentos(membro: string | null, signal?: AbortSignal): Promise<Fechamento[]> {
  const r = await apiFetch(`/ponto/fechamentos${query({ membro_id: membro })}`, { signal });
  return (await r.json()) as Fechamento[];
}

/** Só o editor (403 para os demais). */
export async function listarJornadasLongas(signal?: AbortSignal): Promise<JornadaLonga[]> {
  const r = await apiFetch('/ponto/jornadas-longas', { signal });
  return (await r.json()) as JornadaLonga[];
}

export async function decidirDia(dados: DecisaoDia): Promise<void> {
  await apiFetch('/ponto/dias-sem-batida', { method: 'POST', body: dados });
}

export async function marcar(acao: Acao, versao: number | null): Promise<Jornada> {
  const r = await apiFetch('/ponto/marcacoes', {
    method: 'POST',
    body: { acao, request_id: novoRequestId(), versao_esperada: versao },
  });
  return (await r.json()) as Jornada;
}

export async function corrigir(dados: Omit<Correcao, 'request_id'>): Promise<Jornada> {
  const r = await apiFetch('/ponto/correcoes', {
    method: 'POST',
    body: { ...dados, request_id: novoRequestId() },
  });
  return (await r.json()) as Jornada;
}

export async function enviarFechamento(membro: string, competencia: string): Promise<Fechamento> {
  const r = await apiFetch('/ponto/fechamentos', {
    method: 'POST',
    body: { membro_id: membro, competencia },
  });
  return (await r.json()) as Fechamento;
}

export async function aceitarFechamento(id: string): Promise<Fechamento> {
  const r = await apiFetch(`/ponto/fechamentos/${encodeURIComponent(id)}/aceite`, { method: 'POST' });
  return (await r.json()) as Fechamento;
}

export async function baixarExportacao(ano: number, mes: number, membro: string | null): Promise<void> {
  const r = await apiFetch(`/ponto/exportacao${query({ ano, mes, membro_id: membro })}`);
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = `ponto_${ano}-${String(mes).padStart(2, '0')}.xlsx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// --- formatação (horário de Brasília) ---

const FUSO = 'America/Sao_Paulo';

/** Data local de São Paulo em YYYY-MM-DD. */
export function hojeSP(agora: Date = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: FUSO }).format(agora);
}

export function hora(iso: string | null | undefined): string {
  if (!iso) return '—';
  return new Intl.DateTimeFormat('pt-BR', { timeZone: FUSO, hour: '2-digit', minute: '2-digit' }).format(
    new Date(iso),
  );
}

export function dataBR(iso: string | null | undefined): string {
  if (!iso) return '—';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

/** Segundos em "8h36" (com sinal se pedido). */
export function duracao(segundos: number | null | undefined, sinal = false): string {
  if (segundos === null || segundos === undefined) return '—';
  const neg = segundos < 0;
  const abs = Math.abs(segundos);
  const h = Math.floor(abs / 3600);
  const m = Math.floor((abs % 3600) / 60);
  const txt = `${h}h${String(m).padStart(2, '0')}`;
  return neg ? `−${txt}` : sinal && segundos > 0 ? `+${txt}` : txt;
}

/** Próxima batida da jornada aberta (ou entrada, se não houver). */
export function proximaAcao(aberta: Jornada | null): Acao {
  if (!aberta) return 'entrada';
  if (!aberta.almoco_saida_em) return 'saida_almoco';
  if (!aberta.almoco_volta_em) return 'volta_almoco';
  return 'saida';
}

export const ACAO_LABEL: Record<Acao, string> = {
  entrada: 'Entrada',
  saida_almoco: 'Saída para almoço',
  volta_almoco: 'Volta do almoço',
  saida: 'Saída da empresa',
};

/** datetime-local ("2026-12-01T08:00") para ISO com fuso de Brasília.
 * shortcut: offset fixo -03:00 (sem horário de verão desde 2019); trocar se o DST voltar. */
export function localParaIso(valor: string): string {
  return `${valor}:00-03:00`;
}

/** ISO para datetime-local em Brasília. */
export function isoParaLocal(iso: string | null | undefined): string {
  if (!iso) return '';
  const partes = new Intl.DateTimeFormat('en-CA', {
    timeZone: FUSO,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date(iso));
  const p = (t: string) => partes.find((x) => x.type === t)?.value ?? '';
  return `${p('year')}-${p('month')}-${p('day')}T${p('hour')}:${p('minute')}`;
}
