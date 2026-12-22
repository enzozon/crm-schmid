// Cliente da API pública do cadastro (spec 017e/017f). Nada é guardado no navegador.
export const API_PUBLICA = (process.env.NEXT_PUBLIC_PUBLICO_API || "https://hero-api.tschmid.com.br/api").replace(/\/$/, "");

export type Situacao = "ok" | "ausente" | "falha";

export type CnpjSaida = {
  receita: Situacao;
  razao_social: string | null;
  endereco: {
    cep: string | null; logradouro: string | null; numero: string | null; complemento: string | null;
    bairro: string | null; municipio: string | null; uf: string | null;
  } | null;
  susep: Situacao;
  susep_codigo: string | null;
  susep_situacao: string | null;
  // demais dados da Receita (opcionais; datas em AAAA-MM-DD, telefones só dígitos)
  nome_fantasia?: string | null;
  situacao_cadastral?: string | null;
  data_situacao_cadastral?: string | null;
  data_abertura?: string | null;
  natureza_juridica?: string | null;
  porte?: string | null;
  capital_social?: number | null;
  cnae_principal?: Cnae | null;
  cnaes_secundarios?: Cnae[];
  telefones?: string[];
  email?: string | null;
  socios?: { qualificacao: string | null }[]; // sem nome (LGPD): só quantidade e qualificação
  simples?: boolean | null;
  mei?: boolean | null;
};

export type DadosMascarados = {
  cnpj: string;
  razao_social: string;
  susep: string | null;
  cep: string | null;
  logradouro: string | null;
  bairro: string | null;
  cidade: string | null;
  uf: string | null;
  contato_nome: string | null;
  email: string | null;
  telefone: string | null;
  whatsapp: string | null;
};

export type CompletarEquipe = {
  dados: DadosMascarados;
  seguradoras: string[];
};

/** Link "completar": dos sócios, só a contagem e as ordens com SUSEP (spec 026). */
export type CompletarLido = {
  expira_em: string;
  documentos: { tipo: string; max: number }[];
  socios: number;
  faltam_dados: boolean;
  socios_susep: number[];
  perguntas?: string[]; // spec 039: nomes das perguntas em aberto; ausente na API anterior
  equipe?: CompletarEquipe | null; // spec 044: pedido criado pela equipe
};

export type Cnae = { codigo: string; descricao: string | null };

export type CepSaida = {
  cep: string;
  logradouro: string;
  bairro: string;
  cidade: string;
  uf: string;
};

export type Requisitos = { campos?: string[]; documentos?: (string | { tipo?: string; max?: number })[] };
export type SeguradoraPublica = { seguradora: string; nome: string; requisitos: Requisitos; versao: number };

/** Erro da API: `foraDoAr` = rede ou 503 ("volte em instantes"); `campo` = 422 do contrato;
 * `codigo`/`situacao` = motivo do 422 quando há (ex.: susep_inativa). */
export class ErroPublico extends Error {
  constructor(
    readonly status: number,
    readonly campo: string | null = null,
    readonly codigo: string | null = null,
    readonly situacao: string | null = null,
  ) {
    super(`publico ${status}`);
  }
  get foraDoAr() { return this.status === 0 || this.status >= 500; }
}

async function chamar<T>(caminho: string, init: RequestInit = {}): Promise<T> {
  let resposta: Response;
  try {
    resposta = await fetch(API_PUBLICA + caminho, { ...init, credentials: "omit", cache: "no-store", referrerPolicy: "no-referrer" });
  } catch {
    throw new ErroPublico(0);
  }
  if (!resposta.ok) {
    let detalhe: Record<string, unknown> = {};
    if (resposta.status === 422) {
      const corpo = await resposta.json().catch(() => null) as { detail?: unknown } | null;
      if (corpo?.detail && typeof corpo.detail === "object") detalhe = corpo.detail as Record<string, unknown>;
    }
    const texto = (v: unknown) => (typeof v === "string" ? v : null);
    throw new ErroPublico(resposta.status, texto(detalhe.campo), texto(detalhe.codigo), texto(detalhe.situacao));
  }
  return (resposta.status === 204 ? undefined : await resposta.json()) as T;
}

function postar<T>(caminho: string, corpo: unknown, turnstile?: string) {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (turnstile) headers["X-Turnstile-Token"] = turnstile;
  return chamar<T>(caminho, { method: "POST", headers, body: JSON.stringify(corpo) });
}

export const publico = {
  requisitos: () => chamar<SeguradoraPublica[]>("/publico/requisitos"),
  cnpj: (cnpj: string, turnstile: string) =>
    chamar<CnpjSaida>(`/publico/cnpj/${cnpj}`, { headers: { "X-Turnstile-Token": turnstile } }),
  cep: (cep: string) => chamar<CepSaida>(`/publico/cep/${cep}`),
  criarPedido: (dados: unknown, turnstile: string) =>
    postar<{ protocolo: string; token: string }>("/publico/pedidos", dados, turnstile),
  // token do link "completar" só no corpo (nunca no caminho nem na query)
  lerCompletar: (token: string) => postar<CompletarLido>("/publico/completar/ler", { token }),
  // spec 026: sócios e perguntas novas de pedido antigo, uma vez só
  completarDados: (dados: unknown, turnstile: string) => postar<void>("/publico/completar/dados", dados, turnstile),
  completarPerguntas: (dados: unknown, turnstile: string) => postar<void>("/publico/completar/perguntas", dados, turnstile),
  completar: (dados: unknown, turnstile: string) => postar<void>("/publico/completar", dados, turnstile),
};
