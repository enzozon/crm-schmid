import { apiFetch } from '../../api/client';
import type { components } from '../../api/schema';

type Schemas = components['schemas'];

export type StatusPar = Schemas['ItemPar']['status'];
export type ItemPar = Schemas['ItemPar'];
export type ListaPares = Schemas['ListaPares'];
export type Pedido = Schemas['Pedido'];
export type ParDetalhado = Schemas['ParDetalhado'];
export type Historico = Schemas['Historico'];
export type Bancarios = Schemas['Bancarios'];
export type Documento = Schemas['Documento'];
export type ConfigSeguradora = Schemas['Config'] & { valores_fixos?: Record<string, unknown> };

export interface FiltrosPares {
  status?: StatusPar;
  seguradora?: string;
  desde?: string;
  ate?: string;
  q?: string;
  pagina: number;
}

export const POR_PAGINA = 50;

export async function listarPares(filtros: FiltrosPares, signal?: AbortSignal): Promise<ListaPares> {
  const params = new URLSearchParams();
  for (const [chave, valor] of Object.entries(filtros)) {
    if (valor !== undefined && valor !== '') {
      params.set(chave, String(valor));
    }
  }
  const response = await apiFetch(`/cadastros/pares?${params.toString()}`, { signal });
  return (await response.json()) as ListaPares;
}

export async function obterPedido(id: string, signal?: AbortSignal): Promise<Pedido> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(id)}`, { signal });
  return (await response.json()) as Pedido;
}

const EXTENSAO_DOCUMENTO: Record<string, string> = {
  'application/pdf': '.pdf',
  'image/jpeg': '.jpg',
  'image/png': '.png',
};

export async function baixarDocumento(doc: Documento): Promise<void> {
  const link = await apiFetch(`/cadastros/documentos/${encodeURIComponent(doc.id)}/link`, {
    method: 'POST',
  });
  const { caminho } = (await link.json()) as Schemas['LinkDocumento'];
  // A leitura autenticada permite exibir falhas do link antes de iniciar o download.
  const response = await apiFetch(caminho);
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `${doc.tipo}${EXTENSAO_DOCUMENTO[doc.mime] ?? ''}`;
  document.body.appendChild(anchor);
  try {
    anchor.click();
  } finally {
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export async function lerBancarios(pedidoId: string): Promise<Bancarios> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(pedidoId)}/bancarios`);
  return (await response.json()) as Bancarios;
}

export async function mudarStatus(
  parId: string,
  para: StatusPar,
  observacao: string | null,
): Promise<Schemas['StatusAlterado']> {
  const response = await apiFetch(`/cadastros/pares/${encodeURIComponent(parId)}/status`, {
    method: 'POST',
    body: { para, observacao },
  });
  return (await response.json()) as Schemas['StatusAlterado'];
}

export async function registrarAviso(
  parId: string,
  em: string,
  observacao: string | null,
): Promise<Schemas['Par']> {
  const response = await apiFetch(`/cadastros/pares/${encodeURIComponent(parId)}/aviso`, {
    method: 'POST',
    body: { em, observacao },
  });
  return (await response.json()) as Schemas['Par'];
}

export async function listarConfig(signal?: AbortSignal): Promise<ConfigSeguradora[]> {
  const response = await apiFetch('/cadastros/config', { signal });
  return (await response.json()) as ConfigSeguradora[];
}

export async function salvarConfig(
  seguradora: string,
  dados: Schemas['SalvarConfig'],
): Promise<{ versao: number }> {
  const response = await apiFetch(`/cadastros/config/${encodeURIComponent(seguradora)}`, {
    method: 'PUT',
    body: dados,
  });
  return (await response.json()) as { versao: number };
}

export type ExtracaoIA = Schemas['ExtracaoIA'];

export async function listarExtracoes(pedidoId: string, signal?: AbortSignal): Promise<ExtracaoIA[]> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(pedidoId)}/extracoes`, {
    signal,
  });
  return (await response.json()) as ExtracaoIA[];
}

export async function revisarExtracao(id: string): Promise<ExtracaoIA> {
  const response = await apiFetch(`/cadastros/extracoes/${encodeURIComponent(id)}/revisar`, {
    method: 'POST',
  });
  return (await response.json()) as ExtracaoIA;
}
