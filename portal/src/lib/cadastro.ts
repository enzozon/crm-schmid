// Regras do cadastro público (spec 017f) sem React: união dos requisitos, aceite e montagem do pedido.
import { site } from "../data/site";
import { API_PUBLICA, ErroPublico, type CnpjSaida, type SeguradoraPublica } from "./publico";
import { campoDoComplemento, type montarComplemento } from "./socios";

export const soDigitos = (valor: string) => valor.replace(/\D/g, "");

export function cnpjValido(valor: string) {
  const c = soDigitos(valor);
  if (c.length !== 14 || /^(\d)\1+$/.test(c)) return false;
  const dv = (base: string) => {
    let soma = 0;
    let peso = base.length - 7;
    for (const d of base) {
      soma += Number(d) * peso--;
      if (peso < 2) peso = 9;
    }
    const resto = soma % 11;
    return resto < 2 ? 0 : 11 - resto;
  };
  return dv(c.slice(0, 12)) === Number(c[12]) && dv(c.slice(0, 13)) === Number(c[13]);
}

// Campos da matriz `requisitos.campos` que este formulário conhece (o backend usa a mesma lista).
export const CAMPOS_EXIGIVEIS = [
  "susep", "cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf", "contato_nome",
  "email", "telefone", "whatsapp", "inscricao_municipal", "multicalculo", "foco", "producao_ano",
  "simples", "aliquota_iss",
] as const;
export type CampoExigivel = (typeof CAMPOS_EXIGIVEIS)[number];
const conhecidos = new Set<string>(CAMPOS_EXIGIVEIS);

export type Documento = { tipo: string; max: number };

/** A inscrição municipal serve de comprovante de endereço: o requisito da configuração é ignorado. */
const DOCUMENTOS_REMOVIDOS = new Set(["comprovante_endereco"]);

/** Regra 6: união dos requisitos das escolhidas; em conflito vale o mais exigente (maior `max`). */
export function uniao(seguradoras: SeguradoraPublica[], escolhidas: readonly string[]) {
  const marcadas = new Set(escolhidas);
  const campos = new Set<CampoExigivel>();
  const documentos = new Map<string, number>();
  for (const { seguradora, requisitos } of seguradoras) {
    if (!marcadas.has(seguradora)) continue;
    for (const campo of requisitos?.campos ?? []) if (conhecidos.has(campo)) campos.add(campo as CampoExigivel);
    for (const doc of requisitos?.documentos ?? []) {
      const [tipo, max] = typeof doc === "string" ? [doc, 1] : [doc?.tipo, doc?.max];
      if (typeof tipo !== "string" || !tipo || DOCUMENTOS_REMOVIDOS.has(tipo)) continue;
      const limite = Number.isInteger(max) && (max as number) > 0 ? (max as number) : 1;
      documentos.set(tipo, Math.max(documentos.get(tipo) ?? 0, limite));
    }
  }
  return {
    campos,
    documentos: [...documentos].sort(([a], [b]) => a.localeCompare(b)).map(([tipo, max]): Documento => ({ tipo, max })),
  };
}

export const DOCUMENTO_BANCARIO: Documento = { tipo: "comprovante_bancario", max: 1 };
export const AJUDA_COMPROVANTE_BANCARIO =
  "Envie uma foto ou PDF do cartão, extrato ou comprovante da conta informada.";

/** Garante `comprovante_bancario` sempre presente, mesmo que a seguradora não o exija. */
export function garantirComprovanteBancario(documentos: readonly Documento[]): Documento[] {
  if (documentos.some(d => d.tipo === DOCUMENTO_BANCARIO.tipo)) return [...documentos];
  return [...documentos, DOCUMENTO_BANCARIO].sort((a, b) => a.tipo.localeCompare(b.tipo));
}

const AJUDAS_DOCUMENTO: Record<string, string> = {
  comprovante_bancario: AJUDA_COMPROVANTE_BANCARIO,
  inscricao_municipal: "Emitida há no máximo 180 dias.",
  contrato_social: "Original e todas as alterações, ou o contrato consolidado.",
  declaracao_simples: "Declaração de optante pelo Simples Nacional, assinada.",
  declaracao_isencoes: "Só se a corretora tiver isenção de algum tributo. Se não tiver, deixe em branco.",
  socio_rg: "Frente e verso (até 2 arquivos).",
  socio_susep: "Habilitação SUSEP de pessoa física do sócio.",
};

export function ajudaDocumento(tipo: string): string | null {
  return AJUDAS_DOCUMENTO[tipo] ?? null;
}

export const CAMPOS_ENDERECO = [
  "cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf",
] as const;
export type CampoEndereco = (typeof CAMPOS_ENDERECO)[number];
const camposEndereco = new Set<string>(CAMPOS_ENDERECO);

export function ehCampoEndereco(campo: string): campo is CampoEndereco {
  return camposEndereco.has(campo);
}

export type EnderecoNormalizado = {
  cep: string;
  logradouro: string;
  numero: string;
  complemento: string;
  bairro: string;
  cidade: string;
  uf: string;
};

/** Normaliza o endereço vindo da consulta do CNPJ; null quando a Receita não trouxe nenhum campo de endereço. */
export function enderecoDaReceita(e: CnpjSaida["endereco"] | null | undefined): EnderecoNormalizado | null {
  if (!e) return null;
  const normalizado: EnderecoNormalizado = {
    cep: e.cep?.trim() || "",
    logradouro: e.logradouro?.trim() || "",
    numero: e.numero?.trim() || "",
    complemento: e.complemento?.trim() || "",
    bairro: e.bairro?.trim() || "",
    cidade: e.municipio?.trim() || "",
    uf: e.uf?.trim().toUpperCase() || "",
  };
  if (Object.values(normalizado).every(v => !v)) return null;
  return normalizado;
}

/** Endereço da Receita só é considerado completo quando traz CEP (8 dígitos), logradouro, bairro, cidade e UF. */
export function enderecoReceitaCompleto(e: EnderecoNormalizado | null | undefined): boolean {
  return Boolean(e && soDigitos(e.cep).length === 8 && e.logradouro && e.bairro && e.cidade && e.uf);
}

export function formatarCep(valor: string): string {
  const d = soDigitos(valor);
  return d.length === 8 ? `${d.slice(0, 5)}-${d.slice(5)}` : valor.trim();
}

export function mensagemErroCep(erro: unknown): string {
  if (erro instanceof ErroPublico) {
    if (erro.status === 404) return "CEP não encontrado. Confira o número ou preencha o endereço manualmente abaixo.";
    if (erro.status === 429) return "Muitas consultas de CEP seguidas. Aguarde um minuto ou preencha o endereço manualmente abaixo.";
    if (erro.foraDoAr) return "A consulta de CEP está fora do ar agora. Preencha o endereço manualmente abaixo.";
  }
  return "Não conseguimos consultar este CEP. Preencha o endereço manualmente abaixo.";
}

const NOMES_DOCUMENTO: Record<string, string> = {
  contrato_social: "Contrato social",
  cartao_cnpj: "Cartão CNPJ",
  comprovante_bancario: "Comprovante de dados bancários",
  inscricao_municipal: "Inscrição municipal",
  documento_socios: "Documento do responsável técnico e dos sócios",
  declaracao_simples: "Declaração do Simples Nacional",
  declaracao_isencoes: "Declaração de isenções (se houver)",
  socio_rg: "RG",
  socio_cpf: "CPF",
  socio_susep: "Habilitação SUSEP",
};

export function nomeDocumento(tipo: string) {
  const nome = NOMES_DOCUMENTO[tipo] ?? tipo.replace(/[_-]+/g, " ");
  return nome.charAt(0).toUpperCase() + nome.slice(1);
}

// Regra 14: itens do aceite (códigos da spec 017a). Mudou o texto, mude a versão.
export const TERMO_VERSAO = "2026-12-08";
export const ITENS_ACEITE = [
  { codigo: "termo", texto: "Li e autorizo o uso e o compartilhamento dos dados pessoais e profissionais da corretora com as seguradoras parceiras, para fins de cadastro e credenciamento, conforme a política de privacidade." },
  { codigo: "ia_anthropic", texto: "Autorizo o tratamento dos documentos enviados por inteligência artificial (Anthropic), só para conferir os dados digitados, sempre com revisão de uma pessoa da equipe." },
  { codigo: "envio_seguradoras", texto: "Autorizo o envio dos dados e documentos às seguradoras escolhidas neste cadastro." },
  { codigo: "exclusao_12_meses", texto: "Estou ciente de que os documentos são excluídos 12 meses depois da conclusão do cadastro." },
] as const;

export const textoCiencia = (nome: string) =>
  `Declaro ciência dos Termos e Condições da ${nome} para o cadastro de corretoras.`;

/** Texto exato exibido no aceite (itens + Ciência de cada escolhida); o hash vai no pedido. */
export function textoAceite(nomes: readonly string[]) {
  return [`Termo ${TERMO_VERSAO}`, ...ITENS_ACEITE.map(i => i.texto), ...nomes.map(textoCiencia)].join("\n");
}

export async function sha256Hex(texto: string) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(texto));
  return [...new Uint8Array(bytes)].map(b => b.toString(16).padStart(2, "0")).join("");
}

export async function montarAceite(escolhidas: { seguradora: string; nome: string }[]) {
  const seguradorasCiencia = escolhidas.map(s => s.seguradora);
  return {
    termo_versao: TERMO_VERSAO,
    itens: ITENS_ACEITE.map(i => i.codigo),
    texto_sha256: await sha256Hex(textoAceite(escolhidas.map(s => s.nome))),
    seguradoras_ciencia: seguradorasCiencia,
  };
}

export type Preenchidos = Record<string, string>;

/**
 * Autopreenchimento amarrado ao CNPJ consultado: troca só o campo vazio ou que ainda tem o valor
 * autopreenchido antes (edição manual fica). `novos` vazio limpa o que veio do CNPJ anterior.
 */
export function trocarPreenchidos(atuais: Record<string, string>, anteriores: Preenchidos, novos: Record<string, string | null | undefined>) {
  const valores: Record<string, string> = {};
  const preenchidos: Preenchidos = {};
  for (const nome of new Set([...Object.keys(anteriores), ...Object.keys(novos)])) {
    const atual = atuais[nome] ?? "";
    if (atual.trim() && atual !== anteriores[nome]) continue;
    const novo = novos[nome] ?? "";
    valores[nome] = novo;
    if (novo) preenchidos[nome] = novo;
  }
  return { valores, preenchidos };
}

/**
 * Estado do autopreenchimento do formulário: guarda o CNPJ digitado e o que veio da consulta.
 * Resposta de um CNPJ que não é mais o digitado é descartada (null); trocar o CNPJ limpa o que
 * veio do anterior, sem tocar no que a pessoa editou.
 */
export function autopreenchimentoPorCnpj() {
  let atual = "";
  let geracao = 0;
  let preenchidos: Preenchidos = {};
  const aplicar = (campos: Record<string, string>, novos: Record<string, string | null | undefined>) => {
    const r = trocarPreenchidos(campos, preenchidos, novos);
    preenchidos = r.preenchidos;
    return r.valores;
  };
  return {
    /** Só a consulta mais recente pode aplicar resultado, erro ou resetar o CAPTCHA. */
    iniciouConsulta() {
      const consulta = ++geracao;
      return () => consulta === geracao;
    },
    /** CNPJ digitado mudou: valores a gravar nos campos (vazio se nada mudou). */
    digitou(cnpj: string, campos: Record<string, string>) {
      const novo = soDigitos(cnpj);
      if (novo === atual) return {};
      atual = novo;
      geracao++;
      return aplicar(campos, {});
    },
    /** Resposta da consulta de `consultado`: null se o CNPJ digitado já é outro. */
    respondeu(consultado: string, campos: Record<string, string>, novos: Record<string, string | null | undefined>) {
      return soDigitos(consultado) === atual ? aplicar(campos, novos) : null;
    },
  };
}

const MILHAR_BR = /^-?[1-9]\d{0,2}(\.\d{3})+$/;

/** Número brasileiro ("R$ 1.234,56" -> 1234.56; "R$ 100.000" -> 100000); aceita decimal com ponto de input number ("2.5"). */
export function numero(valor: FormDataEntryValue | null) {
  const texto = typeof valor === "string" ? valor.replace(/[^\d,.-]/g, "") : "";
  if (!texto) return null;
  const normal = texto.includes(",")
    ? texto.replace(/\./g, "").replace(",", ".")
    : MILHAR_BR.test(texto)
      ? texto.replace(/\./g, "")
      : texto;
  const n = Number(normal);
  return Number.isFinite(n) ? n : null;
}

const TEXTOS = [
  "razao_social", "susep", "cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf",
  "contato_nome", "email", "telefone", "whatsapp", "inscricao_municipal",
] as const;

function texto(form: FormData, nome: string) {
  const v = form.get(nome);
  return typeof v === "string" && v.trim() ? v.trim() : null;
}

/** Pedido do contrato `POST /publico/pedidos` a partir do formulário (nomes = campos da API). */
export function montarPedido(form: FormData, extras: {
  cnpj: string;
  seguradoras: string[];
  autopreenchimentoFalhou: boolean;
  aceite: Awaited<ReturnType<typeof montarAceite>>;
  complemento: ReturnType<typeof montarComplemento>;
}) {
  const simples = form.get("simples") === "sim" ? true : form.get("simples") === "nao" ? false : null;
  const lista = (nome: string) => form.getAll(nome).filter((v): v is string => typeof v === "string" && !!v.trim()).map(v => v.trim());
  return {
    cnpj: soDigitos(extras.cnpj),
    ...Object.fromEntries(TEXTOS.map(nome => [nome, texto(form, nome)])),
    uf: texto(form, "uf")?.toUpperCase() ?? null,
    multicalculo: lista("multicalculo"),
    foco: lista("foco"),
    producao_ano: numero(form.get("producao_ano")),
    simples,
    // D7: ISS só com Simples = sim
    aliquota_iss: simples ? numero(form.get("aliquota_iss")) : null,
    autopreenchimento_falhou: extras.autopreenchimentoFalhou,
    seguradoras: extras.seguradoras,
    bancario: {
      banco_codigo: texto(form, "banco_codigo"), agencia: texto(form, "agencia"), conta: texto(form, "conta"), digito: texto(form, "digito"),
      agencia_digito: texto(form, "agencia_digito")?.toUpperCase() ?? null,
    },
    aceite: extras.aceite,
    ...extras.complemento,
  };
}

/** Captura os dados do envio antes de aguardar o cálculo do hash. */
export async function prepararPedido(
  root: HTMLFormElement,
  extras: Omit<Parameters<typeof montarPedido>[1], "aceite">,
  escolhidas: Parameters<typeof montarAceite>[0],
) {
  const form = new FormData(root);
  const snapshot = { ...extras, seguradoras: [...extras.seguradoras], complemento: structuredClone(extras.complemento) };
  const aceite = await montarAceite(escolhidas);
  return montarPedido(form, { ...snapshot, aceite });
}

const SUSEP_ATIVAS = new Set(["ATIVO", "ATIVA"]); // igual a app.base_corretores.susep.ATIVAS

/** Só corretor com SUSEP ativa se cadastra: mensagem do bloqueio, ou "" para seguir.
 * Consulta que falhou (SUSEP fora do ar) não bloqueia: a equipe confere depois. */
export function bloqueioSusep(c: Pick<CnpjSaida, "susep" | "susep_situacao"> | null): string {
  if (c?.susep === "ausente") {
    return "Não encontramos registro ativo na SUSEP para este CNPJ. Só corretores com SUSEP ativa podem se cadastrar.";
  }
  if (c?.susep !== "ok" || SUSEP_ATIVAS.has((c.susep_situacao ?? "").toUpperCase())) return "";
  const situacao = (c.susep_situacao || "inativa").toLowerCase();
  return `A SUSEP deste CNPJ está ${situacao}. Só corretores com SUSEP ativa podem se cadastrar. Regularize na SUSEP e tente de novo.`;
}

/** 422 do envio recusado pela SUSEP -> a mesma mensagem da etapa do CNPJ; "" = outro erro. */
export function bloqueioSusepDoErro(erro: ErroPublico): string {
  if (erro.codigo === "susep_nao_encontrada") return bloqueioSusep({ susep: "ausente", susep_situacao: null });
  if (erro.codigo === "susep_inativa") return bloqueioSusep({ susep: "ok", susep_situacao: erro.situacao ?? "" });
  return "";
}

/** Campo do 422 do servidor -> nome do campo no formulário. */
export function campoDoFormulario(campo: string) {
  const doComplemento = campoDoComplemento(campo);
  if (doComplemento) return doComplemento;
  if (campo === "bancario") return "pagamento";
  if (campo.startsWith("aceite")) return "aceite";
  return campo;
}

// --- spec 020: aviso LGPD do rascunho, token da sessão e funil por etapa ---
// Cópia exata de backend/app/publico/rascunho.py (texto_aviso): o servidor recalcula o SHA-256.
// Mudou o texto, mude AVISO_RASCUNHO_VERSAO nos dois lados.
export const AVISO_RASCUNHO_VERSAO = "2026-12-11";
export const AVISO_RASCUNHO_TITULO = "Salvamento dos dados informados até aqui";
export const AVISO_RASCUNHO_PARAGRAFOS = [
  `Para que possamos retomar o contato caso o cadastro não seja concluído, a ${site.name}, inscrita no CNPJ ${site.cnpj}, na qualidade de controladora, salvará os dados informados neste formulário a partir deste ponto: o CNPJ e a razão social da corretora, o nome, o e-mail, o telefone e o WhatsApp do contato, e, à medida que as etapas forem concluídas, as seguradoras escolhidas e os dados cadastrais da corretora.`,
  "Esses dados serão tratados com base no seu consentimento (art. 7º, inciso I, da Lei nº 13.709/2018 – LGPD), exclusivamente para retomar o contato sobre este cadastro e permitir que você o conclua sem preencher tudo de novo. Eles não serão usados para outra finalidade nem compartilhados com terceiros, inclusive seguradoras, antes do envio do cadastro.",
  "Dados bancários e documentos não são salvos nesta fase: eles só são recebidos no envio final do cadastro.",
  `Se o cadastro não for retomado em 90 (noventa) dias, os dados salvos serão eliminados. Você pode revogar este consentimento e pedir a eliminação a qualquer momento, pelo botão "Apagar meus dados salvos" neste formulário ou pelo e-mail ${site.dpoEmail}, sem prejuízo da continuidade do cadastro.`,
  "Caso não concorde, você pode continuar o cadastro normalmente, sem que os dados sejam salvos antes do envio.",
] as const;

/** Texto exibido no aviso (versão, título e parágrafos, um por linha); o hash vai no `criar`. */
export function textoAvisoRascunho() {
  return [`Aviso ${AVISO_RASCUNHO_VERSAO}`, AVISO_RASCUNHO_TITULO, ...AVISO_RASCUNHO_PARAGRAFOS].join("\n");
}

// D-20-3: só o token, em sessionStorage (some ao fechar a aba); nunca os dados do formulário.
const CHAVE_TOKEN = "cadastro.rascunho";
export const tokenSessao = {
  ler(): string | null {
    try { return sessionStorage.getItem(CHAVE_TOKEN); } catch { return null; }
  },
  gravar(token: string) {
    try { sessionStorage.setItem(CHAVE_TOKEN, token); } catch { /* navegador sem storage: segue sem F5 */ }
  },
  apagar() {
    try { sessionStorage.removeItem(CHAVE_TOKEN); } catch { /* idem */ }
  },
};

export type DadosRascunho = Record<string, unknown>;
export type RascunhoLido = {
  etapa_concluida: number;
  contato: { cnpj: string; razao_social: string | null; contato_nome: string | null; email: string | null; telefone: string | null; whatsapp: string | null };
  dados: DadosRascunho;
  expira_em: string;
};

// Regra 3: chaves da etapa 5 nunca saem no `salvar` (o backend e o banco também recusam).
const PROIBIDAS_RASCUNHO = new Set(["banco_codigo", "agencia", "agencia_digito", "conta", "digito", "pix_tipo", "pix_chave", "pagamento", "bancario", "aceite"]);
export function semBancario(dados: DadosRascunho): DadosRascunho {
  return Object.fromEntries(Object.entries(dados).filter(([k]) => !PROIBIDAS_RASCUNHO.has(k)));
}

async function postarPublico<T>(caminho: string, corpo: unknown, turnstile?: string): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (turnstile) headers["X-Turnstile-Token"] = turnstile;
  let resposta: Response;
  try {
    resposta = await fetch(API_PUBLICA + caminho, {
      method: "POST", headers, body: JSON.stringify(corpo), credentials: "omit", cache: "no-store", referrerPolicy: "no-referrer",
    });
  } catch {
    throw new ErroPublico(0);
  }
  if (!resposta.ok) {
    let campo: string | null = null;
    if (resposta.status === 422) {
      const c = await resposta.json().catch(() => null) as { detail?: { campo?: unknown } } | null;
      campo = typeof c?.detail?.campo === "string" ? c.detail.campo : null;
    }
    throw new ErroPublico(resposta.status, campo);
  }
  return (resposta.status === 204 ? undefined : await resposta.json()) as T;
}

/** Rotas do rascunho (spec 020): o token vai só no corpo; `criar` é a única com Turnstile. */
export const rascunho = {
  async criar(dados: DadosRascunho, turnstile: string) {
    const corpo = { aviso_versao: AVISO_RASCUNHO_VERSAO, aviso_hash: await sha256Hex(textoAvisoRascunho()), dados };
    return postarPublico<{ token: string }>("/publico/rascunhos", corpo, turnstile);
  },
  salvar: (token: string, etapa: number, dados: DadosRascunho) =>
    postarPublico<void>("/publico/rascunhos/salvar", { token, etapa, dados: semBancario(dados) }),
  ler: (token: string) => postarPublico<RascunhoLido>("/publico/rascunhos/ler", { token }),
  descartar: (token: string) => postarPublico<void>("/publico/rascunhos/descartar", { token }),
};

/** Nome do campo para o funil (só o nome, nunca o valor); o servidor troca o desconhecido por `outro`. */
export function campoFunil(nome: string) {
  if (nome.startsWith("aceite") || nome.startsWith("ciencia_")) return "aceite";
  return nome;
}

export const TETO_SEGUNDOS = 3600;

/** Evento do funil (regra 12). `saiu` usa sendBeacon com text/plain (sem preflight). */
export function eventoFunil(evento: { etapa: number; acao: "entrou" | "concluiu" | "saiu"; campo?: string; segundos?: number }) {
  const corpo = JSON.stringify(evento);
  const url = API_PUBLICA + "/publico/funil";
  if (evento.acao === "saiu" && typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
    navigator.sendBeacon(url, new Blob([corpo], { type: "text/plain" }));
    return;
  }
  if (typeof fetch !== "function") return;
  void fetch(url, {
    method: "POST", headers: { "Content-Type": "text/plain" }, body: corpo, credentials: "omit", cache: "no-store", referrerPolicy: "no-referrer", keepalive: true,
  }).catch(() => undefined);
}
