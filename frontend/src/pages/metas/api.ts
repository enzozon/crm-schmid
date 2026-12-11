import { useEffect, useState } from "react";
import { ApiError, apiFetch } from "../../api/client";
import { getCachedQuery, setCachedQuery } from "../../api/queryCache";
import type { components } from "../../api/schema";

type S = components["schemas"];

export type Configuracao = S["Configuracao"];
export type ConfiguracaoPatch = S["ConfiguracaoPatch"];
export type Vigencia = S["Vigencia"];
export type VigenciaNova = S["VigenciaNova"];
export type ChaveData = S["DataPrograma"]["chave"];
export type Relatorio = S["Relatorio"];
export type Linha = S["Linha"];
export type Progresso = S["Progresso"];
export type Meta = S["Meta"];
export type MetaPatch = S["MetaPatch"];
export type Desafio = S["Desafio"];
export type DesafioPatch = S["DesafioPatch"];
export type Atividade = S["Atividade"];
export type Previa = S["Previa"];
export type Contagens = S["Contagens"];
export type Corte = S["Corte"];
export type Periodo = "mes" | "semana" | "dia";
/** minhas = titular; equipe/historico = todos os comerciais; relatorio = mensal (abre em M-1). */
export type Visao = "minhas" | "equipe" | "historico" | "relatorio";

export async function lerConfiguracao(
  signal?: AbortSignal,
): Promise<Configuracao> {
  const r = await apiFetch("/metas/configuracao", { signal });
  return (await r.json()) as Configuracao;
}

export async function alterarConfiguracao(
  patch: Partial<ConfiguracaoPatch>,
): Promise<Configuracao> {
  const r = await apiFetch("/metas/configuracao", {
    method: "PATCH",
    body: patch,
  });
  return (await r.json()) as Configuracao;
}

export interface AcessoMetas {
  ponto: boolean;
  editor: boolean;
  /** Lê as telas de metas (editor ou código comercial ativo). */
  metas: boolean;
  /** Tem código comercial ativo: minhas metas, atividades e importação de vendas. */
  comercial: boolean;
}

const SEM_ACESSO: AcessoMetas = {
  ponto: false,
  editor: false,
  metas: false,
  comercial: false,
};

/** Itens de menu de Ponto/Configuração. O backend decide: 403/404/erro contam como sem acesso. */
export function useAcessoMetas(usuarioId: string | null): AcessoMetas {
  const chave = `acesso-metas:${usuarioId ?? ""}`;
  const [lido, setLido] = useState<{
    chave: string;
    valor: AcessoMetas;
  } | null>(null);

  useEffect(() => {
    if (!usuarioId || getCachedQuery<AcessoMetas>(chave)) return;
    const controller = new AbortController();
    const cfg = apiFetch("/metas/configuracao", { signal: controller.signal })
      .then((r) => r.json() as Promise<Configuracao>)
      .then((c) => ({
        editor: c.editor === true,
        comercial: c.codigo_comercial != null,
      }))
      .catch((e: unknown) =>
        e instanceof ApiError && e.status === 403
          ? { editor: false, comercial: false }
          : null,
      );
    const part = apiFetch("/ponto/participantes", { signal: controller.signal })
      .then((r) => r.json() as Promise<unknown[]>)
      .then((l) => Array.isArray(l) && l.length > 0)
      .catch(() => null);
    void Promise.all([cfg, part]).then(([papel, participa]) => {
      if (controller.signal.aborted) return;
      const editor = papel?.editor === true;
      const valor = {
        editor,
        ponto: editor || participa === true,
        metas: editor || papel?.comercial === true,
        comercial: papel?.comercial === true,
      };
      // erro transitório não vai para o cache: senão o menu some até recarregar a página
      if (papel !== null && participa !== null) setCachedQuery(chave, valor);
      setLido({ chave, valor });
    });
    return () => controller.abort();
  }, [chave, usuarioId]);

  const acesso =
    getCachedQuery<AcessoMetas>(chave) ??
    (lido?.chave === chave ? lido.valor : SEM_ACESSO);
  return usuarioId ? acesso : SEM_ACESSO;
}

function query(params: Record<string, string | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
}

export interface FiltroRelatorio {
  competencia?: string | null;
  data?: string | null;
  periodo?: Periodo;
}

export async function lerRelatorio(
  visao: Visao,
  f: FiltroRelatorio,
  signal?: AbortSignal,
): Promise<Relatorio> {
  const r = await apiFetch(`/metas/${visao}${query({ ...f })}`, { signal });
  return (await r.json()) as Relatorio;
}

async function id(r: Promise<Response>): Promise<string> {
  return ((await (await r).json()) as S["Identificador"]).id;
}

const enc = encodeURIComponent;

export const criarMeta = (m: Meta) =>
  id(apiFetch("/metas/metas", { method: "POST", body: m }));
export const editarMeta = (metaId: string, m: MetaPatch) =>
  id(apiFetch(`/metas/metas/${enc(metaId)}`, { method: "PATCH", body: m }));
export const inativarMeta = (metaId: string, competencia: string) =>
  id(
    apiFetch(`/metas/metas/${enc(metaId)}${query({ competencia })}`, {
      method: "DELETE",
    }),
  );
export const criarDesafio = (d: Desafio) =>
  id(apiFetch("/metas/desafios", { method: "POST", body: d }));
export const editarDesafio = (desafioId: string, d: DesafioPatch) =>
  id(
    apiFetch(`/metas/desafios/${enc(desafioId)}`, { method: "PATCH", body: d }),
  );
export const cancelarDesafio = (desafioId: string) =>
  id(apiFetch(`/metas/desafios/${enc(desafioId)}`, { method: "DELETE" }));
export const registrarAtividade = (a: Atividade) =>
  id(apiFetch("/metas/atividades", { method: "POST", body: a }));
export const apagarAtividade = (atividadeId: string) =>
  id(apiFetch(`/metas/atividades/${enc(atividadeId)}`, { method: "DELETE" }));

export interface OpcoesImportacao {
  aba?: string;
  cabecalho?: number;
  /** campo do CRM -> título da coluna na planilha (só os que diferem do padrão) */
  colunas?: Record<string, string>;
}

export async function previaVendas(
  arquivo: File,
  o: OpcoesImportacao = {},
): Promise<Previa> {
  const fd = new FormData();
  fd.append("arquivo", arquivo);
  if (o.aba) fd.append("aba", o.aba);
  fd.append("cabecalho", String(o.cabecalho ?? 1));
  fd.append("colunas", JSON.stringify(o.colunas ?? {}));
  const r = await apiFetch("/metas/importacoes", { method: "POST", body: fd });
  return (await r.json()) as Previa;
}

export async function previaAcumulado(c: Corte): Promise<Previa> {
  const r = await apiFetch("/metas/acumulados", { method: "POST", body: c });
  return (await r.json()) as Previa;
}

export async function confirmarPrevia(previaId: string): Promise<Contagens> {
  const r = await apiFetch(`/metas/importacoes/${enc(previaId)}/confirmar`, {
    method: "POST",
  });
  return (await r.json()) as Contagens;
}

export async function baixarModelo(): Promise<void> {
  const r = await apiFetch("/metas/importacoes/modelo");
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = "vendas.csv";
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// --- formatação ---

const BRL = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL",
});

export const reais = (centavos: number): string => BRL.format(centavos / 100);

/** "1.234,56" -> 123456. Texto, não float: "1,005" é recusado em vez de arredondado errado. */
export function centavos(texto: string): number | null {
  const m = /^(\d+),?(\d{0,2})$/.exec(
    texto.trim().replace(/\.(?=\d{3}(\D|$))/g, ""),
  );
  if (!m) return null;
  return Number(m[1]) * 100 + Number((m[2] ?? "").padEnd(2, "0"));
}

/** "2026-12-01" -> "12/2026". */
export function mesBR(iso: string): string {
  const [a, m] = iso.split("-");
  return `${m}/${a}`;
}

export type LeituraColeta = S["LeituraColeta"];

export async function lerColetaBradesco(
  signal?: AbortSignal,
): Promise<LeituraColeta[]> {
  const r = await apiFetch("/metas/coleta-bradesco", { signal });
  return (await r.json()) as LeituraColeta[];
}

export async function resolverPendencia(
  id: string,
  observacao: string,
): Promise<LeituraColeta> {
  const r = await apiFetch(`/metas/coleta-bradesco/${id}/resolver`, {
    method: "POST",
    body: { observacao },
  });
  return (await r.json()) as LeituraColeta;
}
