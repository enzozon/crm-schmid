import { describe, expect, it } from "vitest";
import { campoDoFormulario, cnpjValido, montarAceite, montarPedido, numero, sha256Hex, textoAceite, uniao } from "./cadastro";
import type { SeguradoraPublica } from "./publico";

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

describe("montarPedido", () => {
  const extras = async () => ({ cnpj: CNPJ, seguradoras: ["excelsior"], autopreenchimentoFalhou: false, aceite: await montarAceite([{ seguradora: "excelsior", nome: "Excelsior" }]) });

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

  it("D7: sem Simples não manda ISS; PIX manda só tipo e chave", async () => {
    const pedido = montarPedido(formulario([
      ["simples", "nao"], ["aliquota_iss", "3"], ["pagamento", "pix"], ["pix_tipo", "email"], ["pix_chave", "pix@exemplo.com"], ["conta", "123"],
    ]), await extras());
    expect(pedido.simples).toBe(false);
    expect(pedido.aliquota_iss).toBeNull();
    expect(pedido.bancario).toEqual({ pix_tipo: "email", pix_chave: "pix@exemplo.com" });
  });
});

describe("utilitários", () => {
  it("numero e campoDoFormulario", () => {
    expect(numero("100000")).toBe(100000);
    expect(numero("abc")).toBeNull();
    expect(numero(null)).toBeNull();
    expect(campoDoFormulario("aceite.itens")).toBe("aceite");
    expect(campoDoFormulario("bancario")).toBe("pagamento");
    expect(campoDoFormulario("email")).toBe("email");
  });
});
