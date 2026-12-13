import { describe, expect, it, vi } from "vitest";
import {
  AJUDA_COMPROVANTE_BANCARIO, ajudaDocumento, autopreenchimentoPorCnpj, bloqueioSusep, bloqueioSusepDoErro,
  campoDoFormulario, cnpjValido,
  ehCampoEndereco, enderecoDaReceita, enderecoReceitaCompleto, formatarCep, garantirComprovanteBancario,
  mensagemErroCep, montarAceite, nomeDocumento, montarPedido, numero, prepararPedido, sha256Hex, textoAceite, uniao,
} from "./cadastro";
import { ErroPublico, publico, type SeguradoraPublica } from "./publico";
import { montarComplemento, PERGUNTAS_INICIAL } from "./socios";

// Só dados fictícios.
const CNPJ = "11.222.333/0001-81";
const seguradoras: SeguradoraPublica[] = [
  { seguradora: "excelsior", nome: "Excelsior", versao: 2, requisitos: { campos: ["susep", "email", "desconhecido"], documentos: [{ tipo: "contrato_social", max: 1 }] } },
  { seguradora: "bradesco", nome: "Bradesco", versao: 1, requisitos: { campos: ["whatsapp"], documentos: [{ tipo: "contrato_social", max: 3 }, "cartao_cnpj"] } },
  { seguradora: "mapfre", nome: "Mapfre", versao: 1, requisitos: { campos: ["foco"] } },
];

describe("cnpjValido", () => {
  it("confere os dígitos", () => {
    expect(cnpjValido(CNPJ)).toBe(true);
    expect(cnpjValido("11222333000182")).toBe(false);
    expect(cnpjValido("11111111111111")).toBe(false);
    expect(cnpjValido("123")).toBe(false);
  });
});

describe("uniao (regra 6)", () => {
  it("junta campos das escolhidas e fica com o maior max", () => {
    const { campos, documentos } = uniao(seguradoras, ["excelsior", "bradesco"]);
    expect([...campos].sort()).toEqual(["email", "susep", "whatsapp"]);
    expect(documentos).toEqual([{ tipo: "cartao_cnpj", max: 1 }, { tipo: "contrato_social", max: 3 }]);
  });
  it("ignora seguradora não escolhida", () => {
    expect([...uniao(seguradoras, ["mapfre"]).campos]).toEqual(["foco"]);
    expect(uniao(seguradoras, []).documentos).toEqual([]);
  });
});

describe("aceite (regra 14)", () => {
  it("tem os 4 itens, a Ciência das escolhidas e o hash do texto exibido", async () => {
    const escolhidas = [{ seguradora: "excelsior", nome: "Excelsior" }];
    const aceite = await montarAceite(escolhidas);
    expect(aceite.itens).toEqual(["termo", "ia_anthropic", "envio_seguradoras", "exclusao_12_meses"]);
    expect(aceite.seguradoras_ciencia).toEqual(["excelsior"]);
    expect(aceite.texto_sha256).toBe(await sha256Hex(textoAceite(["Excelsior"])));
    expect(aceite.texto_sha256).toMatch(/^[0-9a-f]{64}$/);
    expect(aceite.texto_sha256).not.toBe((await montarAceite([...escolhidas, { seguradora: "mapfre", nome: "Mapfre" }])).texto_sha256);
  });
});

function formulario(campos: [string, string][]) {
  const form = new FormData();
  for (const [k, v] of campos) form.append(k, v);
  return form;
}

const COMPLEMENTO = montarComplemento([], null, PERGUNTAS_INICIAL);

describe("montarPedido", () => {
  const extras = async () => ({ cnpj: CNPJ, seguradoras: ["excelsior"], autopreenchimentoFalhou: false, aceite: await montarAceite([{ seguradora: "excelsior", nome: "Excelsior" }]), complemento: COMPLEMENTO });

  it("monta conta, números e listas", async () => {
    const pedido = montarPedido(formulario([
      ["razao_social", " Corretora Ficticia "], ["email", "contato@exemplo.com"], ["uf", "es"], ["susep", ""],
      ["foco", "Residencial"], ["foco", "Garantia"], ["producao_ano", "R$ 1.234,56"],
      ["simples", "sim"], ["aliquota_iss", "2,5"],
      ["pagamento", "conta"], ["banco_codigo", "001"], ["agencia", "1234"], ["conta", "5678"], ["digito", "0"],
      ["pix_chave", "nao-vai"],
    ]), await extras());
    expect(pedido).toMatchObject({
      cnpj: "11222333000181", razao_social: "Corretora Ficticia", uf: "ES", susep: null,
      foco: ["Residencial", "Garantia"], producao_ano: 1234.56, simples: true, aliquota_iss: 2.5,
      bancario: { banco_codigo: "001", agencia: "1234", conta: "5678", digito: "0" },
    });
    expect(JSON.stringify(pedido)).not.toContain("nao-vai");
  });

  it("D7: sem Simples não manda ISS; o bancário é só a conta (PIX não sai)", async () => {
    const pedido = montarPedido(formulario([
      ["simples", "nao"], ["aliquota_iss", "3"], ["pagamento", "pix"], ["pix_tipo", "email"], ["pix_chave", "pix@exemplo.com"],
      ["banco_codigo", "341"], ["agencia", "0001"], ["conta", "123"], ["digito", "4"],
    ]), await extras());
    expect(pedido.simples).toBe(false);
    expect(pedido.aliquota_iss).toBeNull();
    expect(pedido.bancario).toEqual({ banco_codigo: "341", agencia: "0001", conta: "123", digito: "4", agencia_digito: null });
  });
});

it("captura os campos, o CNPJ e a seleção antes de o hash terminar", async () => {
  let concluirHash!: (valor: ArrayBuffer) => void;
  const hash = new Promise<ArrayBuffer>(resolve => { concluirHash = resolve; });
  const digest = vi.spyOn(crypto.subtle, "digest").mockReturnValue(hash);
  const campos: [string, string][] = [["razao_social", "Corretora A"]];
  const lerFormulario = vi.fn(() => campos);
  const FormDataOriginal = FormData;
  vi.stubGlobal("FormData", class extends FormDataOriginal {
    constructor(root?: HTMLFormElement) {
      super();
      if (root) for (const [nome, valor] of lerFormulario()) this.append(nome, valor);
    }
  });
  const root = {} as HTMLFormElement;
  const extras = { cnpj: CNPJ, seguradoras: ["excelsior"], autopreenchimentoFalhou: false, complemento: COMPLEMENTO };
  const escolhidas = [seguradoras[0]];
  try {
    const pendente = prepararPedido(root, extras, escolhidas);
    expect(digest).toHaveBeenCalledOnce();
    expect(lerFormulario).toHaveBeenCalledOnce();
    campos[0][1] = "Corretora B";
    extras.cnpj = "11.444.777/0001-61";
    extras.seguradoras[0] = "bradesco";
    escolhidas[0] = seguradoras[1];
    concluirHash(new ArrayBuffer(32));
    expect(await pendente).toMatchObject({
      cnpj: "11222333000181", razao_social: "Corretora A", seguradoras: ["excelsior"],
      aceite: { seguradoras_ciencia: ["excelsior"] },
    });
  } finally {
    digest.mockRestore();
    vi.unstubAllGlobals();
  }
});

describe("utilitários", () => {
  it("numero interpreta formato brasileiro (com e sem vírgula) e decimal de input number", () => {
    expect(numero("100000")).toBe(100000);
    expect(numero("100.000")).toBe(100000);
    expect(numero("R$ 100.000")).toBe(100000);
    expect(numero("1.234.567")).toBe(1234567);
    expect(numero("1.234.567,89")).toBe(1234567.89);
    expect(numero("R$ 1.234,56")).toBe(1234.56);
    expect(numero("100,5")).toBe(100.5);
    expect(numero("2.5")).toBe(2.5);
    expect(numero("0.01")).toBe(0.01);
    expect(numero("1.234.5")).toBeNull();
    expect(numero("abc")).toBeNull();
    expect(numero(null)).toBeNull();
  });

  it("campoDoFormulario", () => {
    expect(campoDoFormulario("aceite.itens")).toBe("aceite");
    expect(campoDoFormulario("bancario")).toBe("pagamento");
    expect(campoDoFormulario("email")).toBe("email");
  });
});

describe("aceite canônico (regra 14)", () => {
  it("tem o mesmo hash que o servidor (backend/app/publico/aceite.py)", async () => {
    expect(await sha256Hex(textoAceite(["Excelsior", "Bradesco"]))).toBe("77e74c43ea8e60b917823e9db91c16e3fbaa6269141fbe6ef6dc002abd16a7a9");
  });
});

describe("autopreenchimento amarrado ao CNPJ", () => {
  const CNPJ_B = "11.444.777/0001-61";
  const vindos = { razao_social: "Corretora A Ltda", cidade: "Cidade A", susep: null };

  it("descarta resposta de um CNPJ que não é mais o digitado", () => {
    const auto = autopreenchimentoPorCnpj();
    auto.digitou(CNPJ, {});
    auto.digitou(CNPJ_B, {});
    expect(auto.respondeu(CNPJ, { razao_social: "" }, vindos)).toBeNull();
    expect(auto.respondeu(CNPJ_B, { razao_social: "" }, vindos)).toEqual({ razao_social: "Corretora A Ltda", cidade: "Cidade A", susep: "" });
  });

  it("só mantém vigente a última consulta na sequência A → B → A", () => {
    const auto = autopreenchimentoPorCnpj();
    auto.digitou(CNPJ, {});
    const primeiroA = auto.iniciouConsulta();
    auto.digitou(CNPJ_B, {});
    expect(primeiroA()).toBe(false);
    const b = auto.iniciouConsulta();
    auto.digitou(CNPJ, {});
    const segundoA = auto.iniciouConsulta();
    expect(segundoA()).toBe(true);
    expect(b()).toBe(false);
    expect(primeiroA()).toBe(false);
  });

  it("trocar o CNPJ limpa o autopreenchido e preserva a edição manual", () => {
    const auto = autopreenchimentoPorCnpj();
    auto.digitou(CNPJ, {});
    auto.respondeu(CNPJ, { razao_social: "", cidade: "", susep: "123" }, vindos);
    // a pessoa editou a cidade; a razão social ficou como veio
    const campos = { razao_social: "Corretora A Ltda", cidade: "Cidade Editada", susep: "123" };
    expect(auto.digitou(CNPJ, campos)).toEqual({}); // mesmo CNPJ (só a máscara mudou): nada muda
    expect(auto.digitou(CNPJ_B, campos)).toEqual({ razao_social: "" });
    const b = auto.respondeu(CNPJ_B, { razao_social: "", cidade: "Cidade Editada", susep: "123" }, { razao_social: "Corretora B Ltda", cidade: "Cidade B", susep: "999" });
    expect(b).toEqual({ razao_social: "Corretora B Ltda" });
  });

  it("e-mail, telefone e Simples digitados durante ou depois da consulta não são sobrescritos", () => {
    const auto = autopreenchimentoPorCnpj();
    auto.digitou(CNPJ, {});
    const vindo = { email: "receita@exemplo.test", telefone: "2733334444", simples: "sim" };
    // digitou o e-mail enquanto a consulta estava em andamento
    const r = auto.respondeu(CNPJ, { email: "meu@exemplo.test", telefone: "", simples: "" }, vindo);
    expect(r).toEqual({ telefone: "2733334444", simples: "sim" });
    // depois da resposta, editou telefone e Simples; nova consulta do mesmo CNPJ não mexe
    const editados = { email: "meu@exemplo.test", telefone: "27900000000", simples: "nao" };
    expect(auto.respondeu(CNPJ, editados, vindo)).toEqual({});
    expect(auto.digitou(CNPJ_B, editados)).toEqual({});
  });

  it("nova consulta do mesmo CNPJ troca o que ainda é autopreenchido", () => {
    const auto = autopreenchimentoPorCnpj();
    auto.digitou(CNPJ, {});
    auto.respondeu(CNPJ, { cidade: "" }, { cidade: "Cidade A" });
    expect(auto.respondeu(CNPJ, { cidade: "Cidade A" }, { cidade: "Cidade Nova" })).toEqual({ cidade: "Cidade Nova" });
  });
});

describe("comprovante bancário sempre pedido", () => {
  it("adiciona comprovante_bancario mesmo quando nenhuma seguradora exige", () => {
    expect(garantirComprovanteBancario([])).toEqual([{ tipo: "comprovante_bancario", max: 1 }]);
    expect(garantirComprovanteBancario([{ tipo: "contrato_social", max: 2 }])).toEqual([
      { tipo: "comprovante_bancario", max: 1 },
      { tipo: "contrato_social", max: 2 },
    ]);
  });

  it("não duplica e preserva o maior max se a seguradora já exigir comprovante_bancario", () => {
    expect(garantirComprovanteBancario([{ tipo: "comprovante_bancario", max: 3 }])).toEqual([
      { tipo: "comprovante_bancario", max: 3 },
    ]);
  });

  it("traz o texto de ajuda do comprovante bancário", () => {
    expect(ajudaDocumento("comprovante_bancario")).toBe(AJUDA_COMPROVANTE_BANCARIO);
    expect(ajudaDocumento("comprovante_bancario")).toBe(
      "Envie uma foto ou PDF do cartão, extrato ou comprovante da conta informada.",
    );
    expect(ajudaDocumento("cartao_cnpj")).toBeNull();
  });

  it("textos pedidos pela equipe: contrato social e inscrição municipal", () => {
    expect(nomeDocumento("contrato_social")).toBe("Contrato social");
    expect(ajudaDocumento("contrato_social")).toBe("Original e todas as alterações, ou o contrato consolidado.");
    expect(ajudaDocumento("inscricao_municipal")).toBe("Emitida há no máximo 180 dias.");
  });

  it("comprovante de endereço sai do catálogo (a inscrição municipal serve de comprovante)", () => {
    const catalogo = [{ seguradora: "excelsior", nome: "Excelsior", versao: 1, requisitos: { documentos: ["comprovante_endereco", { tipo: "contrato_social", max: 10 }] } }];
    expect(uniao(catalogo, ["excelsior"]).documentos).toEqual([{ tipo: "contrato_social", max: 10 }]);
  });
});

describe("endereço da Receita e consulta de CEP", () => {
  it("normaliza endereço da Receita e descarta objeto vazio", () => {
    expect(enderecoDaReceita(null)).toBeNull();
    expect(enderecoDaReceita({
      cep: null, logradouro: " ", numero: null, complemento: null, bairro: null, municipio: null, uf: null,
    })).toBeNull();
    expect(enderecoDaReceita({
      cep: "29050000", logradouro: " Rua Exemplo ", numero: "100", complemento: null,
      bairro: "Centro", municipio: "Vitoria", uf: "es",
    })).toEqual({
      cep: "29050000", logradouro: "Rua Exemplo", numero: "100", complemento: "",
      bairro: "Centro", cidade: "Vitoria", uf: "ES",
    });
    expect(enderecoDaReceita({
      cep: "29050000", logradouro: null, numero: null, complemento: null,
      bairro: null, municipio: null, uf: null,
    })).toEqual({
      cep: "29050000", logradouro: "", numero: "", complemento: "",
      bairro: "", cidade: "", uf: "",
    });
  });

  it("considera endereço da Receita completo só quando tem CEP (8 dígitos), logradouro, bairro, cidade e UF", () => {
    const completo = enderecoDaReceita({
      cep: "29050000", logradouro: "Rua Exemplo", numero: null, complemento: null,
      bairro: "Centro", municipio: "Vitoria", uf: "ES",
    });
    expect(enderecoReceitaCompleto(completo)).toBe(true);
    expect(enderecoReceitaCompleto(null)).toBe(false);

    // Falta cada um dos 5 campos essenciais -> incompleto (parcial)
    expect(enderecoReceitaCompleto({ ...completo!, cep: "" })).toBe(false);
    expect(enderecoReceitaCompleto({ ...completo!, cep: "29050" })).toBe(false);
    expect(enderecoReceitaCompleto({ ...completo!, logradouro: "" })).toBe(false);
    expect(enderecoReceitaCompleto({ ...completo!, bairro: "" })).toBe(false);
    expect(enderecoReceitaCompleto({ ...completo!, cidade: "" })).toBe(false);
    expect(enderecoReceitaCompleto({ ...completo!, uf: "" })).toBe(false);
  });

  it("identifica todos os campos de endereço", () => {
    for (const campo of ["cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf"]) {
      expect(ehCampoEndereco(campo)).toBe(true);
    }
    expect(ehCampoEndereco("email")).toBe(false);
    expect(ehCampoEndereco("razao_social")).toBe(false);
  });

  it("formata CEP com 8 dígitos", () => {
    expect(formatarCep("29050000")).toBe("29050-000");
    expect(formatarCep("29050-000")).toBe("29050-000");
    expect(formatarCep("123")).toBe("123");
  });

  it("traduz erros de 404, 429 e 503 na consulta de CEP", () => {
    expect(mensagemErroCep(new ErroPublico(404))).toMatch(/CEP não encontrado/);
    expect(mensagemErroCep(new ErroPublico(429))).toMatch(/Muitas consultas de CEP/);
    expect(mensagemErroCep(new ErroPublico(503))).toMatch(/fora do ar/);
    expect(mensagemErroCep(new ErroPublico(0))).toMatch(/fora do ar/);
  });
});

describe("aviso do rascunho (spec 020)", () => {
  it("o texto exibido tem o mesmo SHA-256 do texto canônico do backend (texto_aviso, versão 2026-12-11)", async () => {
    const { AVISO_RASCUNHO_VERSAO, textoAvisoRascunho } = await import("./cadastro");
    expect(AVISO_RASCUNHO_VERSAO).toBe("2026-12-11");
    // backend: uv run python -c "from app.publico.rascunho import sha256_aviso; print(sha256_aviso())"
    expect(await sha256Hex(textoAvisoRascunho())).toBe("d5f349ae71a7ca13ee76347b3ec01d22618dd581089dad08a747b1e2091dec71");
  });

  it("nenhuma chave da etapa 5 sai no salvar", async () => {
    const { rascunho } = await import("./cadastro");
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    await rascunho.salvar("t".repeat(43), 3, { susep: "123", banco_codigo: "341", pix_chave: "x", pagamento: "conta" });
    const corpo = JSON.parse((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body as string);
    expect(corpo).toEqual({ token: "t".repeat(43), etapa: 3, dados: { susep: "123" } });
    vi.unstubAllGlobals();
  });
});

describe("bloqueioSusep (só SUSEP ativa se cadastra)", () => {
  it("ativa segue; inativa e ausente bloqueiam; falha da consulta não bloqueia", () => {
    expect(bloqueioSusep({ susep: "ok", susep_situacao: "ATIVO" })).toBe("");
    expect(bloqueioSusep({ susep: "ok", susep_situacao: "Ativa" })).toBe("");
    expect(bloqueioSusep({ susep: "falha", susep_situacao: null })).toBe("");
    expect(bloqueioSusep(null)).toBe("");
    expect(bloqueioSusep({ susep: "ok", susep_situacao: "CANCELADO" })).toBe(
      "A SUSEP deste CNPJ está cancelado. Só corretores com SUSEP ativa podem se cadastrar. Regularize na SUSEP e tente de novo.",
    );
    expect(bloqueioSusep({ susep: "ok", susep_situacao: "" })).toMatch(/^A SUSEP deste CNPJ está inativa\./);
    expect(bloqueioSusep({ susep: "ausente", susep_situacao: null })).toMatch(
      /^Não encontramos registro ativo na SUSEP para este CNPJ/,
    );
  });

  it("422 do envio com código da SUSEP vira a mesma mensagem; outro 422 não", async () => {
    const corpo = { detail: { campo: "cnpj", codigo: "susep_inativa", situacao: "SUSPENSO" } };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(corpo), { status: 422 })));
    const erro = await publico.criarPedido({}, "t").catch((e: unknown) => e);
    vi.unstubAllGlobals();
    expect(erro).toBeInstanceOf(ErroPublico);
    expect((erro as ErroPublico).campo).toBe("cnpj");
    expect(bloqueioSusepDoErro(erro as ErroPublico)).toMatch(/^A SUSEP deste CNPJ está suspenso\./);
    expect(bloqueioSusepDoErro(new ErroPublico(422, "cnpj", "susep_nao_encontrada"))).toMatch(/^Não encontramos/);
    expect(bloqueioSusepDoErro(new ErroPublico(422, "cnpj"))).toBe("");
  });
});
