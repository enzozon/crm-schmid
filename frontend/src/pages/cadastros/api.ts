import { ApiError, apiFetch, getApiBaseUrl } from '../../api/client';
import { clearQueryCache } from '../../api/queryCache';
import type { components, paths } from '../../api/schema';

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
  dias_parado?: number;
  pagina: number;
}

export const POR_PAGINA = 50;

function parametros(filtros: Record<string, unknown>): URLSearchParams {
  const params = new URLSearchParams();
  for (const [chave, valor] of Object.entries(filtros)) {
    if (valor !== undefined && valor !== '') params.set(chave, String(valor));
  }
  return params;
}

export async function listarPares(filtros: FiltrosPares, signal?: AbortSignal): Promise<ListaPares> {
  const response = await apiFetch(`/cadastros/pares?${parametros({ ...filtros })}`, { signal });
  return (await response.json()) as ListaPares;
}

export type Acompanhamento = Schemas['Acompanhamento'];
export type CelulaAcompanhamento = Schemas['CelulaAcompanhamento'];
export type ItemJaCadastrado = Schemas['ItemJaCadastrado'];
export type LinhaAcompanhamento = Schemas['LinhaAcompanhamento'];
export type DashboardCadastro = Schemas['DashboardCadastro'];
export type GrupoStatus = NonNullable<
  NonNullable<paths['/cadastros/acompanhamento']['get']['parameters']['query']>['grupo']
>;
export type FiltrosAcompanhamento = FiltrosPares & {
  comercial?: string;
  grupo?: GrupoStatus;
  ja_cadastrado?: boolean;
};

export async function listarAcompanhamento(
  filtros: FiltrosAcompanhamento,
  signal?: AbortSignal,
): Promise<Acompanhamento> {
  const response = await apiFetch(`/cadastros/acompanhamento?${parametros({ ...filtros })}`, { signal });
  return (await response.json()) as Acompanhamento;
}

export async function lerDashboardCadastro(
  filtros: Pick<FiltrosPares, 'desde' | 'ate' | 'seguradora'>,
  signal?: AbortSignal,
): Promise<DashboardCadastro> {
  const { desde, ate, seguradora } = filtros;
  const response = await apiFetch(`/cadastros/dashboard?${parametros({ de: desde, ate, seguradora })}`, { signal });
  return (await response.json()) as DashboardCadastro;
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

// Spec 032: anexar documento pelo CRM.
export type TipoDocumentoPedido = Schemas['TipoDocumento'];

export interface DocumentoAnexado {
  id: string;
}

export async function listarTiposDocumentoPedido(
  pedidoId: string,
  signal?: AbortSignal,
): Promise<TipoDocumentoPedido[]> {
  const response = await apiFetch(
    `/cadastros/pedidos/${encodeURIComponent(pedidoId)}/documentos/tipos`,
    { signal },
  );
  return (await response.json()) as TipoDocumentoPedido[];
}

function extrairDetalheErro(parsed: unknown): { detail?: string; campo?: string } {
  if (typeof parsed !== 'object' || parsed === null || !('detail' in parsed)) {
    return {};
  }
  const raw = (parsed as { detail: unknown }).detail;
  if (typeof raw === 'string') {
    return { detail: raw };
  }
  if (typeof raw === 'object' && raw !== null && !Array.isArray(raw)) {
    const obj = raw as Record<string, unknown>;
    const detail =
      typeof obj.codigo === 'string'
        ? obj.codigo
        : typeof obj.code === 'string'
          ? obj.code
          : typeof obj.message === 'string'
            ? obj.message
            : undefined;
    const campo = typeof obj.campo === 'string' ? obj.campo : undefined;
    return { detail, campo };
  }
  if (Array.isArray(raw) && typeof raw[0] === 'object' && raw[0] !== null) {
    const first = raw[0] as { msg?: unknown; loc?: unknown };
    const detail =
      typeof first.msg === 'string' && first.msg.trim()
        ? first.msg.replace(/^Value error,\s*/i, '')
        : undefined;
    const loc = Array.isArray(first.loc)
      ? first.loc.filter((p): p is string => typeof p === 'string')
      : [];
    const campo = loc.length > 1 ? loc[loc.length - 1] : undefined;
    return { detail, campo };
  }
  return {};
}

export async function anexarDocumento(
  pedidoId: string,
  params: { tipo: string; extensao: string; socio?: string },
  arquivo: Blob,
  signal?: AbortSignal,
): Promise<DocumentoAnexado> {
  const query = new URLSearchParams({ tipo: params.tipo, extensao: params.extensao });
  if (params.socio) query.set('socio', params.socio);
  const response = await fetch(
    `${getApiBaseUrl()}/cadastros/pedidos/${encodeURIComponent(pedidoId)}/documentos?${query}`,
    {
      method: 'POST',
      credentials: 'include',
      headers: {
        'X-Requested-With': 'crm',
        'Content-Type': 'application/octet-stream',
      },
      body: arquivo,
      signal,
    },
  );
  if (!response.ok) {
    if (response.status === 401) {
      clearQueryCache();
    }
    let parsed: unknown;
    try {
      const text = await response.text();
      parsed = text ? (JSON.parse(text) as unknown) : undefined;
    } catch {
      parsed = undefined;
    }
    const { detail, campo } = extrairDetalheErro(parsed);
    throw new ApiError(response.status, detail ?? `Erro HTTP ${response.status}`, {
      detail,
      campo: response.status === 422 ? campo : undefined,
    });
  }
  return (await response.json()) as DocumentoAnexado;
}

export async function lerBancarios(pedidoId: string, signal?: AbortSignal): Promise<Bancarios> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(pedidoId)}/bancarios`, { signal });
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

// Spec 017i: robô Excelsior até a prévia (o "Finalizar" é da F4b).
export type CampoComErro = Schemas['CampoComErro'];

export type ExecucaoRobo = Schemas['ExecucaoRobo'];
export type CampoPrevia = Schemas['CampoPrevia'];
export type RecusaRobo = Schemas['RoboRecusado']['detail'];

export async function dispararRobo(parId: string): Promise<{ id: string }> {
  const response = await apiFetch(`/cadastros/pares/${encodeURIComponent(parId)}/robo`, {
    method: 'POST',
  });
  return (await response.json()) as { id: string };
}

export type Falta = components['schemas']['Falta'];

export async function lerConferencia(
  parId: string,
  signal?: AbortSignal,
): Promise<components['schemas']['Conferencia']> {
  const response = await apiFetch(`/cadastros/pares/${encodeURIComponent(parId)}/robo/conferencia`, { signal });
  return response.json() as Promise<components['schemas']['Conferencia']>;
}

export async function lerPrevia(parId: string, signal?: AbortSignal): Promise<ExecucaoRobo | null> {
  const response = await apiFetch(`/cadastros/pares/${encodeURIComponent(parId)}/previa`, { signal });
  return (await response.json()) as ExecucaoRobo | null;
}

// Spec 024: print n (1..) da prévia; a API exige a sessão, então vem como blob.
export async function lerPrint(execucaoId: string, n: number, signal?: AbortSignal): Promise<Blob> {
  const response = await apiFetch(`/robos/execucoes/${encodeURIComponent(execucaoId)}/prints/${n}`, {
    signal,
  });
  return response.blob();
}

// Spec 017j (F4b): confirmar envio, finalização, reconciliação, canário e envio real.
export type Finalizacao = Schemas['Finalizacao'];
export type Canario = Schemas['Canario'];
export type ResumoPreviaRobo = Schemas['ResumoPreviaRobo'];
export type ResumoParRobo = Schemas['ResumoParRobo'];
export type ResumoRobosPedido = Schemas['ResumoRobosPedido'];
export type RecusaEnvio = Schemas['EnvioRecusado']['detail'];
export type Reconciliar = Schemas['Reconciliar'];

export async function lerRobosPedido(pedidoId: string, signal?: AbortSignal): Promise<ResumoRobosPedido> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(pedidoId)}/robos`, { signal });
  return (await response.json()) as ResumoRobosPedido;
}

export async function confirmarEnvio(
  parId: string,
  execucaoPreviaId: string,
  previaHash: string,
): Promise<{ execucao_id: string }> {
  const response = await apiFetch(`/cadastros/pares/${encodeURIComponent(parId)}/robo/confirmar`, {
    method: 'POST',
    body: { execucao_previa_id: execucaoPreviaId, previa_hash: previaHash },
  });
  return (await response.json()) as { execucao_id: string };
}

export async function lerFinalizacao(parId: string, signal?: AbortSignal): Promise<Finalizacao | null> {
  const response = await apiFetch(`/cadastros/pares/${encodeURIComponent(parId)}/finalizacao`, {
    signal,
  });
  return (await response.json()) as Finalizacao | null;
}

export async function reconciliarEnvio(parId: string, dados: Reconciliar): Promise<void> {
  await apiFetch(`/cadastros/pares/${encodeURIComponent(parId)}/reconciliar`, {
    method: 'POST',
    body: dados,
  });
}

export async function lerCanario(signal?: AbortSignal, seguradora = 'excelsior'): Promise<Canario> {
  const response = await apiFetch(`/cadastros/robo/canario?seguradora=${encodeURIComponent(seguradora)}`, { signal });
  return (await response.json()) as Canario;
}

export async function alterarEnvioReal(
  seguradora: string,
  ativo: boolean,
): Promise<Schemas['RoboAtivacao']> {
  const response = await apiFetch(`/cadastros/config/${encodeURIComponent(seguradora)}/robo`, {
    method: 'PUT',
    body: { envio_real_ativo: ativo },
  });
  return (await response.json()) as Schemas['RoboAtivacao'];
}

// Spec 017m: editar dados do pedido (gestor e administrativo).
export type EditarPedido = Schemas['EditarPedido'];
export type EditarBancarios = Schemas['EditarBancarios'];
export type CepSaida = Schemas['CepSaida'];

export async function editarPedido(id: string, dados: EditarPedido): Promise<string[]> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: dados,
  });
  return ((await response.json()) as Schemas['PedidoEditado']).campos_alterados;
}

// Spec 026: sócios (leitura completa auditada) e edição de sócios, perguntas e dados da Receita.
export type SocioResumo = Schemas['SocioResumo'];
export type Socio = Schemas['SocioCompleto'];
/** Chave ausente não muda o que está gravado. */
export type EditarComplemento = Partial<Schemas['EditarComplemento']>;

export async function lerSocios(id: string): Promise<Socio[]> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(id)}/socios`);
  return (await response.json()) as Socio[];
}

/** Spec 065: dados do cadastro na Pottencial; cada chamada vai à auditoria. */
export async function lerFichaPottencial(parId: string): Promise<Schemas['FichaPottencial']> {
  const response = await apiFetch(`/cadastros/pares/${encodeURIComponent(parId)}/pottencial`, {
    method: 'POST',
  });
  return (await response.json()) as Schemas['FichaPottencial'];
}

export async function editarComplemento(id: string, dados: EditarComplemento): Promise<string[]> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(id)}/complemento`, {
    method: 'PUT',
    body: dados,
  });
  return ((await response.json()) as Schemas['PedidoEditado']).campos_alterados;
}

export async function editarBancarios(id: string, dados: EditarBancarios): Promise<string[]> {
  const response = await apiFetch(`/cadastros/pedidos/${encodeURIComponent(id)}/bancarios`, {
    method: 'PATCH',
    body: dados,
  });
  return ((await response.json()) as Schemas['PedidoEditado']).campos_alterados;
}

export async function consultarCep(cep: string, signal?: AbortSignal): Promise<CepSaida> {
  const response = await apiFetch(`/cadastros/cep/${encodeURIComponent(cep)}`, { signal });
  return (await response.json()) as CepSaida;
}

// #109: aba "Robô" — envios feitos pelo robô (gestor e administrativo)
export type EnviosRobo = Schemas['EnviosRobo'];
export type EnvioRobo = Schemas['EnvioRobo'];
export type FiltrosEnvios = { situacao?: Finalizacao['situacao']; de?: string; ate?: string };

export async function listarEnviosRobo(
  filtros: FiltrosEnvios,
  cursor?: string,
  signal?: AbortSignal,
): Promise<EnviosRobo> {
  const params = new URLSearchParams();
  for (const [chave, valor] of Object.entries({ ...filtros, cursor })) if (valor) params.set(chave, valor);
  const response = await apiFetch(`/cadastros/robo/envios?${params.toString()}`, { signal });
  return (await response.json()) as EnviosRobo;
}

// Spec 044: pedido criado pela equipe, leitura local de PDF e divergências.
export type NovoPedido = Schemas['NovoPedido'];
export type FichaNovoPedido = Schemas['FichaNovoPedido'];
export type SeguradoraNovoPedido = Schemas['SeguradoraNovoPedido'];
export type PedidoAberto = Schemas['PedidoAberto'];
export type EnviadaPorFora = Schemas['EnviadaPorFora'];
export type CriarPedidoEquipe = Schemas['CriarPedidoEquipe'];
export type PedidoEquipeCriado = Schemas['PedidoEquipeCriado'];
export type CampoDivergencia = Schemas['Divergencia']['campo'];
export type CampoLido = Schemas['CampoLido'];
export type DocumentoLido = Schemas['DocumentoLido'];
export type ValorFonte = Schemas['ValorFonte'];
export type Divergencia = Schemas['Divergencia'];

export async function obterNovoPedidoCorretor(
  corretorId: string,
  signal?: AbortSignal,
): Promise<NovoPedido> {
  const response = await apiFetch(
    `/cadastros/corretores/${encodeURIComponent(corretorId)}/novo-pedido`,
    { signal },
  );
  return (await response.json()) as NovoPedido;
}

export async function criarPedidoEquipe(dados: CriarPedidoEquipe): Promise<PedidoEquipeCriado> {
  const response = await apiFetch('/cadastros/pedidos', {
    method: 'POST',
    body: dados,
  });
  return (await response.json()) as PedidoEquipeCriado;
}

export const MENSAGEM_LEITURA_OCUPADA =
  'Outra leitura de documento está em andamento. Tente de novo em alguns segundos.';

export async function lerDocumentoPedido(
  pedidoId: string,
  documentoId: string,
): Promise<DocumentoLido> {
  const response = await apiFetch(
    `/cadastros/pedidos/${encodeURIComponent(pedidoId)}/ler-documento/${encodeURIComponent(documentoId)}`,
    { method: 'POST' },
  );
  return (await response.json()) as DocumentoLido;
}

export async function removerDocumentoPedido(
  pedidoId: string,
  documentoId: string,
): Promise<void> {
  await apiFetch(
    `/cadastros/pedidos/${encodeURIComponent(pedidoId)}/documentos/${encodeURIComponent(documentoId)}`,
    { method: 'DELETE' },
  );
}

export async function listarDivergencias(
  pedidoId: string,
  signal?: AbortSignal,
): Promise<Divergencia[]> {
  const response = await apiFetch(
    `/cadastros/pedidos/${encodeURIComponent(pedidoId)}/divergencias`,
    { signal },
  );
  return (await response.json()) as Divergencia[];
}

export async function conferirDivergencia(
  pedidoId: string,
  campo: CampoDivergencia,
): Promise<void> {
  await apiFetch(
    `/cadastros/pedidos/${encodeURIComponent(pedidoId)}/divergencias/${encodeURIComponent(campo)}/conferir`,
    { method: 'POST' },
  );
}
